"""Ruling 3: the one-time live Vertex AI smoke test of the batch advisor (feature 004).

Runs the service's own path (`evaluate_batch`: Stage A, the prompt, `VertexAIBatchAdvisor`,
`reconcile_batch_synthesis` with the T026c numeral guard) against `VERTEX_MODEL_NAME` in
`GCP_LOCATION` (by default `gemini-4-hydrogen` in `global`) for the two demo sample batches and a
synthetic 15-candidate batch, and reports per run: each attempt's latency and `finish_reason`,
the token usage, the evaluation mode, and the fallback reason logged by the service, if any.

Run from `backend/` with Application Default Credentials (`gcloud auth application-default
login`) for a project that has the Vertex AI API enabled:

    ..\\.venv\\Scripts\\python.exe scripts\\vertex_smoke_test.py --project-id <project id>

Configuration, first match wins:

- project: `--project-id`, the `GCP_PROJECT_ID` environment variable, then the project of the
  Application Default Credentials (their quota project, for a user login);
- location: `--location`, `VERTEX_AI_LOCATION`, `GCP_LOCATION`, then the `Settings` default;
- model: `--model`, `VERTEX_MODEL_NAME`, then the `Settings` default.

The credentials are resolved with `google.auth.default()` and refreshed once before any batch
runs, so a missing or expired login stops the run instead of showing as three fallbacks. The
calls themselves go through the service's own client factory, which uses the same credentials.

`--dry-run` replaces Vertex AI with a canned grounded reply, to check the harness offline: it
needs no credentials, no project and no network. `--out results.json` also writes the raw
results, including each model reply.

Exit status: 0 when every check of every batch passed, 1 when a check failed (the output says
which), 2 when the project or the credentials are missing.
"""

import argparse
import json
import logging
import os
import secrets
import sys
import time
from typing import Any

import google.auth
from google.auth.exceptions import DefaultCredentialsError, GoogleAuthError
from google.auth.transport.requests import Request

from app.core.config import Settings
from app.schemas.batch import TransactionItemInput
from app.services import batch_anomaly_service as svc
from app.services.executive_report_service import (
    EXEMPT_PROSE_FIGURES,
    _is_audit_figure,
    _prose_figures,
    build_vertex_client,
)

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


class CannedModels:
    """`--dry-run`: one grounded enrichment per candidate, no network."""

    def generate_content(self, **kwargs: Any) -> Any:
        from google.genai import types

        document = json.loads(kwargs["contents"])
        reply = {
            "batch_risk_score": document["batch"]["deterministic_batch_risk_score"],
            "summary_narrative": (
                f"{document['batch']['anomaly_count']} of "
                f"{document['batch']['total_transactions']} transactions were flagged."
            ),
            "anomalies": [
                {
                    "row_index": candidate["row_index"],
                    "transaction_id": candidate["transaction_id"],
                    "anomaly_category": candidate["matched_categories"][0],
                    "severity": candidate["deterministic_severity"],
                    "confidence_score": candidate["deterministic_confidence"],
                    "audit_flags": ["REQUIRES_MANUAL_REVIEW"],
                    "explanation": "The deterministic finding stands; review the payment.",
                }
                for candidate in document["candidates"]
            ],
        }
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
    models = CannedModels()


class Capture(logging.Handler):
    def __init__(self) -> None:
        super().__init__(level=logging.INFO)
        self.messages: list[str] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.messages.append(f"{record.levelname}: {record.getMessage()}")


def refused_figures(
    text: str | None,
    batch_name: str,
    transactions: list[TransactionItemInput],
    baseline: svc.BatchAssessment,
    model_name: str = MODEL,
) -> dict[str, Any]:
    """Diagnostics only: every figure the guard would refuse in a recorded reply, by text.

    `reconcile_batch_synthesis` stops at the first one; here its validator is swapped for one
    that collects, so the texts and the allow-list are exactly the service's.
    """
    if not text:
        return {"parsed": False, "refused": []}
    try:
        synthesis = svc.LLMBatchEvaluationSynthesis.model_validate_json(text)
    except Exception as exc:
        return {"parsed": False, "error": repr(exc)[:300], "refused": []}
    refused: list[dict[str, str]] = []
    checked = {"texts": 0, "figures": 0}

    def collect(texts: Any, *, allowed: list[float], exempt: Any) -> None:
        for item in texts:
            checked["texts"] += 1
            for figure in _prose_figures(item):
                checked["figures"] += 1
                if figure.scale is None and (
                    figure.value in EXEMPT_PROSE_FIGURES or figure.value in exempt
                ):
                    continue
                if not _is_audit_figure(figure, allowed):
                    refused.append({"figure": figure.literal, "text": item[:300]})

    original = svc._validate_batch_prose_numerals
    svc._validate_batch_prose_numerals = collect
    try:
        reconciled = svc.reconcile_batch_synthesis(
            synthesis,
            baseline,
            model_name=model_name,
            batch_name=batch_name,
            transactions=transactions,
        )
    finally:
        svc._validate_batch_prose_numerals = original
    return {
        "parsed": True,
        "texts_checked": checked["texts"],
        "figures_read": checked["figures"],
        "refused": refused,
        "model_batch_risk_score": synthesis.batch_risk_score,
        "enrichments_returned": len(synthesis.anomalies),
        "narrative": synthesis.summary_narrative,
        "narrative_length": len(synthesis.summary_narrative),
        "longest_explanation": max((len(a.explanation) for a in synthesis.anomalies), default=0),
        "severities_raised": sum(
            1
            for before, after in zip(baseline.anomalies, reconciled.anomalies, strict=True)
            if before.severity != after.severity
        ),
    }


