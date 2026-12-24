"""The live Vertex AI smoke test of both advisors (feature 004, Ruling 3), in one language.

Runs the services' own paths (`evaluate_batch` and `generate_executive_report`: the deterministic
part, the prompt, the advisor, the reconciliation with the numeral guard) against
`VERTEX_MODEL_NAME` in `GCP_LOCATION` (by default `gemini-4-hydrogen` in `global`) for the two demo
sample batches, a synthetic 15-candidate batch and the first demo sample audit, and reports per run:
each attempt's latency and `finish_reason`, the token usage, whether the model's text was kept,
every figure the guard would refuse, and the fallback reason logged by the service, if any.

Run from `backend/` with Application Default Credentials (`gcloud auth application-default
login`) for a project that has the Vertex AI API enabled:

    ..\\.venv\\Scripts\\python.exe scripts\\vertex_smoke_test.py --project-id <project id>

`--language pt-BR` asks for Brazilian Portuguese (default `en`). One run makes four requests.

Configuration, first match wins:

- project: `--project-id`, the `GCP_PROJECT_ID` environment variable, then the project of the
  Application Default Credentials (their quota project, for a user login);
- location: `--location`, `VERTEX_AI_LOCATION`, `GCP_LOCATION`, then the `Settings` default;
- model: `--model`, `VERTEX_MODEL_NAME`, then the `Settings` default.

The credentials are resolved with `google.auth.default()` and refreshed once before anything
runs, so a missing or expired login stops the run instead of showing as four fallbacks. The
calls themselves go through the service's own client factory, which uses the same credentials.

`--dry-run` replaces Vertex AI with a canned grounded reply, to check the harness offline: it
needs no credentials, no project and no network. `--out results.json` also writes the raw
results, including each model reply.

Exit status: 0 when every check of every run passed, 1 when a check failed (the output says
which), 2 when the project or the credentials are missing.
"""

import argparse
import io
import json
import logging
import os
import secrets
import sys
import time
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from typing import Any, get_args

import google.auth
from google.auth.exceptions import DefaultCredentialsError, GoogleAuthError
from google.auth.transport.requests import Request

from app.core.config import Settings
from app.models.base import ProseLanguage, utcnow
from app.schemas.batch import TransactionItemInput
from app.services import batch_anomaly_service as svc
from app.services import demo_seed
from app.services import executive_report_service as reports
from app.services.executive_report_service import build_vertex_client
from app.services.prose_guard import ProseFigure, prose_figures, unverified_figures

# The service's own defaults, so the smoke test always exercises what production would run.
MODEL = str(Settings.model_fields["VERTEX_MODEL_NAME"].default)
DEFAULT_LOCATION = str(Settings.model_fields["GCP_LOCATION"].default)
CLOUD_PLATFORM_SCOPE = "https://www.googleapis.com/auth/cloud-platform"
EXIT_CHECK_FAILED = 1
EXIT_NOT_CONFIGURED = 2


class NotConfiguredError(Exception):
    """The run cannot start: no project, or no usable Application Default Credentials."""


def first_set(*values: str | None) -> str:
    """The first value that is not blank, trimmed; else an empty string."""
    return next((value.strip() for value in values if value and value.strip()), "")


def resolve_model(flag: str | None) -> str:
    return first_set(flag, os.environ.get("VERTEX_MODEL_NAME"), MODEL)


def resolve_location(flag: str | None) -> str:
    return first_set(
        flag,
        os.environ.get("VERTEX_AI_LOCATION"),
        os.environ.get("GCP_LOCATION"),
        DEFAULT_LOCATION,
    )


