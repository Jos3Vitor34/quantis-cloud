"""The rules engine's English prose, pinned for the pt-BR UI.

`frontend/src/i18n/localizeRules.ts` translates the deterministic report, batch narrative and
finding thresholds by pattern. It can only match wording it knows, so the exact text this
backend writes for the demo samples (and the reference ledger in `sample_data/`) is pinned in
`frontend/tests/fixtures/rulesEngineProse.json`, and the frontend suite checks that every
sentence of it is translated.

When this test fails, the backend's wording changed: regenerate the fixture with
`UPDATE_RULES_PROSE_FIXTURE=1 pytest tests/unit/test_rules_prose_fixture.py`, then run the
frontend suite and teach `localizeRules.ts` the new wording.
"""

import dataclasses
import json
import os
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from app.services import demo_seed
from app.services.batch_anomaly_service import SAMPLE_BATCHES, sample_assessment
from app.services.executive_report_service import (
    ReportContext,
    ReportFinding,
    build_deterministic_fallback_report,
    compute_financial_exposure,
)
from app.services.statistical_engine import AuditOutcome, audit_spreadsheet

REPO_ROOT = Path(__file__).resolve().parents[3]
FIXTURE = REPO_ROOT / "frontend" / "tests" / "fixtures" / "rulesEngineProse.json"
REFERENCE_LEDGER = REPO_ROOT / "sample_data" / "demo_ledger_anomalies.csv"
GENERATED_AT = datetime(2026, 10, 5, 12, 0, tzinfo=UTC)


def _audit_entry(name: str, job_id: uuid.UUID, outcome: AuditOutcome) -> dict[str, Any]:
    findings = [ReportFinding(**dataclasses.asdict(found)) for found in outcome.anomalies]
    context = ReportContext(
        job_id=job_id,
        filename=name,
        row_count=outcome.row_count,
        column_count=outcome.column_count,
        summary=outcome.metadata_summary,
        findings=findings,
    )
    report = build_deterministic_fallback_report(
        context,
        compute_financial_exposure(outcome.metadata_summary, findings),
        generated_at=GENERATED_AT,
    )
    return {
        "name": name,
        "executive_report": report.model_dump(mode="json"),
        "expected_or_threshold": sorted({found.expected_or_threshold for found in findings}),
        # Where no cell value exists, the engine writes the observed value itself.
        "engine_observed_values": sorted(
            {
                found.observed_value
                for found in findings
                if found.anomaly_type in {"DUPLICATE_EXACT", "MISSING_VALUE"}
            }
        ),
    }


def build_fixture() -> dict[str, Any]:
    audits = [
        _audit_entry(sample.filename, sample.job_id, demo_seed.audit_sample(sample))
        for sample in demo_seed.SAMPLE_AUDITS
    ]
    audits.append(
        _audit_entry(
            REFERENCE_LEDGER.name,
            uuid.UUID(int=1),
            audit_spreadsheet(
                REFERENCE_LEDGER.read_bytes(),
                "CSV",
                max_rows=100_000,
                is_demo=False,
                key_columns=None,
            ),
        )
    )
    batches = []
    for sample in SAMPLE_BATCHES:
        assessment = sample_assessment(sample)
        batches.append(
            {
                "name": sample.batch_name,
                "summary_narrative": assessment.summary_narrative,
                "anomalies": [
                    {"explanation": found.explanation, "audit_flags": list(found.audit_flags)}
                    for found in assessment.anomalies
                ],
            }
        )
    return {"audits": audits, "batches": batches}


def _serialized(fixture: dict[str, Any]) -> str:
    return json.dumps(fixture, indent=2, ensure_ascii=False) + "\n"


def test_the_frontend_fixture_pins_the_rules_engine_prose() -> None:
    expected = _serialized(build_fixture())
    if os.environ.get("UPDATE_RULES_PROSE_FIXTURE") == "1":
        FIXTURE.parent.mkdir(parents=True, exist_ok=True)
        FIXTURE.write_text(expected, encoding="utf-8", newline="\n")

    assert FIXTURE.is_file(), f"missing {FIXTURE}; see this module's docstring"
    assert FIXTURE.read_text(encoding="utf-8") == expected, (
        "the rules engine's wording changed; see this module's docstring"
    )