def run(
    name: str,
    currency: str,
    transactions: list[TransactionItemInput],
    settings: Settings,
    *,
    dry_run: bool,
) -> dict[str, Any]:
    baseline = svc.build_deterministic_assessment(transactions, currency=currency)
    holder: dict[str, Any] = {}

    def factory(config: Settings) -> Any:
        inner = CannedClient() if dry_run else build_vertex_client(config)
        holder["client"] = RecordingClient(inner)
        return holder["client"]

    advisor = svc.VertexAIBatchAdvisor(settings, client_factory=factory)
    capture = Capture()
    svc.logger.addHandler(capture)
    svc.logger.setLevel(logging.INFO)
    started = time.perf_counter()
    try:
        assessment = svc.evaluate_batch(name, currency, transactions, settings, advisor=advisor)
    finally:
        svc.logger.removeHandler(capture)
    total_seconds = round(time.perf_counter() - started, 3)
    attempts = list(getattr(getattr(holder.get("client"), "models", None), "attempts", []))
    last_text = next((a.get("text") for a in reversed(attempts) if a.get("text")), None)
    prompt = svc.build_batch_prompt(name, currency, baseline)
    result = {
        "batch": name,
        "transactions": baseline.total_transactions,
        "candidates": baseline.anomaly_count,
        "candidates_in_prompt": min(baseline.anomaly_count, svc.PROMPT_CANDIDATES_LIMIT),
        "deterministic_score": baseline.batch_risk_score,
        "deterministic_tier": baseline.risk_tier,
        "prompt_characters": len(prompt),
        "attempts": [{k: v for k, v in a.items() if k != "text"} for a in attempts],
        "evaluate_batch_seconds": total_seconds,
        "evaluation_mode": assessment.evaluation_mode,
        "is_fallback": assessment.is_fallback,
        "model_name": assessment.model_name,
        "batch_risk_score": assessment.batch_risk_score,
        "risk_tier": assessment.risk_tier,
        "service_log": capture.messages,
        "guard": refused_figures(
            last_text, name, transactions, baseline, settings.VERTEX_MODEL_NAME
        ),
        "raw_reply": last_text,
    }
    reasons = [a.get("finish_reason") for a in attempts]
    result["checks"] = {
        "single_attempt": len(attempts) == 1,
        "finish_reason_stop": bool(attempts) and all(reason == "STOP" for reason in reasons),
        "no_max_tokens": "MAX_TOKENS" not in reasons,
        # SC-004: each attempt within the per-attempt timeout this run's client uses (the
        # `Settings` default, or a VERTEX_TIMEOUT_SECONDS environment variable).
        "latency_under_limit": bool(attempts)
        and all(a["seconds"] < settings.VERTEX_TIMEOUT_SECONDS for a in attempts),
        "reconciled_cleanly": assessment.evaluation_mode == "INTELLIGENT",
    }
    return result


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Live Vertex AI smoke test of the batch advisor (feature 004, Ruling 3)."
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
        "--dry-run",
        action="store_true",
        help="Use a canned reply instead of Vertex AI; needs no credentials or network.",
    )
    parser.add_argument("--out", default=None, help="Also write the raw results to this JSON file.")
    args = parser.parse_args()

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

    results = []
    for index, (name, currency, transactions) in enumerate(batches):
        if index > 0 and not args.dry_run:
            time.sleep(3.0)
        results.append(run(name, currency, transactions, settings, dry_run=args.dry_run))
    for result in results:
        print(f"\n=== {result['batch']} ===")
        print(
            f"  {result['transactions']} transactions, {result['candidates']} candidates "
            f"({result['candidates_in_prompt']} in the prompt), deterministic "
            f"{result['deterministic_tier']} {result['deterministic_score']}, prompt "
            f"{result['prompt_characters']:,} characters"
        )
        for number, attempt in enumerate(result["attempts"], start=1):
            print(f"  attempt {number}: {json.dumps(attempt)}")
        print(
            f"  result: {result['evaluation_mode']} (is_fallback={result['is_fallback']}, "
            f"model={result['model_name']}), {result['risk_tier']} {result['batch_risk_score']}, "
            f"evaluate_batch took {result['evaluate_batch_seconds']} s"
        )
        for message in result["service_log"]:
            print(f"  log: {message}")
        guard = result["guard"]
        if guard.get("parsed"):
            print(
                f"  guard: {guard['texts_checked']} texts, {guard['figures_read']} figures read, "
                f"{len(guard['refused'])} refused; narrative {guard['narrative_length']} chars, "
                f"longest explanation {guard['longest_explanation']} chars, "
                f"{guard['enrichments_returned']} enrichments, model score "
                f"{guard['model_batch_risk_score']}, {guard['severities_raised']} severities raised"
            )
            for item in guard["refused"]:
                print(f"    refused {item['figure']!r} in: {item['text']}")
        else:
            print(f"  guard: reply not parsed ({guard.get('error', 'no reply recorded')})")
        print(f"  checks: {json.dumps(result['checks'])}")
    if args.out:
        with open(args.out, "w", encoding="utf-8") as handle:
            json.dump(results, handle, indent=2, ensure_ascii=False)
        print(f"\nRaw results written to {args.out}")
    failed = [
        f"{result['batch']}: {check}"
        for result in results
        for check, passed in result["checks"].items()
        if not passed
    ]
    if failed:
        print(f"\n{len(failed)} check(s) failed:")
        for line in failed:
            print(f"  {line}")
        return EXIT_CHECK_FAILED
    print(f"\nAll checks passed for {len(results)} batches.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
