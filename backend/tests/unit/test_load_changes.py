"""When a CI run may skip the load test (`scripts/load_changes.py`), on real Git repositories: only
a pull request that clearly touches nothing relevant. Every doubt means the test runs.
"""

import subprocess
from collections.abc import Callable
from pathlib import Path

import pytest
from scripts import load_changes

Repo = Callable[..., Path]


def git(directory: Path, *args: str) -> None:
    identity = ("-c", "user.name=Test", "-c", "user.email=test@quantis.io")
    subprocess.run(  # noqa: S603
        ["git", *identity, "-c", "commit.gpgsign=false", *args],  # noqa: S607
        cwd=directory,
        check=True,
        capture_output=True,
    )


def commit(directory: Path, *files: str) -> None:
    for name in files:
        path = directory / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"{path.read_text() if path.exists() else ''}change\n")
    git(directory, "add", "--all")
    git(directory, "commit", "--message", "change")


@pytest.fixture
def pull_request(tmp_path: Path) -> Repo:
    """What `actions/checkout` leaves for a pull request: a shallow clone of the merge commit."""

    def build(*files: str, move: tuple[str, str] | None = None, depth: int = 2) -> Path:
        origin = tmp_path / "origin"
        origin.mkdir()
        git(origin, "init", "--initial-branch=main")
        commit(origin, "README.md", "backend/app/main.py", "docs/a.md")
        git(origin, "switch", "--create", "feature")
        for name in files:  # several commits, so the last one alone would not tell
            commit(origin, name)
        if move:
            git(origin, "mv", *move)
            git(origin, "commit", "--message", "move")
        git(origin, "switch", "main")
        commit(origin, "backend/alembic/other.py")  # main moved on: not this pull request's change
        git(origin, "merge", "--no-ff", "feature", "--message", "merge")
        git(tmp_path, "clone", f"--depth={depth}", origin.as_uri(), "clone")
        return tmp_path / "clone"

    return build


def decide(monkeypatch: pytest.MonkeyPatch, directory: Path, event: str = "pull_request") -> str:
    output = directory / "github-output"
    monkeypatch.chdir(directory)
    monkeypatch.setenv("GITHUB_EVENT_NAME", event)
    monkeypatch.setenv("GITHUB_OUTPUT", str(output))
    assert load_changes.main() == 0
    return output.read_text()


@pytest.mark.parametrize(
    "files",
    [
        ("backend/app/main.py", "docs/a.md"),
        ("sample_data/new.csv",),
        (".github/workflows/ci.yml",),
        ("backend/app/coração.py",),  # Git quotes such a name unless asked not to
    ],
    ids=["backend-then-docs", "samples", "workflow", "non-ascii"],
)
def test_a_pull_request_that_touches_the_api_runs_it(
    files: tuple[str, ...], pull_request: Repo, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert decide(monkeypatch, pull_request(*files)) == "run=true\n"


def test_moving_a_file_out_of_the_backend_runs_it(
    pull_request: Repo, monkeypatch: pytest.MonkeyPatch
) -> None:
    clone = pull_request(move=("backend/app/main.py", "docs/main.py"))

    assert decide(monkeypatch, clone) == "run=true\n"


def test_a_pull_request_that_touches_nothing_relevant_skips_it_with_a_notice(
    pull_request: Repo, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    clone = pull_request("docs/a.md", "frontend/src/App.tsx", ".github/workflows/cd.yml")

    assert decide(monkeypatch, clone) == "run=false\n"
    assert "::notice::" in capsys.readouterr().out


@pytest.mark.parametrize("event", ["push", "workflow_dispatch", ""])
def test_anything_but_a_pull_request_runs_it(
    event: str, pull_request: Repo, monkeypatch: pytest.MonkeyPatch
) -> None:
    # On main a skip would let a docs-only push deploy a backend change whose own run failed.
    assert decide(monkeypatch, pull_request("docs/a.md"), event) == "run=true\n"


def test_a_checkout_without_the_base_runs_it(
    pull_request: Repo, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert decide(monkeypatch, pull_request("docs/a.md", depth=1)) == "run=true\n"


def test_a_checkout_that_is_not_a_merge_commit_runs_it(
    pull_request: Repo, monkeypatch: pytest.MonkeyPatch
) -> None:
    clone = pull_request("docs/a.md")
    commit(clone, "docs/b.md")  # its parent is not the base branch

    assert decide(monkeypatch, clone) == "run=true\n"


def test_no_repository_at_all_runs_it(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path.parent))

    assert decide(monkeypatch, tmp_path) == "run=true\n"
