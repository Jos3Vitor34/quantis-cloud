"""Run the load test against one API container of the production size (1 GiB, 1 CPU).

From `backend/`, with Docker running and an API image built (`docker build -t quantis-api .`):

    python -m scripts.load_test --image quantis-api

It needs only Python and Docker. It starts its own network, PostgreSQL and API container, writes
the input files inside the API image, runs the k6 scenarios in `load/` one after the other, judges
them against `load/limits.json` and removes everything it created. Nothing is published on the
host and no other database is touched.

`--phases heavy` runs only some of the scenarios; `--memory 256m` shows what an out-of-memory kill
looks like.

Exit status: 0 passed, 1 a check failed, 2 the run could not start.
"""

import argparse
import json
import os
import secrets
import subprocess
import sys
import time
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any, cast

from scripts.load_report import (
    ContainerState,
    Metrics,
    Verdict,
    judge,
    load_limits,
    render,
)

# Moved by hand: Dependabot does not see them.
K6_IMAGE = "grafana/k6:2.4.0"
POSTGRES_IMAGE = "postgres:16-alpine"  # as in docker-compose.yml and ci.yml

BACKEND_DIR = Path(__file__).resolve().parents[1]
SCENARIOS_DIR = BACKEND_DIR / "load"
SAMPLES_DIR = BACKEND_DIR.parent / "sample_data"
FIXTURES_SCRIPT = BACKEND_DIR / "scripts" / "load_fixtures.py"

START_TIMEOUT_SECONDS = 60
PHASE_TIMEOUT_SECONDS = 420
API_PORT = 8080
DATABASE_URL = "postgresql+asyncpg://quantis:quantis@postgres:5432/quantis"
# All the traffic has one address, so the budgets per address must not be what limits it. The
# slots and timeouts, which protect the instance, keep their production values.
RAISED_BUDGETS = (
    "DEMO_RATE_LIMIT_PER_HOUR",
    "REGISTER_RATE_LIMIT_PER_HOUR",
    "LOGIN_RATE_LIMIT_PER_MINUTE",
    "LOGIN_ACCOUNT_RATE_LIMIT_PER_WINDOW",
    "REFRESH_RATE_LIMIT_PER_HOUR",
    "PASSWORD_CHANGE_RATE_LIMIT_PER_HOUR",
    "AUDIT_UPLOAD_RATE_LIMIT_PER_HOUR",
    "AUDIT_REPORT_RATE_LIMIT_PER_HOUR",
    "AUDIT_EXPORT_RATE_LIMIT_PER_HOUR",
    "BATCH_EVALUATION_RATE_LIMIT_PER_HOUR",
)
HEALTH_CHECK = (
    f"import urllib.request as r; r.urlopen('http://127.0.0.1:{API_PORT}/api/v1/health', timeout=5)"
)


class CannotStartError(Exception):
    """The containers never got to the point where the load could begin."""


def docker(*args: str, check: bool = True, **kwargs: Any) -> subprocess.CompletedProcess[str]:
    """Run one Docker command. Its stderr is captured unless the caller passes `stderr`."""
    options: dict[str, Any] = {"stdout": subprocess.PIPE, "stderr": subprocess.PIPE, **kwargs}
    return subprocess.run(  # noqa: S603 - fixed arguments, no shell
        ["docker", *args],  # noqa: S607 - whichever Docker the user has on PATH
        check=check,
        encoding="utf-8",
        errors="replace",
        **options,
    )


def log(message: str) -> None:
    print(f"[load] {message}", file=sys.stderr, flush=True)