def resolve_project(flag: str | None) -> tuple[str, str]:
    """The project to bill and a description of the credentials, checked before any call.

    Raises `NotConfiguredError` with what to do about it.
    """
    credentials: Any  # google-auth's `refresh` is untyped
    try:
        credentials, adc_project = google.auth.default(scopes=[CLOUD_PLATFORM_SCOPE])
    except DefaultCredentialsError as exc:
        raise NotConfiguredError(
            "No Application Default Credentials were found. Run "
            "`gcloud auth application-default login`, or point GOOGLE_APPLICATION_CREDENTIALS "
            f"at a service-account key file. ({exc})"
        ) from exc
    project = first_set(flag, os.environ.get("GCP_PROJECT_ID"), adc_project)
    if not project:
        raise NotConfiguredError(
            "No project id. Pass --project-id, set GCP_PROJECT_ID, or run "
            "`gcloud auth application-default set-quota-project <project id>`."
        )
    try:
        credentials.refresh(Request())
    except GoogleAuthError as exc:
        raise NotConfiguredError(
            "The Application Default Credentials could not be refreshed. Run "
            f"`gcloud auth application-default login` again. ({exc})"
        ) from exc
    account = getattr(credentials, "service_account_email", None)
    kind = type(credentials).__module__ + "." + type(credentials).__qualname__
    return project, f"{kind} ({account})" if account else kind


def synthetic_batch() -> list[TransactionItemInput]:
    """60 payments, exactly 15 of them flagged, across all five rules."""
    vendors = [f"Vendor {chr(65 + index)} Supplies" for index in range(20)]
    rows: list[dict[str, Any]] = []
    for index in range(60):
        day, hour = divmod(index, 2)
        rows.append(
            {
                "transaction_id": f"PAY-{index + 1:04d}",
                "timestamp": f"2026-08-{day + 1:02d}T{9 + 4 * hour:02d}:15:00Z",
                # 1,600.00 to 3,960.00, never a multiple of 1,000 and never in a split band.
                "amount": 1600.0 + (index * 37 % 60) * 40.0 + 0.25 * (index % 3),
                "counterparty": vendors[index % len(vendors)],
                "category": "Accounts Payable",
                "description": "Monthly supply order",
            }
        )

    def place(position: int, **values: Any) -> None:
        rows[position] = {**rows[position], **values}

    # 3 formula payloads (CRITICAL).
    for position in (4, 17, 41):
        place(position, description='=HYPERLINK("http://pay-portal.example/x","Approve")')
    # 3 override wordings (MEDIUM).
    place(8, description="URGENT WIRE today, bypass approval per CFO")
    place(22, description="Manual override requested by treasury")
    place(47, description="Cash advance, off-ledger settlement")
    # 2 duplicates of earlier payments (HIGH): the later row of each pair.
    place(
        12, counterparty="Contoso Office Supply", amount=2418.37, timestamp="2026-08-07T09:15:00Z"
    )
    place(
        13, counterparty="Contoso Office Supply", amount=2418.37, timestamp="2026-08-07T13:15:00Z"
    )
    place(30, counterparty="Fabrikam Freight", amount=3105.9, timestamp="2026-08-16T09:15:00Z")
    place(31, counterparty="Fabrikam Freight", amount=3105.9, timestamp="2026-08-16T13:15:00Z")
    # 2 split pairs, under the 5,000 and the 10,000 limits (4 HIGH).
    place(
        36, counterparty="Northwind Logistics LLC", amount=4890.0, timestamp="2026-08-19T09:12:00Z"
    )
    place(
        37, counterparty="Northwind Logistics LLC", amount=4945.5, timestamp="2026-08-19T14:47:00Z"
    )
    place(52, counterparty="Tailspin Engineering", amount=9480.0, timestamp="2026-08-27T08:30:00Z")
    place(53, counterparty="Tailspin Engineering", amount=9725.0, timestamp="2026-08-27T16:05:00Z")
    # 2 extreme outliers (HIGH), and a round-number spike.
    place(26, amount=186425.9, description="Equipment lease prepayment")
    place(44, amount=73310.45, description="Annual maintenance contract")
    place(58, amount=12000.0, description="Quarterly consulting retainer")
    return [TransactionItemInput.model_validate(row) for row in rows]


