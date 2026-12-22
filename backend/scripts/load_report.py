"""The verdict of a load run: k6's summaries and the API container's state against `limits.json`.

k6 only measures; everything that passes, warns or fails is decided here. A missed target warns. A
passed ceiling fails, and so does any problem the scenarios counted, a dead container, or missing
evidence: k6 leaves a metric that got no samples out of its summary, so absence is never a zero.
"""

import json
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal, NotRequired, TypedDict, cast

LIMITS_FILE = Path(__file__).resolve().parents[1] / "load" / "limits.json"

# Counters the scenarios keep (`load/lib/client.js` declares the same names and touches each one).
PROBLEMS = {
    "server_errors": "server errors (5xx)",
    "dropped_connections": "dropped connections or timeouts",
    "unexpected_responses": "unexpected responses",
    "jobs_lost": "lost jobs (accepted, then gone or not finished in time)",
    "jobs_failed": "failed jobs",
    "wrong_findings": "jobs with the wrong number of findings",
    "starved_clients": "starved clients (never got past an expected 429)",
    "script_errors": "errors in the scenario itself",
}
PROTECTIONS = {
    "limited_argon2": "Argon2id",
    "limited_uploads": "large uploads",
    "limited_batches": "batches",
}
PROGRESS = ("clients_finished", "jobs_accepted", "jobs_finished")
COUNTERS = (*PROBLEMS, *PROTECTIONS, *PROGRESS)
SHOWN_STATS = ("med", "p(95)", "p(99)", "max")

Metrics = dict[str, Any]
Summaries = Mapping[str, Metrics | None]
Result = Literal["ok", "shown", "warning", "failed"]


class Phase(TypedDict):
    users: int
    poll_seconds: float
    job_deadline_seconds: int
    minimum_jobs: int
    seconds: NotRequired[int]
    uploaders: NotRequired[int]
    batch_senders: NotRequired[int]
    attempts: NotRequired[int]


class Measure(TypedDict):
    label: str
    phase: str
    metric: str
    stat: str
    minimum_samples: int
    # Both or neither: a measure without them is shown and never judged.
    target_ms: NotRequired[int]
    ceiling_ms: NotRequired[int]


class Limits(TypedDict):
    phases: dict[str, Phase]
    measures: list[Measure]


@dataclass(frozen=True, slots=True)
class ContainerState:
    running: bool
    oom_killed: bool
    exit_code: int
    peak_memory_mib: int | None  # shown, never judged: it includes reclaimable file cache


@dataclass(slots=True)
class Verdict:
    failures: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def load_limits() -> Limits:
    return cast(Limits, json.loads(LIMITS_FILE.read_text(encoding="utf-8")))


def judge(limits: Limits, summaries: Summaries, container: ContainerState) -> Verdict:
    """Judge the phases in `summaries`; None stands for a phase that left no summary."""
    verdict = Verdict()
    if not summaries:
        verdict.failures.append("no phase was run")
    for name, metrics in summaries.items():
        if metrics is None:
            verdict.failures.append(f"{name}: no summary, so nothing was checked")
        else:
            verdict.failures += _phase_failures(name, limits["phases"][name], metrics)
    for measure in limits["measures"]:
        if (metrics := summaries.get(measure["phase"])) is not None:
            result, message = _judge_measure(measure, metrics)
            if result == "failed":
                verdict.failures.append(message)
            elif result == "warning":
                verdict.warnings.append(message)
    if container.oom_killed:
        verdict.failures.append("the API container ran out of memory (OOMKilled)")
    elif not container.running:
        verdict.failures.append(f"the API container stopped (exit code {container.exit_code})")
    return verdict


