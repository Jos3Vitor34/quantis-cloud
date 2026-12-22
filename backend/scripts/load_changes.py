"""Decide in CI whether this run needs the load test, which costs a few Actions minutes.

Only a pull request that changes nothing under `RELEVANT` skips it. A push to `main` never does: a
docs-only push could otherwise deploy an earlier backend change whose own run failed or was
cancelled. When the change cannot be read, the test runs.

Writes `run=true` or `run=false` to `GITHUB_OUTPUT`. It expects the checkout of a pull request's
merge commit with `fetch-depth: 2`, whose first parent is the base branch.
"""

import os
import subprocess
import sys
from pathlib import Path

RELEVANT = ("backend/", "sample_data/", ".github/workflows/ci.yml")


def changed_files() -> list[str] | None:
    """What the pull request changes, or None when that cannot be told."""
    try:
        # A second parent proves that HEAD is the merge commit, so its first parent is the base.
        _git("rev-parse", "--verify", "--quiet", "HEAD^2")
        # A move counts for both of its paths, and `-z` keeps Git from quoting unusual names.
        names = _git("diff", "--name-only", "--no-renames", "-z", "HEAD^1", "HEAD")
    except (OSError, subprocess.CalledProcessError) as error:
        print(f"Could not read the change, so the load test runs: {error}")
        return None
    return [name for name in names.split("\0") if name]


def _git(*args: str) -> str:
    return subprocess.run(  # noqa: S603 - fixed arguments, no shell
        ["git", *args],  # noqa: S607 - the runner's Git
        check=True,
        capture_output=True,
        encoding="utf-8",
    ).stdout


def is_needed(event: str) -> bool:
    if event != "pull_request":
        return True
    files = changed_files()
    return files is None or any(name.startswith(RELEVANT) for name in files)


def main() -> int:
    needed = is_needed(os.environ.get("GITHUB_EVENT_NAME", ""))
    if not needed:
        print(f"::notice::Load test skipped: nothing changed in {', '.join(RELEVANT)}.")
    with Path(os.environ["GITHUB_OUTPUT"]).open("a", encoding="utf-8") as output:
        output.write(f"run={'true' if needed else 'false'}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