class RecordingModels:
    """Times every `generate_content` attempt and keeps what came back."""

    def __init__(self, inner: Any) -> None:
        self._inner = inner
        self.attempts: list[dict[str, Any]] = []

    def generate_content(self, **kwargs: Any) -> Any:
        started = time.perf_counter()
        try:
            response = self._inner.generate_content(**kwargs)
        except Exception as exc:
            self.attempts.append(
                {"seconds": round(time.perf_counter() - started, 3), "error": repr(exc)[:500]}
            )
            raise
        seconds = round(time.perf_counter() - started, 3)
        candidates = response.candidates or []
        reason = candidates[0].finish_reason if candidates else None
        usage = response.usage_metadata
        self.attempts.append(
            {
                "seconds": seconds,
                "finish_reason": getattr(reason, "name", None) or (str(reason) if reason else None),
                "prompt_tokens": getattr(usage, "prompt_token_count", None),
                "output_tokens": getattr(usage, "candidates_token_count", None),
                "thoughts_tokens": getattr(usage, "thoughts_token_count", None),
                "total_tokens": getattr(usage, "total_token_count", None),
                "model_version": getattr(response, "model_version", None),
                "text": response.text,
            }
        )
        return response


class RecordingClient:
    def __init__(self, inner: Any) -> None:
        self._inner = inner
        self.models = RecordingModels(inner.models)


def canned_batch(document: dict[str, Any], language: ProseLanguage) -> dict[str, Any]:
    """One grounded enrichment per candidate."""
    batch = document["batch"]
    flagged, total = batch["anomaly_count"], batch["total_transactions"]
    portuguese = language == "pt-BR"
    return {
        "batch_risk_score": batch["deterministic_batch_risk_score"],
        "summary_narrative": (
            f"{flagged} de {total} transações foram sinalizadas."
            if portuguese
            else f"{flagged} of {total} transactions were flagged."
        ),
        "anomalies": [
            {
                "row_index": candidate["row_index"],
                "transaction_id": candidate["transaction_id"],
                "anomaly_category": candidate["matched_categories"][0],
                "severity": candidate["deterministic_severity"],
                "confidence_score": candidate["deterministic_confidence"],
                "audit_flags": ["REQUIRES_MANUAL_REVIEW"],
                "explanation": (
                    "O achado determinístico se mantém; revise o pagamento."
                    if portuguese
                    else "The deterministic finding stands; review the payment."
                ),
            }
            for candidate in document["candidates"]
        ],
    }


def canned_report(document: dict[str, Any], language: ProseLanguage) -> dict[str, Any]:
    """A summary that quotes the exposure, in the number format of `language`."""
    figures = document["deterministic_figures"]
    exposure = f"{figures['total_calculated_financial_exposure']:,.2f}"
    portuguese = language == "pt-BR"
    if portuguese:
        exposure = exposure.translate(str.maketrans(",.", ".,"))
    return {
        "executive_summary": (
            f"A exposição financeira calculada do razão é de {exposure} dólares."
            if portuguese
            else f"The calculated financial exposure of the ledger is {exposure} dollars."
        ),
        "total_anomalies": figures["total_detected_anomalies"],
        "severity_breakdown": figures["anomaly_counts_by_severity"],
        "key_patterns": [],
        "priority_remediation_actions": [
            {
                "priority": "IMMEDIATE",
                "control_area": "Pagamentos" if portuguese else "Payments",
                "action": (
                    "Revise cada pagamento sinalizado."
                    if portuguese
                    else "Review every flagged payment."
                ),
            }
        ],
    }


def canned_reply(contents: str, language: ProseLanguage) -> dict[str, Any]:
    """`--dry-run`: a grounded reply to the prompt of either advisor."""
    # Both prompts end in one JSON document; the report's starts with instructions.
    document = json.loads(contents[contents.index("{") :])
    write = canned_batch if "batch" in document else canned_report
    return write(document, language)


class CannedModels:
    """`--dry-run`: `canned_reply`, no network."""

    def __init__(self, language: ProseLanguage) -> None:
        self._language = language

    def generate_content(self, **kwargs: Any) -> Any:
        from google.genai import types

        reply = canned_reply(kwargs["contents"], self._language)
        return types.GenerateContentResponse.model_validate(
            {
                "candidates": [
                    {
                        "content": {"role": "model", "parts": [{"text": json.dumps(reply)}]},
                        "finish_reason": "STOP",
                    }
                ]
            }
        )


class CannedClient:
    def __init__(self, language: ProseLanguage) -> None:
        self.models = CannedModels(language)


class Capture(logging.Handler):
    def __init__(self) -> None:
        super().__init__(level=logging.INFO)
        self.messages: list[str] = []

    def emit(self, record: logging.LogRecord) -> None:
        reason = record.exc_info[1] if record.exc_info else None
        self.messages.append(
            f"{record.levelname}: {record.getMessage()}" + (f" ({reason})" if reason else "")
        )


