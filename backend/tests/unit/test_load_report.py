"""The verdict of a load run (`scripts/load_report.py`): what fails it, what only warns, and that
nothing passes for lack of evidence.
"""

from typing import Any

import pytest
from scripts import load_report
from scripts.load_report import ContainerState, Limits, Metrics, judge, load_limits, render

HEALTHY = ContainerState(running=True, oom_killed=False, exit_code=0, peak_memory_mib=640)


@pytest.fixture
def limits() -> Limits:
    return load_limits()


def clean_run(limits: Limits) -> dict[str, Metrics | None]:
    """Every measure exactly on its target, and every client and job accounted for."""
    phases: dict[str, Metrics | None] = {}
    for name, phase in limits["phases"].items():
        counters = dict.fromkeys(load_report.COUNTERS, 0)
        counters["clients_finished"] = phase["users"]
        counters["jobs_accepted"] = counters["jobs_finished"] = phase["minimum_jobs"]
        metrics: dict[str, Any] = {
            counter: {"type": "counter", "values": {"count": count, "rate": 0.0}}
            for counter, count in counters.items()
        }
        for measure in limits["measures"]:
            if measure["phase"] == name:
                typical = measure.get("target_ms", 100)
                spread = dict.fromkeys(("med", "p(95)", "p(99)", "max"), typical)
                metrics[measure["metric"]] = {
                    "type": "trend",
                    "values": {**spread, "count": measure["minimum_samples"]},
                }
        phases[name] = metrics
    return phases


def edited(run: dict[str, Metrics | None], phase: str, metric: str, **values: float) -> None:
    metrics = run[phase]
    assert metrics is not None
    metrics[metric]["values"].update(values)


def test_a_clean_run_passes_without_a_warning(limits: Limits) -> None:
    verdict = judge(limits, clean_run(limits), HEALTHY)

    assert (verdict.failures, verdict.warnings) == ([], [])


@pytest.mark.parametrize(
    ("label", "phase", "metric", "stat", "target", "ceiling"),
    [
        ("Job status", "steady", "poll_ms", "p(95)", 200, 1_000),
        ("Upload or queued batch accepted", "steady", "accept_ms", "p(95)", 500, 2_500),
        ("Cached executive report", "steady", "report_cached_ms", "p(95)", 150, 750),
        ("Job status during the 100,000-row audit", "heavy", "poll_ms", "p(95)", 200, 1_000),
        (
            "Job status during the 100,000-row export",
            "heavy",
            "poll_export_ms",
            "p(95)",
            200,
            1_000,
        ),
        ("100,000-row audit", "heavy", "audit_ms", "max", 45_000, 135_000),
        ("100,000-row export", "heavy", "export_ms", "max", 30_000, 90_000),
    ],
)
def test_a_missed_target_warns_and_a_passed_ceiling_fails(
    label: str, phase: str, metric: str, stat: str, target: int, ceiling: int, limits: Limits
) -> None:
    run = clean_run(limits)

    edited(run, phase, metric, **{stat: ceiling})
    slow = judge(limits, run, HEALTHY)
    edited(run, phase, metric, **{stat: ceiling + 1})
    too_slow = judge(limits, run, HEALTHY)

    assert slow.failures == []
    assert len(slow.warnings) == 1
    assert slow.warnings[0].startswith(f"{label} ({phase})")
    assert f"{target:,} ms" in slow.warnings[0]
    assert len(too_slow.failures) == 1
    assert too_slow.failures[0].startswith(f"{label} ({phase})")
    assert f"{ceiling:,} ms" in too_slow.failures[0]


@pytest.mark.parametrize("problem", load_report.PROBLEMS)
@pytest.mark.parametrize("phase", ["steady", "heavy", "saturation"])
def test_a_single_problem_in_any_phase_fails_the_run(
    phase: str, problem: str, limits: Limits
) -> None:
    run = clean_run(limits)
    edited(run, phase, problem, count=1)
    if problem in ("jobs_lost", "jobs_failed"):
        accepted = limits["phases"][phase]["minimum_jobs"] + 1
        edited(run, phase, "jobs_accepted", count=accepted)

    verdict = judge(limits, run, HEALTHY)

    assert verdict.failures == [f"{phase}: 1 {load_report.PROBLEMS[problem]}"]


def test_the_problems_are_those_the_design_names() -> None:
    assert set(load_report.PROBLEMS) == {
        "server_errors",
        "dropped_connections",
        "unexpected_responses",
        "jobs_lost",
        "jobs_failed",
        "wrong_findings",
        "starved_clients",
        "script_errors",
    }


def test_an_accepted_job_nobody_followed_to_its_end_fails_the_run(limits: Limits) -> None:
    run = clean_run(limits)
    edited(run, "steady", "jobs_accepted", count=202)

    assert judge(limits, run, HEALTHY).failures == [
        "steady: 2 accepted jobs were never followed to their end"
    ]


def test_a_client_that_did_not_finish_fails_the_run(limits: Limits) -> None:
    run = clean_run(limits)
    edited(run, "saturation", "clients_finished", count=79)

    assert judge(limits, run, HEALTHY).failures == ["saturation: only 79 of 80 clients finished"]