class LoadRun:
    """The containers of one run. Every name carries the run's id, so clean-up is exact."""

    def __init__(self, image: str, memory: str) -> None:
        self.image = image
        self.memory = memory
        prefix = f"quantis-load-{secrets.token_hex(4)}"
        self.network = f"{prefix}-network"
        self.data = f"{prefix}-data"
        self.uploads = f"{prefix}-uploads"
        self.postgres = f"{prefix}-postgres"
        self.api = f"{prefix}-api"
        self.one_shot = f"{prefix}-setup"
        self.k6 = f"{prefix}-k6"

    def start(self) -> None:
        docker("network", "create", self.network)
        for volume in (self.data, self.uploads):
            docker("volume", "create", volume)
        self._start_postgres()
        log("writing the input files")
        # As root: a new volume mounted where the image has no directory belongs to root.
        self._run_once(
            "--interactive",
            "--user=0",
            f"--volume={self.data}:/data",
            "--entrypoint=python",
            self.image,
            "-",
            "/data",
            input=FIXTURES_SCRIPT.read_text(encoding="utf-8"),
        )
        log("applying the migrations")
        self._run_once(
            f"--network={self.network}",
            *_env(ENV="local", DATABASE_URL=DATABASE_URL, JWT_SECRET_KEY=secrets.token_hex(32)),
            self.image,
            "alembic",
            "upgrade",
            "head",
        )
        self._start_api()

    def _run_once(self, *args: str, **kwargs: Any) -> None:
        docker("run", "--rm", "--name", self.one_shot, *args, **kwargs)

    def _start_postgres(self) -> None:
        docker(
            "run",
            "--detach",
            "--name",
            self.postgres,
            f"--network={self.network}",
            "--network-alias=postgres",
            *_env(POSTGRES_USER="quantis", POSTGRES_PASSWORD="quantis", POSTGRES_DB="quantis"),  # noqa: S106
            POSTGRES_IMAGE,
        )
        # Over TCP: while it initialises, the image's temporary server listens on a socket only.
        ready = ("pg_isready", "--host=127.0.0.1", "--username=quantis", "--dbname=quantis")
        self._wait_until("PostgreSQL", self.postgres, ready)

    def _start_api(self) -> None:
        docker(
            "run",
            "--detach",
            "--name",
            self.api,
            f"--network={self.network}",
            "--network-alias=api",
            f"--memory={self.memory}",
            f"--memory-swap={self.memory}",  # the same value: no swap
            "--cpus=1",
            # As on Cloud Run, /tmp is memory. The uploads are not: in production they live in
            # Cloud Storage. The new volume gets the owner and mode of the image's /tmp/uploads.
            "--tmpfs",
            "/tmp",  # noqa: S108 - a mount point in the container
            "--volume",
            f"{self.uploads}:/tmp/uploads",
            *_env(
                ENV="local",
                VERTEX_AI_ENABLED="false",
                DATABASE_URL=DATABASE_URL,
                JWT_SECRET_KEY=secrets.token_hex(32),
                **dict.fromkeys(RAISED_BUDGETS, "1000000"),
            ),
            self.image,
        )
        self._wait_until("the API", self.api, ("python", "-c", HEALTH_CHECK))

    def _wait_until(self, what: str, container: str, probe: Sequence[str]) -> None:
        log(f"waiting for {what}")
        deadline = time.monotonic() + START_TIMEOUT_SECONDS
        while time.monotonic() < deadline:
            if docker("exec", container, *probe, check=False).returncode == 0:
                return
            if not self._state(container)["Running"]:
                raise CannotStartError(f"{what} stopped while starting")
            time.sleep(0.5)
        raise CannotStartError(f"{what} was not ready within {START_TIMEOUT_SECONDS} s")

    def run_phase(self, phase: str) -> Metrics | None:
        """k6's metrics for one scenario, or None when it left no usable summary."""
        log(f"running the {phase} phase")
        try:
            done = docker(
                "run",
                "--rm",
                "--name",
                self.k6,
                f"--network={self.network}",
                f"--volume={self.data}:/data:ro",
                _read_only(SCENARIOS_DIR, "/load"),
                _read_only(SAMPLES_DIR, "/samples"),
                *_env(BASE_URL=f"http://api:{API_PORT}/api/v1"),
                K6_IMAGE,
                "run",
                "--quiet",
                f"/load/{phase}.js",
                check=False,
                stderr=None,  # k6's log goes straight to the terminal
                timeout=PHASE_TIMEOUT_SECONDS,
            )
        except subprocess.TimeoutExpired:
            log(f"the {phase} phase did not end within {PHASE_TIMEOUT_SECONDS} s")
            docker("rm", "--force", self.k6, check=False)
            return None
        if done.returncode != 0:
            log(f"k6 ended the {phase} phase with exit code {done.returncode}")
            return None
        return _parse_summary(done.stdout)

    def api_state(self) -> ContainerState:
        state = self._state(self.api)
        peak = docker("exec", self.api, "cat", "/sys/fs/cgroup/memory.peak", check=False)
        peak_bytes = peak.stdout.strip() if peak.returncode == 0 else ""
        return ContainerState(
            running=state["Running"],
            oom_killed=state["OOMKilled"],
            exit_code=state["ExitCode"],
            peak_memory_mib=int(peak_bytes) // 2**20 if peak_bytes.isdigit() else None,
        )

    def _state(self, container: str) -> dict[str, Any]:
        found = docker("inspect", "--format={{json .State}}", container)
        return cast(dict[str, Any], json.loads(found.stdout))

    def api_log(self) -> str:
        done = docker("logs", "--tail=100", self.api, check=False, stderr=subprocess.STDOUT)
        return done.stdout

    def remove(self) -> None:
        """Remove this run's containers, network and volumes, whichever of them exist."""
        containers = (self.k6, self.one_shot, self.api, self.postgres)
        docker("rm", "--force", "--volumes", *containers, check=False)
        docker("network", "rm", self.network, check=False)
        docker("volume", "rm", "--force", self.data, self.uploads, check=False)