@contextmanager
def collected_figures(service: Any) -> Iterator[dict[str, Any]]:
    """Diagnostics only: every figure the guard of `service` would refuse, by text.

    The reconciliation stops at the first one; here the guard it calls records them all and refuses
    none, so the texts and the allow-list are exactly the service's.
    """
    found: dict[str, Any] = {"texts_checked": 0, "figures_read": 0, "refused": []}

    def collect(
        texts: Any, *, allowed: list[float], exempt: Any, language: ProseLanguage
    ) -> Iterator[ProseFigure]:
        for item in texts:
            found["texts_checked"] += 1
            found["figures_read"] += len(prose_figures(item, language))
            found["refused"].extend(
                {"figure": figure.literal, "text": item[:300]}
                for figure in unverified_figures(
                    [item], allowed=allowed, exempt=exempt, language=language
                )
            )
        return iter(())

    original = service.unverified_figures
    service.unverified_figures = collect
    try:
        yield found
    finally:
        service.unverified_figures = original


def guard_of(
    service: Any, reply: str | None, reconcile: Callable[[str], dict[str, Any]]
) -> dict[str, Any]:
    """What the guard read in `reply`, and what `reconcile` says about it."""
    if not reply:
        return {"parsed": False, "refused": []}
    try:
        with collected_figures(service) as found:
            details = reconcile(reply)
    except Exception as exc:
        return {"parsed": False, "error": repr(exc)[:300], "refused": []}
    return {"parsed": True, **found, "details": details}


def observed(
    service_logger: logging.Logger,
    call: Callable[[Callable[[Settings], Any]], Any],
    settings: Settings,
    *,
    dry_run: bool,
    language: ProseLanguage,
) -> tuple[Any, dict[str, Any]]:
    """The outcome of `call(client_factory)`, and what happened on the way to it."""
    clients: list[RecordingClient] = []

    def factory(config: Settings) -> Any:
        inner = CannedClient(language) if dry_run else build_vertex_client(config)
        clients.append(RecordingClient(inner))
        return clients[-1]

    capture = Capture()
    service_logger.addHandler(capture)
    service_logger.setLevel(logging.INFO)
    started = time.perf_counter()
    try:
        outcome = call(factory)
    finally:
        service_logger.removeHandler(capture)
    seconds = round(time.perf_counter() - started, 3)
    attempts = [attempt for client in clients for attempt in client.models.attempts]
    reasons = [attempt.get("finish_reason") for attempt in attempts]
    return outcome, {
        "language": outcome.language,
        "is_fallback": outcome.is_fallback,
        "model_name": outcome.model_name,
        "attempts": [{k: v for k, v in a.items() if k != "text"} for a in attempts],
        "seconds": seconds,
        "service_log": capture.messages,
        "raw_reply": next((a["text"] for a in reversed(attempts) if a.get("text")), None),
        "checks": {
            "single_attempt": len(attempts) == 1,
            "finish_reason_stop": bool(attempts) and all(reason == "STOP" for reason in reasons),
            "no_max_tokens": "MAX_TOKENS" not in reasons,
            # SC-004: each attempt within the per-attempt timeout this run's client uses (the
            # `Settings` default, or a VERTEX_TIMEOUT_SECONDS environment variable).
            "latency_under_limit": bool(attempts)
            and all(a["seconds"] < settings.VERTEX_TIMEOUT_SECONDS for a in attempts),
            "reconciled_cleanly": not outcome.is_fallback and outcome.language == language,
        },
    }


