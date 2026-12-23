"""The load runner (`scripts/load_test.py`), driven with a recording stand-in for the Docker CLI:
the container's limits, which settings differ from production, clean-up and the exit status.
"""

import json
import subprocess
from pathlib import Path
from typing import Any

import pytest
from scripts import load_test
from scripts.load_report import Metrics, load_limits

from app.core.config import Settings
from tests.unit.test_load_report import clean_run

IMAGE = "quantis-api:under-test"
BUDGETS = {name for name in Settings.model_fields if "_RATE_LIMIT_PER_" in name}


class FakeDocker:
    """Answers like a healthy run, except where a test says otherwise."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, ...]] = []
        self.inputs: dict[int, str] = {}
        self.fail_at: int | None = None
        self.summaries: dict[str, Metrics | None] = clean_run(load_limits())
        self.k6_exit_code = 0
        self.dies_in: str | None = None
        self.state: dict[str, Any] = {"Running": True, "OOMKilled": False, "ExitCode": 0}

    def __call__(
        self, *args: str, check: bool = True, **kwargs: Any
    ) -> subprocess.CompletedProcess[str]:
        self.calls.append(args)
        if "input" in kwargs:
            self.inputs[len(self.calls) - 1] = kwargs["input"]
        if self.fail_at == len(self.calls) - 1:
            raise subprocess.CalledProcessError(1, ("docker", *args), stderr="boom")
        return subprocess.CompletedProcess(args, *self._answer(args))

    def _answer(self, args: tuple[str, ...]) -> tuple[int, str, str]:
        # Only the API's state is set by a test; PostgreSQL is always up.
        up = {"Running": True, "OOMKilled": False, "ExitCode": 0}
        state = self.state if any(arg.endswith("-api") for arg in args) else up
        if args[0] == "inspect":
            return 0, json.dumps(state), ""
        if args[0] == "exec" and not state["Running"]:
            return 1, "", "container is not running"
        if args[-1].endswith("memory.peak"):
            return 0, f"{640 * 1024 * 1024}\n", ""
        if load_test.K6_IMAGE in args:
            phase = Path(args[-1]).stem
            if self.dies_in == phase:
                self.state = {"Running": False, "OOMKilled": True, "ExitCode": 137}
            return self.k6_exit_code, json.dumps(self.summaries[phase]) + "\n", ""
        return 0, "", ""

    def call(self, fragment: str) -> tuple[str, ...]:
        (found,) = [args for args in self.calls if fragment in args]
        return found


@pytest.fixture
def docker(monkeypatch: pytest.MonkeyPatch) -> FakeDocker:
    fake = FakeDocker()
    monkeypatch.setattr(load_test, "docker", fake)
    for name in ("GITHUB_ACTIONS", "GITHUB_STEP_SUMMARY"):
        monkeypatch.delenv(name, raising=False)
    return fake


def run(*extra: str) -> int:
    return load_test.main(["--image", IMAGE, *extra])


def api_call(docker: FakeDocker) -> tuple[str, ...]:
    return next(args for args in docker.calls if "--detach" in args and args[-1] == IMAGE)


def environment(args: tuple[str, ...]) -> dict[str, str]:
    pairs = [args[i + 1] for i, arg in enumerate(args) if arg == "--env"]
    return dict(pair.split("=", 1) for pair in pairs)


def test_the_api_runs_with_the_production_memory_and_cpu_and_no_swap(docker: FakeDocker) -> None:
    assert run() == 0

    api = api_call(docker)
    assert {"--memory=1g", "--memory-swap=1g", "--cpus=1"} <= set(api)


def test_tmp_is_memory_and_uploads_are_a_new_disk_volume(docker: FakeDocker) -> None:
    run()

    api = api_call(docker)
    assert api[api.index("--tmpfs") + 1] == "/tmp"  # noqa: S108
    volume, target = api[api.index("--volume") + 1].split(":")
    assert target == "/tmp/uploads"  # noqa: S108
    # Named volumes only: a bind mount would hide the owner the image gives the directory.
    assert ("volume", "create", volume) in docker.calls


def test_only_the_environment_and_the_per_address_budgets_differ_from_production(
    docker: FakeDocker,
) -> None:
    run()

    settings = environment(api_call(docker))
    assert settings.pop("ENV") == "local"
    assert settings.pop("VERTEX_AI_ENABLED") == "false"
    assert len(settings.pop("JWT_SECRET_KEY")) >= 64
    assert "@postgres:5432/" in settings.pop("DATABASE_URL")
    # Slots and timeouts keep their production values, so nothing else may be set.
    assert set(settings) == BUDGETS
    assert len(BUDGETS) == 10
    assert min(int(value) for value in settings.values()) >= 100_000


def test_two_runs_share_neither_secrets_nor_names(docker: FakeDocker) -> None:
    run()
    run()

    first, second = (args for args in docker.calls if "--detach" in args and args[-1] == IMAGE)
    assert environment(first)["JWT_SECRET_KEY"] != environment(second)["JWT_SECRET_KEY"]
    assert first[first.index("--name") + 1] != second[second.index("--name") + 1]


def test_images_are_pinned_and_no_port_is_published(docker: FakeDocker) -> None:
    run()

    images = {arg for args in docker.calls for arg in args if arg.startswith(("grafana/", "postg"))}
    assert images == {"grafana/k6:2.4.0", "postgres:16-alpine"}
    assert not any(arg in ("-p", "--publish", "-P") for args in docker.calls for arg in args)


def test_migrations_and_input_files_come_from_the_image_under_test(docker: FakeDocker) -> None:
    run()

    assert IMAGE in docker.call("upgrade")
    (generated,) = docker.inputs
    assert docker.inputs[generated] == Path(load_test.FIXTURES_SCRIPT).read_text(encoding="utf-8")
    assert IMAGE in docker.calls[generated]


def test_the_phases_run_one_after_the_other_against_one_api(docker: FakeDocker) -> None:
    run()

    scripts = [args[-1] for args in docker.calls if load_test.K6_IMAGE in args]
    assert scripts == ["/load/steady.js", "/load/heavy.js", "/load/saturation.js"]
    assert len([args for args in docker.calls if "--detach" in args and IMAGE in args]) == 1


def created_and_removed(docker: FakeDocker) -> tuple[set[str], set[str]]:
    created = {args[args.index("--name") + 1] for args in docker.calls if "--name" in args}
    created |= {args[-1] for args in docker.calls if args[1:2] == ("create",)}
    removed = {
        arg
        for args in docker.calls
        if args[0] == "rm" or args[1:2] == ("rm",)
        for arg in args
        if arg.startswith("quantis-load-")
    }
    return created, removed


def test_everything_it_created_and_nothing_else_is_removed(docker: FakeDocker) -> None:
    run()

    created, removed = created_and_removed(docker)
    assert created == removed
    assert len({name.rsplit("-", 1)[0] for name in removed}) == 1  # one run's id


def test_a_failure_at_any_step_still_removes_everything(
    monkeypatch: pytest.MonkeyPatch, docker: FakeDocker
) -> None:
    run()
    first_cleanup = next(i for i, args in enumerate(docker.calls) if args[0] == "rm")

    for step in range(first_cleanup):
        failing = FakeDocker()
        failing.fail_at = step
        monkeypatch.setattr(load_test, "docker", failing)

        status = run()

        created, removed = created_and_removed(failing)
        assert created <= removed, f"step {step}: {failing.calls[step]}"
        assert status in (1, 2), f"step {step}: {failing.calls[step]}"


def test_a_run_that_cannot_start_exits_with_2(
    docker: FakeDocker, capsys: pytest.CaptureFixture[str]
) -> None:
    docker.fail_at = 0

    assert run() == 2
    assert "boom" in capsys.readouterr().err


def test_a_missing_docker_exits_with_2(monkeypatch: pytest.MonkeyPatch) -> None:
    def absent(*args: str, **kwargs: Any) -> Any:
        raise FileNotFoundError("docker")

    monkeypatch.setattr(load_test, "docker", absent)

    assert run() == 2


def test_an_api_that_stops_before_it_is_healthy_exits_with_2(
    docker: FakeDocker, capsys: pytest.CaptureFixture[str]
) -> None:
    docker.state = {"Running": False, "OOMKilled": False, "ExitCode": 1}

    assert run() == 2
    assert "the API stopped while starting" in capsys.readouterr().err


def test_an_api_killed_in_a_phase_skips_the_others_and_fails(
    docker: FakeDocker, capsys: pytest.CaptureFixture[str]
) -> None:
    docker.dies_in = "heavy"

    assert run() == 1

    output = capsys.readouterr().out
    assert "OOMKilled" in output
    assert "saturation: no summary, so nothing was checked" in output
    assert not any(args[-1] == "/load/saturation.js" for args in docker.calls)


@pytest.mark.parametrize("broken", ["exit code", "output"])
def test_a_k6_that_fails_or_prints_no_summary_fails_the_run(
    broken: str, docker: FakeDocker, capsys: pytest.CaptureFixture[str]
) -> None:
    if broken == "exit code":
        docker.k6_exit_code = 107  # a script that throws in setup()
    else:
        docker.summaries = dict.fromkeys(docker.summaries)

    assert run() == 1
    assert "steady: no summary, so nothing was checked" in capsys.readouterr().out


def test_the_report_and_its_annotations_go_to_the_ci_job(
    docker: FakeDocker,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    summary = tmp_path / "summary.md"
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    steady = docker.summaries["steady"]
    assert steady is not None
    steady["poll_ms"]["values"]["p(95)"] = 300

    assert run() == 0

    assert "## Load run: Passed" in summary.read_text(encoding="utf-8")
    (annotation,) = [line for line in capsys.readouterr().out.splitlines() if line.startswith("::")]
    assert annotation.startswith("::warning::Job status (steady)")


def test_a_chosen_phase_runs_alone_and_the_memory_can_be_lowered(docker: FakeDocker) -> None:
    assert run("--phases", "heavy", "--memory", "256m") == 0

    assert [a[-1] for a in docker.calls if load_test.K6_IMAGE in a] == ["/load/heavy.js"]
    assert {"--memory=256m", "--memory-swap=256m"} <= set(api_call(docker))