def _phase_failures(name: str, phase: Phase, metrics: Metrics) -> list[str]:
    missing = [counter for counter in COUNTERS if counter not in metrics]
    if missing:
        return [f"{name}: the summary has no {', '.join(missing)}"]
    count = {counter: int(metrics[counter]["values"]["count"]) for counter in COUNTERS}
    failures = [f"{name}: {count[key]} {text}" for key, text in PROBLEMS.items() if count[key]]
    if count["clients_finished"] != phase["users"]:
        failures.append(
            f"{name}: only {count['clients_finished']} of {phase['users']} clients finished"
        )
    # A lost or failed job was followed to its end too, and is already listed above.
    followed = count["jobs_finished"] + count["jobs_lost"] + count["jobs_failed"]
    if count["jobs_accepted"] != followed:
        failures.append(
            f"{name}: {count['jobs_accepted'] - followed} accepted jobs were never followed "
            "to their end"
        )
    elif followed < phase["minimum_jobs"]:
        failures.append(
            f"{name}: only {followed} finished jobs, at least {phase['minimum_jobs']} are needed"
        )
    return failures


def _judge_measure(measure: Measure, metrics: Metrics | None) -> tuple[Result, str]:
    name = f"{measure['label']} ({measure['phase']})"
    values = _values(measure, metrics)
    samples = int(values.get("count", 0))
    if samples < measure["minimum_samples"]:
        needed = measure["minimum_samples"]
        return "failed", f"{name}: only {samples} samples, at least {needed} are needed"
    value = values[measure["stat"]]
    taken = f"{name}: {measure['stat']} {_number(value)} ms"
    if "target_ms" not in measure:
        return "shown", taken
    if value > measure["ceiling_ms"]:
        return "failed", f"{taken}, over the ceiling of {measure['ceiling_ms']:,} ms"
    if value > measure["target_ms"]:
        return "warning", f"{taken}, over the target of {measure['target_ms']:,} ms"
    return "ok", taken


def _values(measure: Measure, metrics: Metrics | None) -> dict[str, float]:
    return cast(dict[str, float], (metrics or {}).get(measure["metric"], {}).get("values", {}))


def _number(value: float | None) -> str:
    return "-" if value is None else f"{value:,.0f}"


def render(
    limits: Limits, summaries: Summaries, container: ContainerState, verdict: Verdict
) -> str:
    """The report, as Markdown for the terminal and the CI job summary."""
    lines = [
        f"## Load run: {'Failed' if verdict.failures else 'Passed'}",
        "",
        "| Measure | Phase | p50 | p95 | p99 | Max | Samples | Target | Ceiling | Result |",
        "| :--- | :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | :--- |",
    ]
    for measure in limits["measures"]:
        if measure["phase"] not in summaries:
            continue
        metrics = summaries[measure["phase"]]
        values = _values(measure, metrics)
        cells = [
            measure["label"],
            measure["phase"],
            *(_number(values.get(stat)) for stat in SHOWN_STATS),
            _number(values.get("count", 0)),
            _number(measure.get("target_ms")),
            _number(measure.get("ceiling_ms")),
            _judge_measure(measure, metrics)[0],
        ]
        lines.append(f"| {' | '.join(cells)} |")
    lines += ["", "Times are in milliseconds.", ""]
    for name, metrics in summaries.items():
        if metrics is not None:
            count = {key: _count(metrics, key) for key in COUNTERS}
            limited = ", ".join(f"{text} {count[key]}" for key, text in PROTECTIONS.items())
            lines.append(
                f"- {name}: {count['clients_finished']} clients, {count['jobs_finished']} jobs "
                f"finished. Expected 429s: {limited}."
            )
    peak = container.peak_memory_mib
    lines.append(
        f"- Peak container memory, with file cache: {'unknown' if peak is None else f'{peak} MiB'}."
    )
    for title, messages in (("Failures", verdict.failures), ("Warnings", verdict.warnings)):
        if messages:
            lines += ["", f"### {title}", "", *(f"- {message}" for message in messages)]
    return "\n".join(lines) + "\n"


def _count(metrics: Metrics, counter: str) -> int:
    return int(metrics.get(counter, {}).get("values", {}).get("count", 0))