def run(
    name: str,
    currency: str,
    transactions: list[TransactionItemInput],
    settings: Settings,
    *,
    dry_run: bool,
    language: ProseLanguage = "en",
) -> dict[str, Any]:
    baseline = svc.build_deterministic_assessment(transactions, currency=currency)

    def evaluate(factory: Callable[[Settings], Any]) -> svc.BatchAssessment:
        advisor = svc.VertexAIBatchAdvisor(settings, language=language, client_factory=factory)
        return svc.evaluate_batch(
            name, currency, transactions, settings, language=language, advisor=advisor
        )

    def reconcile(reply: str) -> dict[str, Any]:
        synthesis = svc.LLMBatchEvaluationSynthesis.model_validate_json(reply)
        reconciled = svc.reconcile_batch_synthesis(
            synthesis,
            baseline,
            model_name=settings.VERTEX_MODEL_NAME,
            batch_name=name,
            transactions=transactions,
            language=language,
        )
        return {
            "model_batch_risk_score": synthesis.batch_risk_score,
            "enrichments_returned": len(synthesis.anomalies),
            "narrative": synthesis.summary_narrative,
            "narrative_length": len(synthesis.summary_narrative),
            "longest_explanation": max(
                (len(a.explanation) for a in synthesis.anomalies), default=0
            ),
            "severities_raised": sum(
                before.severity != after.severity
                for before, after in zip(baseline.anomalies, reconciled.anomalies, strict=True)
            ),
        }

    assessment, result = observed(
        svc.logger, evaluate, settings, dry_run=dry_run, language=language
    )
    return {
        "name": name,
        "input": {
            "transactions": baseline.total_transactions,
            "candidates": baseline.anomaly_count,
            "candidates_in_prompt": min(baseline.anomaly_count, svc.PROMPT_CANDIDATES_LIMIT),
            "deterministic_score": baseline.batch_risk_score,
            "prompt_characters": len(svc.build_batch_prompt(name, currency, baseline)),
        },
        **result,
        "outcome": {
            "evaluation_mode": assessment.evaluation_mode,
            "batch_risk_score": assessment.batch_risk_score,
            "risk_tier": assessment.risk_tier,
        },
        "guard": guard_of(svc, result["raw_reply"], reconcile),
    }


def report_context() -> reports.ReportContext:
    """The first demo sample audit, as the report endpoint reads it from the database."""
    sample = demo_seed.SAMPLE_AUDITS[0]
    outcome = demo_seed.audit_sample(sample)
    findings: Sequence[Any] = outcome.anomalies
    return reports.ReportContext(
        job_id=sample.job_id,
        filename=sample.filename,
        row_count=outcome.row_count,
        column_count=outcome.column_count,
        summary=outcome.metadata_summary,
        findings=[
            reports.ReportFinding(
                anomaly_type=finding.anomaly_type,
                severity=finding.severity,
                row_index=finding.row_index,
                column_name=finding.column_name,
                observed_value=finding.observed_value,
                expected_or_threshold=finding.expected_or_threshold,
                details=finding.details,
            )
            for finding in findings
        ],
    )