def test_too_few_jobs_fail_the_run(limits: Limits) -> None:
    run = clean_run(limits)
    edited(run, "steady", "jobs_accepted", count=199)
    edited(run, "steady", "jobs_finished", count=199)

    assert judge(limits, run, HEALTHY).failures == [
        "steady: only 199 finished jobs, at least 200 are needed"
    ]


def test_too_few_samples_fail_even_when_they_are_fast(limits: Limits) -> None:
    run = clean_run(limits)
    edited(run, "steady", "poll_ms", count=199)

    assert judge(limits, run, HEALTHY).failures == [
        "Job status (steady): only 199 samples, at least 200 are needed"
    ]


def test_a_measure_or_a_counter_missing_from_the_summary_fails_the_run(limits: Limits) -> None:
    # k6 leaves a metric without samples out of its summary, so absence is not a zero.
    run = clean_run(limits)
    for name, metric in (("heavy", "export_ms"), ("saturation", "jobs_lost")):
        metrics = run[name]
        assert metrics is not None
        del metrics[metric]

    assert judge(limits, run, HEALTHY).failures == [
        "saturation: the summary has no jobs_lost",
        "100,000-row export (heavy): only 0 samples, at least 1 are needed",
    ]


def test_a_phase_without_a_summary_fails_the_run(limits: Limits) -> None:
    run = clean_run(limits)
    run["heavy"] = None

    assert judge(limits, run, HEALTHY).failures == ["heavy: no summary, so nothing was checked"]


def test_a_run_of_no_phase_fails(limits: Limits) -> None:
    assert judge(limits, {}, HEALTHY).failures == ["no phase was run"]


@pytest.mark.parametrize(
    ("container", "failure"),
    [
        (
            ContainerState(running=False, oom_killed=True, exit_code=137, peak_memory_mib=None),
            "the API container ran out of memory (OOMKilled)",
        ),
        (
            ContainerState(running=False, oom_killed=False, exit_code=1, peak_memory_mib=None),
            "the API container stopped (exit code 1)",
        ),
        # A child process can be killed while the container goes on.
        (
            ContainerState(running=True, oom_killed=True, exit_code=0, peak_memory_mib=1_024),
            "the API container ran out of memory (OOMKilled)",
        ),
    ],
    ids=["oom", "stopped", "oom-but-running"],
)
def test_a_dead_or_killed_container_fails_the_run(
    container: ContainerState, failure: str, limits: Limits
) -> None:
    assert judge(limits, clean_run(limits), container).failures == [failure]


def test_the_report_shows_the_numbers_the_expected_429s_and_the_memory(limits: Limits) -> None:
    run = clean_run(limits)
    edited(run, "saturation", "limited_argon2", count=61)
    edited(run, "steady", "poll_ms", **{"med": 12.34, "p(95)": 250, "p(99)": 301, "max": 477.7})

    text = render(limits, run, HEALTHY, judge(limits, run, HEALTHY))

    assert "| Job status | steady | 12 | 250 | 301 | 478 | 200 | 200 | 1,000 | warning |" in text
    assert "Argon2id 61" in text
    assert "640 MiB" in text
    assert "Passed" in text


def test_a_measure_without_a_ceiling_is_shown_and_never_judged(limits: Limits) -> None:
    for measure in limits["measures"]:
        if measure["metric"] == "poll_export_ms":
            del measure["target_ms"], measure["ceiling_ms"]
    run = clean_run(limits)
    edited(run, "heavy", "poll_export_ms", **{"p(95)": 9_000, "max": 9_500})
    slow = judge(limits, run, HEALTHY)
    metrics = run["heavy"]
    assert metrics is not None
    text = render(limits, run, HEALTHY, slow)
    del metrics["poll_export_ms"]
    absent = judge(limits, run, HEALTHY)

    assert (slow.failures, slow.warnings) == ([], [])
    assert (
        "| Job status during the 100,000-row export | heavy | 100 | 9,000 | 100 | 9,500 | 30 "
        "| - | - | shown |" in text
    )
    assert absent.failures == [
        "Job status during the 100,000-row export (heavy): only 0 samples, at least 30 are needed"
    ]


def test_the_report_of_a_failed_run_lists_every_failure(limits: Limits) -> None:
    run = clean_run(limits)
    run["heavy"] = None
    edited(run, "steady", "server_errors", count=3)
    dead = ContainerState(running=False, oom_killed=True, exit_code=137, peak_memory_mib=None)
    verdict = judge(limits, run, dead)

    text = render(limits, run, dead, verdict)

    assert "Failed" in text
    assert all(f"- {failure}" in text for failure in verdict.failures)
    assert "| 100,000-row export | heavy | - | - | - | - | 0 | 30,000 | 90,000 | failed |" in text


def test_the_ceilings_are_the_agreed_multiples_of_the_targets(limits: Limits) -> None:
    factors = {
        (measure["phase"], measure["metric"]): measure["ceiling_ms"] / measure["target_ms"]
        for measure in limits["measures"]
        if "target_ms" in measure
    }

    assert factors == {
        ("steady", "poll_ms"): 5,
        ("steady", "accept_ms"): 5,
        ("steady", "report_cached_ms"): 5,
        ("heavy", "poll_ms"): 5,
        ("heavy", "poll_export_ms"): 5,
        ("heavy", "audit_ms"): 3,
        ("heavy", "export_ms"): 3,
    }
