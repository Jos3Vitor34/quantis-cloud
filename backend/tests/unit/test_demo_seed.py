"""The preloaded demo sample audits (T032): fixed ids and deterministic, realistic findings."""

import io
import time
import uuid
import zipfile
from concurrent.futures import ThreadPoolExecutor
from types import ModuleType
from typing import Any

import pytest

from app.services import batch_anomaly_service, demo_seed
from app.services.statistical_engine import AuditOutcome

ALL_ANOMALY_TYPES = {
    "BENFORD_VIOLATION",
    "OUTLIER_IQR",
    "OUTLIER_MODIFIED_ZSCORE",
    "DUPLICATE_EXACT",
    "DUPLICATE_PARTIAL",
    "FORMULA_INJECTION",
    "MISSING_VALUE",
}


def outcome_of(filename: str) -> AuditOutcome:
    [sample] = [s for s in demo_seed.SAMPLE_AUDITS if s.filename == filename]
    return demo_seed.audit_sample(sample)


@pytest.mark.parametrize(
    ("module", "step", "samples"),
    [
        (demo_seed, "audit_sample", len(demo_seed.SAMPLE_AUDITS)),
        (batch_anomaly_service, "sample_assessment", len(batch_anomaly_service.SAMPLE_BATCHES)),
    ],
    ids=["audits", "batches"],
)
def test_simultaneous_first_visits_build_the_samples_once(
    module: ModuleType, step: str, samples: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Each visit used to build its own copy while holding a database connection, so on an empty
    # database a burst of twenty waited for up to 2 s.
    build = getattr(module, step)
    built: list[Any] = []

    def slow_build(sample: Any) -> Any:
        built.append(sample)
        time.sleep(0.05)
        return build(sample)

    monkeypatch.setattr(module, step, slow_build)
    module._build_sample_rows.cache_clear()

    with ThreadPoolExecutor(4) as visits:
        pending = [visits.submit(module._sample_rows) for _ in range(4)]
        first, *others = [visit.result() for visit in pending]

    assert len(built) == samples
    assert all(rows is first for rows in others)


def test_there_are_two_samples_with_the_specified_files() -> None:
    assert [(s.filename, s.file_format) for s in demo_seed.SAMPLE_AUDITS] == [
        ("Q3_2026_Accounts_Payable_Ledger.xlsx", "XLSX"),
        ("FY2026_Travel_Expense_Reimbursements.csv", "CSV"),
    ]


def test_sample_ids_are_uuid5_of_the_seed_version_and_filename() -> None:
    assert demo_seed.SAMPLE_SEED_VERSION == 2
    for sample in demo_seed.SAMPLE_AUDITS:
        assert sample.job_id == uuid.uuid5(
            demo_seed.SAMPLE_NAMESPACE, f"v{demo_seed.SAMPLE_SEED_VERSION}:{sample.filename}"
        )
        assert sample.job_id.version == 5


def test_the_samples_have_the_row_numbers_of_their_sheets() -> None:
    for job, anomalies in demo_seed._sample_rows():
        assert job["row_index_basis"] == "PHYSICAL"
        # The header is row 1 and no row is blank, so the last one is `row_count + 1`.
        numbers = [row["row_index"] for row in anomalies if row["row_index"] is not None]
        assert 2 <= min(numbers) <= max(numbers) <= job["row_count"] + 1


# Re-pin only together with a SAMPLE_SEED_VERSION bump: the new ids make every database replace
# its stored copy of the samples on the next demo read.
SAMPLE_AUDITS_FINGERPRINT = "7ce683a299e4b4e65838219c61bd9359c6885d2639187f23024b40f961d7b6e8"


def test_sample_fingerprint_is_pinned() -> None:
    assert demo_seed.sample_fingerprint() == SAMPLE_AUDITS_FINGERPRINT, (
        "Sample output changed: bump SAMPLE_SEED_VERSION and re-pin this fingerprint."
    )


def test_anomaly_ids_are_uuid5_derived_from_the_job_and_rank() -> None:
    job_id = demo_seed.SAMPLE_AUDITS[0].job_id

    assert demo_seed.anomaly_id(job_id, 0) == uuid.uuid5(job_id, "0")
    assert demo_seed.anomaly_id(job_id, 0) != demo_seed.anomaly_id(job_id, 1)


@pytest.mark.parametrize("sample", demo_seed.SAMPLE_AUDITS, ids=lambda s: s.file_format)
def test_sample_audits_are_deterministic(sample: demo_seed.SampleAudit) -> None:
    # Compared after auditing: an XLSX zip embeds its save time, but its cells do not change.
    assert demo_seed.audit_sample(sample) == demo_seed.audit_sample(sample)


def test_the_payables_ledger_violates_benford_on_its_amounts() -> None:
    outcome = outcome_of("Q3_2026_Accounts_Payable_Ledger.xlsx")

    statuses = {a.column_name: a.status for a in outcome.metadata_summary.benford_analyses}
    assert statuses["amount_usd"] == "VIOLATION"
    assert outcome.metadata_summary.sheet_name == "AP Ledger Q3"


def test_the_travel_claims_conform_to_benford() -> None:
    outcome = outcome_of("FY2026_Travel_Expense_Reimbursements.csv")

    statuses = {a.column_name: a.status for a in outcome.metadata_summary.benford_analyses}
    assert statuses["amount_usd"] == "CONFORMS"


@pytest.mark.parametrize("sample", demo_seed.SAMPLE_AUDITS, ids=lambda s: s.file_format)
def test_each_sample_has_several_kinds_of_finding_below_the_cap(
    sample: demo_seed.SampleAudit,
) -> None:
    outcome = demo_seed.audit_sample(sample)

    assert len({f.anomaly_type for f in outcome.anomalies}) >= 3
    # Every finding is persisted, so the report shows the whole picture.
    assert outcome.total_anomalies == len(outcome.anomalies) <= 200


def test_the_samples_show_every_kind_of_finding_between_them() -> None:
    kinds = {
        finding.anomaly_type
        for sample in demo_seed.SAMPLE_AUDITS
        for finding in demo_seed.audit_sample(sample).anomalies
    }

    assert kinds == ALL_ANOMALY_TYPES


def test_the_payables_workbook_records_fixed_document_times() -> None:
    # openpyxl stamps "now" by default, which changes the file size (and the fingerprint).
    with zipfile.ZipFile(io.BytesIO(demo_seed.build_payables_ledger())) as archive:
        core = archive.read("docProps/core.xml").decode()

    created = demo_seed.SAMPLE_AUDITS[0].created_at.strftime("%Y-%m-%dT%H:%M:%SZ")
    assert f">{created}</dcterms:created>" in core
    assert f">{created}</dcterms:modified>" in core


def test_the_payables_workbook_is_stored_uncompressed() -> None:
    # Its length is persisted (file_size_bytes); deflate output depends on the zlib build.
    with zipfile.ZipFile(io.BytesIO(demo_seed.build_payables_ledger())) as archive:
        assert {info.compress_type for info in archive.infolist()} == {zipfile.ZIP_STORED}


def test_the_fingerprint_ignores_float_noise_inside_text() -> None:
    noisy = [{"expected_or_threshold": "Within [-5291.86125, 10595.228749999998]"}]
    clean = [{"expected_or_threshold": "Within [-5291.86125, 10595.22875]"}]

    assert demo_seed.fingerprint_rows(noisy) == demo_seed.fingerprint_rows(clean)
    assert demo_seed.fingerprint_rows(clean) != demo_seed.fingerprint_rows(
        [{"expected_or_threshold": "Within [-5291.86125, 10595.3]"}]
    )