def _env(**values: str) -> list[str]:
    return [part for name, value in values.items() for part in ("--env", f"{name}={value}")]


def _read_only(source: Path, target: str) -> str:
    # `--mount`, because the colon of a Windows drive would split a `--volume` value.
    return f"--mount=type=bind,source={source},target={target},readonly"


def _parse_summary(stdout: str) -> Metrics | None:
    try:
        summary = json.loads(stdout)
    except ValueError:
        return None
    return summary if isinstance(summary, dict) else None


def publish(report: str, verdict: Verdict) -> None:
    print(report)
    if path := os.environ.get("GITHUB_STEP_SUMMARY"):
        with Path(path).open("a", encoding="utf-8") as summary:
            summary.write(report)
    if os.environ.get("GITHUB_ACTIONS"):
        for level, messages in (("error", verdict.failures), ("warning", verdict.warnings)):
            for message in messages:
                print(f"::{level}::{message}")


def _attempt(run: LoadRun, phases: Sequence[str]) -> int:
    limits = load_limits()
    try:
        run.start()
    except CannotStartError as error:
        log(f"could not start: {error}\n{run.api_log()}")
        return 2
    summaries: dict[str, Metrics | None] = dict.fromkeys(phases)
    state = run.api_state()
    for phase in phases:
        summaries[phase] = run.run_phase(phase)
        state = run.api_state()
        if not state.running:
            log("the API container is gone; skipping the other phases")
            break
    verdict = judge(limits, summaries, state)
    if verdict.failures:
        log(f"the end of the API's log:\n{run.api_log()}")
    publish(render(limits, summaries, state, verdict), verdict)
    return 1 if verdict.failures else 0


def main(argv: Sequence[str] | None = None) -> int:
    phases = list(load_limits()["phases"])
    parser = argparse.ArgumentParser(description="Load test one API container.")
    parser.add_argument("--image", required=True, help="the API image to test")
    parser.add_argument("--memory", default="1g", help="the API container's memory (1g)")
    parser.add_argument("--phases", nargs="+", choices=phases, default=phases)
    options = parser.parse_args(argv)

    run = LoadRun(options.image, options.memory)
    try:
        return _attempt(run, options.phases)
    except subprocess.CalledProcessError as error:
        log(f"a Docker command failed: {' '.join(error.cmd[:4])} ...\n{error.stderr}")
        return 2
    except FileNotFoundError as error:
        log(f"Docker is not installed or a file is missing: {error}")
        return 2
    finally:
        _quietly(run.remove)


def _quietly(clean_up: Callable[[], None]) -> None:
    try:
        clean_up()
    except (OSError, subprocess.SubprocessError) as error:
        log(f"could not clean up: {error}")


if __name__ == "__main__":
    sys.exit(main())