def run_report(
    settings: Settings, *, dry_run: bool, language: ProseLanguage = "en"
) -> dict[str, Any]:
    context = report_context()
    exposure = reports.compute_financial_exposure(context.summary, context.findings)

    def generate(factory: Callable[[Settings], Any]) -> Any:
        advisor = reports.VertexAIAdvisor(settings, language=language, client_factory=factory)
        return reports.generate_executive_report(
            context, settings, language=language, advisor=advisor
        )

    def reconcile(reply: str) -> dict[str, Any]:
        synthesis = reports.LLMExecutiveSynthesis.model_validate_json(reply)
        reports.reconcile_synthesis(
            synthesis,
            context,
            exposure,
            model_name=settings.VERTEX_MODEL_NAME,
            generated_at=utcnow(),
            language=language,
        )
        return {
            "patterns_returned": len(synthesis.key_patterns),
            "actions_returned": len(synthesis.priority_remediation_actions),
            "summary": synthesis.executive_summary,
            "summary_length": len(synthesis.executive_summary),
        }

    report, result = observed(
        reports.logger, generate, settings, dry_run=dry_run, language=language
    )
    return {
        "name": f"Executive report of {context.filename}",
        "input": {
            "findings": len(context.findings),
            "prompt_characters": len(reports.build_advisor_prompt(context, exposure)),
        },
        **result,
        "outcome": {
            "patterns": len(report.key_patterns),
            "exposure": report.total_calculated_financial_exposure,
        },
        "guard": guard_of(reports, result["raw_reply"], reconcile),
    }


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Live Vertex AI smoke test of the batch and report advisors, in one language."
    )
    parser.add_argument(
        "--project-id",
        default=None,
        help="Google Cloud project (default: GCP_PROJECT_ID, then the credentials' project).",
    )
    parser.add_argument(
        "--location",
        default=None,
        help=f"Vertex AI location (default: VERTEX_AI_LOCATION, GCP_LOCATION, {DEFAULT_LOCATION}).",
    )
    parser.add_argument(
        "--model",
        default=None,
        help=f"Vertex AI model name (default: VERTEX_MODEL_NAME, {MODEL}).",
    )
    parser.add_argument(
        "--language",
        choices=get_args(ProseLanguage),
        default="en",
        help="The language asked of the model (default: en).",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Use a canned reply instead of Vertex AI; needs no credentials or network.",
    )
    parser.add_argument("--out", default=None, help="Also write the raw results to this JSON file.")
    args = parser.parse_args()
    # The model's text may hold characters that a redirected Windows console cannot encode.
    if isinstance(sys.stdout, io.TextIOWrapper):
        sys.stdout.reconfigure(encoding="utf-8")

    location = resolve_location(args.location)
    model = resolve_model(args.model)
    if args.dry_run:
        project, credentials = first_set(args.project_id) or "dry-run", "none (dry run)"
    else:
        try:
            project, credentials = resolve_project(args.project_id)
        except NotConfiguredError as exc:
            print(f"Not configured: {exc}", file=sys.stderr)
            return EXIT_NOT_CONFIGURED
    print(f"project: {project}\nlocation: {location}\nmodel: {model}\ncredentials: {credentials}")
    print(f"language: {args.language}")
    # The database URL and the JWT key are required by Settings and never used here.
    settings = Settings(
        ENV="local",
        DATABASE_URL="postgresql+asyncpg://quantis:quantis@127.0.0.1:5432/quantis",
        JWT_SECRET_KEY=secrets.token_urlsafe(48),
        VERTEX_AI_ENABLED=True,
        GCP_PROJECT_ID=project,
        GCP_LOCATION=location,
        VERTEX_MODEL_NAME=model,
    )
    batches = [
        (sample.batch_name, sample.currency, sample.transactions()) for sample in svc.SAMPLE_BATCHES
    ]
    batches.append(("Synthetic_15_Candidate_Smoke_Batch", "USD", synthetic_batch()))

    options = {"dry_run": args.dry_run, "language": args.language}
    results = []
    for name, currency, transactions in batches:
        results.append(run(name, currency, transactions, settings, **options))
        if not args.dry_run:
            time.sleep(3.0)
    results.append(run_report(settings, **options))
    for result in results:
        print(f"\n=== {result['name']} ===")
        print(f"  input: {json.dumps(result['input'])}")
        for number, attempt in enumerate(result["attempts"], start=1):
            print(f"  attempt {number}: {json.dumps(attempt)}")
        print(
            f"  result: language={result['language']}, is_fallback={result['is_fallback']}, "
            f"model={result['model_name']}, {result['seconds']} s, "
            f"{json.dumps(result['outcome'])}"
        )
        for message in result["service_log"]:
            print(f"  log: {message}")
        guard = result["guard"]
        if guard["parsed"]:
            print(
                f"  guard: {guard['texts_checked']} texts, {guard['figures_read']} figures read, "
                f"{len(guard['refused'])} refused"
            )
            for item in guard["refused"]:
                print(f"    refused {item['figure']!r} in: {item['text']}")
            print(f"  reply: {json.dumps(guard['details'], ensure_ascii=False)}")
        else:
            print(f"  guard: reply not parsed ({guard.get('error', 'no reply recorded')})")
        print(f"  checks: {json.dumps(result['checks'])}")
    if args.out:
        with open(args.out, "w", encoding="utf-8") as handle:
            json.dump(results, handle, indent=2, ensure_ascii=False)
        print(f"\nRaw results written to {args.out}")
    failed = [
        f"{result['name']}: {check}"
        for result in results
        for check, passed in result["checks"].items()
        if not passed
    ]
    if failed:
        print(f"\n{len(failed)} check(s) failed:")
        for line in failed:
            print(f"  {line}")
        return EXIT_CHECK_FAILED
    print(f"\nAll checks passed for {len(batches)} batches and 1 report.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
