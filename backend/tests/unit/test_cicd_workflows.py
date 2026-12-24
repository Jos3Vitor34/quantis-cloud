"""Structural checks of the GitHub Actions workflows (feature 004, US1, FR-001 to FR-004).

The workflows cannot run locally, so these tests parse `.github/workflows/ci.yml` and `cd.yml`
and pin what `research.md` section 1 requires of them: the quality gates, keyless Workload
Identity Federation, the `--no-traffic` candidate deployment, and a smoke check that stands
between every candidate and live traffic.
"""

import re
import tomllib
from pathlib import Path
from typing import Any

import pytest
import yaml

WORKFLOWS_DIR = Path(__file__).resolve().parents[3] / ".github" / "workflows"

SMOKE_CURL_FLAGS = (
    "--fail",
    "--silent",
    "--show-error",
    "--retry 3",
    "--retry-delay 5",
    "--retry-all-errors",
)
STATIC_CREDENTIAL_MARKERS = (
    "credentials_json",
    "GCP_SA_KEY",
    "service_account_key",
    "GOOGLE_APPLICATION_CREDENTIALS",
    "private_key",
    "gcloud auth activate-service-account",
    "--key-file",
)


def workflow_text(name: str) -> str:
    path = WORKFLOWS_DIR / name
    assert path.is_file(), f".github/workflows/{name} does not exist"
    return path.read_text(encoding="utf-8")


def workflow(name: str) -> dict[str, Any]:
    loaded = yaml.safe_load(workflow_text(name))
    assert isinstance(loaded, dict)
    # YAML 1.1 reads the bare key `on` as the boolean True.
    return {("on" if key is True else key): value for key, value in loaded.items()}


def triggers(document: dict[str, Any]) -> dict[str, Any]:
    value = document["on"]
    assert isinstance(value, dict), "the workflow must declare its triggers as a mapping"
    return value


def steps(job: dict[str, Any]) -> list[dict[str, Any]]:
    return list(job["steps"])


def all_steps(document: dict[str, Any]) -> list[dict[str, Any]]:
    return [step for job in document["jobs"].values() for step in steps(job)]


def commands(script: str) -> list[str]:
    """The shell commands of a `run` script, with line continuations joined."""
    joined = re.sub(r"\\\r?\n\s*", " ", script)
    return [line.strip() for line in joined.splitlines() if line.strip()]


def pinned_actions(name: str) -> list[tuple[str, str, str]]:
    """`(action, commit, release)` of each `uses: owner/action@<commit> # vX.Y.Z` line, in order.

    Read from the text, because the release is a YAML comment. Other forms are not matched.
    """
    line = re.compile(r"uses: ([\w.-]+/[\w./-]+)@([0-9a-f]{40}) # (v\d+\.\d+\.\d+)$", re.MULTILINE)
    return [(m[1], m[2], m[3]) for m in line.finditer(workflow_text(name).replace("\r\n", "\n"))]


def step_commands(step: dict[str, Any]) -> list[str]:
    return commands(step.get("run", ""))


def job_commands(job: dict[str, Any]) -> list[str]:
    return [command for step in steps(job) for command in step_commands(step)]


def position(lines: list[str], fragment: str) -> int:
    """Index of the first command containing `fragment`."""
    for index, line in enumerate(lines):
        if fragment in line:
            return index
    raise AssertionError(f"no command contains {fragment!r}")


def step_index(job: dict[str, Any], fragment: str, *, last: bool = False) -> int:
    matches = [
        index
        for index, step in enumerate(steps(job))
        if any(fragment in command for command in step_commands(step))
    ]
    assert matches, f"no step runs {fragment!r}"
    return matches[-1] if last else matches[0]


def working_directory(job: dict[str, Any]) -> str | None:
    value = job.get("defaults", {}).get("run", {}).get("working-directory")
    return value if isinstance(value, str) else None


# --- ci.yml -----------------------------------------------------------------------------------


def test_ci_runs_on_pull_requests_to_main_and_on_pushes_to_main() -> None:
    on = triggers(workflow("ci.yml"))

    assert on["pull_request"]["branches"] == ["main"]
    # A branch with a pull request is checked by the pull_request run; a push run of every
    # branch would run the same jobs twice. CD follows the push run on main.
    assert on["push"]["branches"] == ["main"]


def test_ci_cancels_superseded_runs_of_the_same_ref() -> None:
    concurrency = workflow("ci.yml")["concurrency"]

    assert concurrency["cancel-in-progress"] is True
    assert "github.ref" in concurrency["group"]


def test_ci_token_is_read_only() -> None:
    assert workflow("ci.yml")["permissions"] == {"contents": "read", "pull-requests": "read"}


def test_ci_scans_the_full_history_for_secrets_with_gitleaks() -> None:
    jobs = workflow("ci.yml")["jobs"]
    scanning = [
        job
        for job in jobs.values()
        if any(step.get("uses", "").startswith("gitleaks/gitleaks-action@") for step in steps(job))
    ]
    assert len(scanning) == 1, "exactly one job must run gitleaks/gitleaks-action"

    checkout = next(
        step for step in steps(scanning[0]) if step.get("uses", "").startswith("actions/checkout@")
    )
    # A shallow clone would hide every commit but the last from the scan.
    assert checkout["with"]["fetch-depth"] == 0


def test_ci_backend_job_provisions_postgres_16_on_ipv4_loopback() -> None:
    backend = workflow("ci.yml")["jobs"]["backend-ci"]
    postgres = backend["services"]["postgres"]

    assert postgres["image"] == "postgres:16-alpine"
    assert postgres["ports"] == ["127.0.0.1:5432:5432"]
    assert "pg_isready" in postgres["options"]
    assert "@127.0.0.1:5432/" in backend["env"]["DATABASE_URL"]
    assert backend["env"]["DATABASE_URL"].startswith("postgresql+asyncpg://")
    assert backend["env"]["ENV"] == "local"


def test_ci_backend_job_runs_every_gate_in_order_from_the_backend_directory() -> None:
    backend = workflow("ci.yml")["jobs"]["backend-ci"]
    lines = job_commands(backend)

    assert working_directory(backend) == "backend"
    order = [
        position(lines, fragment)
        for fragment in (
            "uv sync --frozen --extra dev",
            "ruff check .",
            "ruff format --check .",
            "mypy app tests",
            "alembic upgrade head",
            "pytest --cov=app",
        )
    ]
    assert order == sorted(order)
    assert len(set(order)) == len(order)


def test_ci_backend_job_uses_python_3_12() -> None:
    backend = workflow("ci.yml")["jobs"]["backend-ci"]
    setup_uv = next(
        step for step in steps(backend) if step.get("uses", "").startswith("astral-sh/setup-uv@")
    )

    assert str(setup_uv["with"]["python-version"]) == "3.12"


def test_ci_does_not_commit_a_jwt_secret() -> None:
    backend = workflow("ci.yml")["jobs"]["backend-ci"]

    assert "JWT_SECRET_KEY" not in backend.get("env", {})
    assert not any("JWT_SECRET_KEY" in step.get("env", {}) for step in steps(backend))
    # Generated per run instead.
    assert any(
        "JWT_SECRET_KEY=" in command and "GITHUB_ENV" in command
        for command in job_commands(backend)
    )


def test_ci_frontend_job_runs_every_gate_in_order_from_the_frontend_directory() -> None:
    frontend = workflow("ci.yml")["jobs"]["frontend-ci"]
    lines = job_commands(frontend)

    assert working_directory(frontend) == "frontend"
    order = [
        lines.index(command)
        for command in (
            "npm ci",
            "npm run lint",
            "npx tsc --noEmit",
            "npx vitest run",
            "npm run build",
        )
    ]
    assert order == sorted(order)


@pytest.mark.parametrize("name", ["ci.yml", "cd.yml"])
def test_no_step_or_job_may_fail_silently(name: str) -> None:
    document = workflow(name)

    for job_id, job in document["jobs"].items():
        assert "continue-on-error" not in job, f"job {job_id} tolerates failure"
        for step in steps(job):
            assert "continue-on-error" not in step, f"a step of {job_id} tolerates failure"
            assert "|| true" not in step.get("run", ""), f"a step of {job_id} swallows errors"


@pytest.mark.parametrize("name", ["ci.yml", "cd.yml"])
def test_every_action_is_pinned_to_a_commit_and_names_its_release(name: str) -> None:
    # Whoever controls an action's repository can move its tags, and the CD job holds a token that
    # deploys. A commit cannot be moved. Dependabot updates the commit and the comment together.
    used = [step["uses"] for step in all_steps(workflow(name)) if "uses" in step]
    pinned = pinned_actions(name)

    assert used
    assert [f"{action}@{commit}" for action, commit, _release in pinned] == used
    # One commit per action across both workflows, so none is left behind on an older one.
    everywhere = set(pinned_actions("ci.yml") + pinned_actions("cd.yml"))
    assert len(everywhere) == len({action for action, _commit, _release in everywhere})


# The first major version of each action that runs on Node 24. GitHub removed Node 20 from its
# hosted runners on 2026-09-16; Node 20 actions only run because the runner forces Node 24 on them.
FIRST_NODE_24_MAJOR = {
    "actions/checkout": 5,
    "actions/setup-node": 5,
    "astral-sh/setup-uv": 7,
    "gitleaks/gitleaks-action": 3,
    "google-github-actions/auth": 3,
    "google-github-actions/setup-gcloud": 3,
}


@pytest.mark.parametrize("name", ["ci.yml", "cd.yml"])
def test_every_action_runs_on_node_24(name: str) -> None:
    for action, _commit, release in pinned_actions(name):
        assert action in FIRST_NODE_24_MAJOR, f"{action}: check its runtime, then list it here"
        assert int(release[1:].split(".")[0]) >= FIRST_NODE_24_MAJOR[action], f"{action} {release}"


# --- cd.yml -----------------------------------------------------------------------------------


def deploy_job() -> dict[str, Any]:
    jobs = workflow("cd.yml")["jobs"]
    # One job: a later step cannot run unless every earlier step succeeded.
    assert list(jobs) == ["deploy"]
    job = jobs["deploy"]
    assert isinstance(job, dict)
    return job


DEPLOY_SHA = "${{ github.event.workflow_run.head_sha || github.sha }}"


def test_cd_runs_after_ci_completes_on_main_and_on_manual_dispatch_only() -> None:
    on = triggers(workflow("cd.yml"))

    assert set(on) == {"workflow_run", "workflow_dispatch"}
    assert on["workflow_run"] == {
        "workflows": [workflow("ci.yml")["name"]],
        "types": ["completed"],
        "branches": ["main"],
    }


def test_cd_deploys_only_a_commit_whose_ci_push_run_succeeded_or_a_dispatch_from_main() -> None:
    condition = " ".join(str(deploy_job()["if"]).split())

    assert condition == (
        "github.event_name == 'workflow_dispatch' && github.ref == 'refs/heads/main' || "
        "github.event_name == 'workflow_run' && "
        "github.event.workflow_run.conclusion == 'success' && "
        "github.event.workflow_run.event == 'push'"
    )


def test_cd_checks_out_and_deploys_the_commit_ci_verified() -> None:
    # Under workflow_run, github.sha is main's latest commit, which may be newer than CI's.
    document = workflow("cd.yml")
    assert document["env"]["DEPLOY_SHA"] == DEPLOY_SHA
    [checkout] = [
        step for step in steps(deploy_job()) if step.get("uses", "").startswith("actions/checkout@")
    ]
    assert checkout["with"] == {"ref": "${{ env.DEPLOY_SHA }}"}
    # No other reference to the triggering commit: everything goes through DEPLOY_SHA.
    assert "github.sha" not in workflow_text("cd.yml").replace(DEPLOY_SHA, "")
    assert "GITHUB_SHA" not in workflow_text("cd.yml")


def test_cd_serializes_deployments_without_cancelling_a_running_one() -> None:
    assert workflow("cd.yml")["concurrency"] == {
        "group": "cd-production",
        "cancel-in-progress": False,
    }


def test_cd_permissions_are_exactly_contents_read_and_id_token_write() -> None:
    document = workflow("cd.yml")

    assert document["permissions"] == {"contents": "read", "id-token": "write"}
    assert "permissions" not in document["jobs"]["deploy"]


def test_cd_authenticates_with_workload_identity_federation() -> None:
    auth_steps = [
        step
        for step in steps(deploy_job())
        if step.get("uses", "").startswith("google-github-actions/auth@")
    ]
    assert len(auth_steps) == 1
    auth = auth_steps[0]

    assert set(auth["with"]) == {"workload_identity_provider", "service_account"}
    assert re.fullmatch(
        r"projects/\$\{\{ vars\.GCP_PROJECT_NUMBER \}\}/locations/global"
        r"/workloadIdentityPools/github-pool/providers/github-provider",
        auth["with"]["workload_identity_provider"],
    )
    assert auth["with"]["service_account"] == (
        "quantis-deployer@${{ vars.GCP_PROJECT_ID }}.iam.gserviceaccount.com"
    )


def test_cd_holds_no_static_cloud_credentials() -> None:
    text = workflow_text("cd.yml")

    for marker in STATIC_CREDENTIAL_MARKERS:
        assert marker not in text, f"cd.yml mentions {marker}"
    # FR-003: nothing is read from GitHub Secrets; every credential comes through WIF.
    assert "secrets." not in text


def test_cd_builds_and_pushes_both_images_tagged_with_the_commit() -> None:
    document = workflow("cd.yml")
    lines = job_commands(deploy_job())
    env = document["env"]

    assert env["REGISTRY"] == ("us-central1-docker.pkg.dev/${{ vars.GCP_PROJECT_ID }}/quantis-repo")
    # Spelled out: the `env` context is not available inside a workflow-level `env` map.
    assert env["API_IMAGE"] == env["REGISTRY"] + "/quantis-api:" + DEPLOY_SHA
    assert env["WEB_IMAGE"] == env["REGISTRY"] + "/quantis-web:" + DEPLOY_SHA
    assert any("gcloud auth configure-docker us-central1-docker.pkg.dev" in c for c in lines)

    builds = [command for command in lines if command.startswith("docker build")]
    assert len(builds) == 2
    assert any('"$API_IMAGE"' in c and c.endswith(" backend") for c in builds)
    assert any('"$WEB_IMAGE"' in c and c.endswith(" frontend") for c in builds)
    # Vite inlines the API origin at build time; without it the bundle calls localhost.
    assert any(
        '--build-arg VITE_API_BASE_URL="$API_BASE_URL"' in c and '"$WEB_IMAGE"' in c for c in builds
    )
    assert env["API_BASE_URL"] == "${{ vars.API_BASE_URL }}"
    pushes = [command for command in lines if command.startswith("docker push")]
    assert pushes == ['docker push "$API_IMAGE"', 'docker push "$WEB_IMAGE"']


def test_cd_deploys_both_services_as_untrafficked_tagged_candidates() -> None:
    deploys = [c for c in job_commands(deploy_job()) if c.startswith("gcloud run deploy")]

    assert [command.split()[3] for command in deploys] == ["quantis-api", "quantis-web"]
    for command in deploys:
        flags = command.split()
        assert "--region=us-central1" in flags
        assert "--min-instances=0" in flags
        assert "--max-instances=2" in flags
        assert "--no-traffic" in flags
        assert '--tag="$CANDIDATE_TAG"' in flags
        assert any(flag.startswith("--image=") for flag in flags)
    assert '--image="$API_IMAGE"' in deploys[0]
    assert '--image="$WEB_IMAGE"' in deploys[1]


def test_cd_states_the_limits_that_bound_the_cost_of_both_services() -> None:
    # A flag that is left out keeps whatever the live service has, so a change made by hand would
    # survive every deployment. CPU billed only during requests is the largest of them.
    deploys = [c for c in job_commands(deploy_job()) if c.startswith("gcloud run deploy")]
    api, web = (command.split() for command in deploys)

    for flags in (api, web):
        assert "--cpu-throttling" in flags
        assert "--cpu=1" in flags
    assert "--memory=1Gi" in api
    # nginx only sends small static files.
    assert "--memory=256Mi" in web
    assert "--timeout=15" in web


def test_cd_runs_each_service_as_its_own_service_account() -> None:
    # Left out, the web service would run as the project's default account, which can edit
    # everything in the project; nginx needs no permission at all.
    env = workflow("cd.yml")["env"]
    deploys = [c for c in job_commands(deploy_job()) if c.startswith("gcloud run deploy")]
    api, web = (command.split() for command in deploys)

    domain = "${{ vars.GCP_PROJECT_ID }}.iam.gserviceaccount.com"
    assert env["API_RUNTIME_SERVICE_ACCOUNT"] == f"quantis-api-runner@{domain}"
    assert env["WEB_RUNTIME_SERVICE_ACCOUNT"] == f"quantis-web-runner@{domain}"
    assert '--service-account="$API_RUNTIME_SERVICE_ACCOUNT"' in api
    assert '--service-account="$WEB_RUNTIME_SERVICE_ACCOUNT"' in web


def test_cd_gives_the_api_a_request_timeout_as_long_as_the_cloud_tasks_deadline() -> None:
    # Feature 006: Cloud Tasks waits CLOUD_TASKS_DISPATCH_DEADLINE_SECONDS (600) for a worker
    # request; Cloud Run must not cut it off first (its default is 300 s).
    deploys = [c for c in job_commands(deploy_job()) if c.startswith("gcloud run deploy")]
    api = next(command for command in deploys if command.split()[3] == "quantis-api")

    assert "--timeout=600" in api.split()


def test_cd_candidate_tag_is_derived_from_the_short_commit_sha() -> None:
    lines = job_commands(deploy_job())

    assert any("CANDIDATE_TAG=candidate-${DEPLOY_SHA::7}" in command for command in lines)


def test_cd_migrates_with_a_dedicated_direct_connection_secret() -> None:
    job = deploy_job()
    migrate = steps(job)[step_index(job, "alembic upgrade head")]
    script = migrate["run"]

    # A dedicated Secret Manager secret, not the runtime (possibly pooled) DATABASE_URL.
    assert workflow("cd.yml")["env"]["MIGRATION_DATABASE_URL_SECRET"] == (
        "quantis-migration-database-url"
    )
    assert 'gcloud secrets versions access latest --secret="$MIGRATION_DATABASE_URL_SECRET"' in (
        script
    )
    # The value is masked before anything else can print it, and never leaves the step.
    assert script.index("::add-mask::") < script.index("alembic upgrade head")
    assert "GITHUB_ENV" not in script
    assert "GITHUB_OUTPUT" not in script
    # Neon's pooled endpoint (PgBouncer, transaction mode) is refused for DDL.
    assert "-pooler" in script
    assert script.index("-pooler") < script.index("alembic upgrade head")
    # The migrations that run are the ones inside the image being deployed.
    assert any(
        "docker run" in command and '"$API_IMAGE"' in command and "alembic upgrade head" in command
        for command in commands(script)
    )


def test_cd_smoke_checks_are_strict_and_bounded() -> None:
    curls = [c for c in job_commands(deploy_job()) if re.search(r"(^|[\s(|])curl\s", c)]

    assert len(curls) == 2, "one smoke check per service"
    for command in curls:
        for flag in SMOKE_CURL_FLAGS:
            assert flag in command, f"{flag} is missing from: {command}"
        assert "--max-time" in command
    assert '"$API_CANDIDATE_URL/api/v1/health"' in curls[0]
    assert '.status == "ok"' in curls[0]
    assert '"$WEB_CANDIDATE_URL/"' in curls[1]


def test_cd_steps_run_under_bash_with_pipefail() -> None:
    # `shell: bash` makes Actions run `bash -eo pipefail`, so `curl ... | jq` fails with curl.
    assert workflow("cd.yml")["defaults"]["run"]["shell"] == "bash"


def test_cd_shifts_traffic_only_after_the_smoke_checks() -> None:
    job = deploy_job()
    migrate = step_index(job, "alembic upgrade head")
    first_deploy = step_index(job, "gcloud run deploy")
    last_deploy = step_index(job, "gcloud run deploy", last=True)
    first_smoke = step_index(job, "curl ")
    last_smoke = step_index(job, "curl ", last=True)
    first_shift = step_index(job, "gcloud run services update-traffic")

    assert migrate < first_deploy <= last_deploy < first_smoke <= last_smoke < first_shift

    shifts = [
        command
        for command in job_commands(job)
        if command.startswith("gcloud run services update-traffic") and "--to-latest" in command
    ]
    assert [command.split()[4] for command in shifts] == ["quantis-api", "quantis-web"]
    for command in shifts:
        assert "--region=us-central1" in command.split()


def test_cd_failed_smoke_check_leaves_traffic_on_the_previous_revision() -> None:
    job = deploy_job()
    job_steps = steps(job)
    first_smoke = step_index(job, "curl ")

    # No step from the smoke check onwards may run after a failure, so traffic cannot shift unless
    # every smoke check passed. The tag cleanup is the one exception, and it only removes tags.
    for step in job_steps[first_smoke:]:
        if "if" in step:
            updates = [c for c in step_commands(step) if "gcloud" in c]
            assert updates, f"step {step.get('name')!r} is conditional"
            for command in updates:
                assert "--remove-tags=" in command, f"step {step.get('name')!r} is conditional"
                assert "--to-" not in command, f"step {step.get('name')!r} shifts traffic"
    # And nothing before it sends traffic to the candidate.
    for step in job_steps[:first_smoke]:
        for command in step_commands(step):
            assert "update-traffic" not in command
            assert "--to-latest" not in command
            if command.startswith("gcloud run deploy"):
                assert "--no-traffic" in command.split()


def test_cd_removes_the_candidate_tags_even_when_the_deployment_fails() -> None:
    # A tag left behind keeps its revision public at a URL built from the commit's SHA: a run that
    # failed on 2026-11-16 left old code on the production database reachable for five weeks.
    job = deploy_job()
    cleanup = steps(job)[step_index(job, "--remove-tags=")]

    assert step_index(job, "--remove-tags=") == len(steps(job)) - 1
    # `always()` covers a failure and a cancellation; without a tag name nothing was deployed.
    assert cleanup["if"] == "always() && env.CANDIDATE_TAG != ''"
    # The name is known before the first deploy, so a deploy that fails halfway is cleaned too.
    assert step_index(job, "CANDIDATE_TAG=candidate-") < step_index(job, "gcloud run deploy")
    # Both services are cleaned even if the first command fails, and a failure still fails the run.
    script = cleanup["run"]
    assert "for service in quantis-api quantis-web; do" in script
    assert '--remove-tags="$CANDIDATE_TAG" || failed=1' in script
    assert commands(script)[-1] == 'exit "$failed"'


# --- Polish P3 / P6: dependency updates and the coverage floor ------------------------------

REPO_ROOT = WORKFLOWS_DIR.parents[1]


def test_cd_passes_the_optional_public_site_url_to_the_web_build() -> None:
    document = workflow("cd.yml")
    builds = [c for c in job_commands(deploy_job()) if c.startswith("docker build")]

    # Absolute Open Graph URLs need the site's own address; unset, the tags are left out.
    assert any('--build-arg VITE_SITE_URL="$SITE_URL"' in c and '"$WEB_IMAGE"' in c for c in builds)
    assert document["env"]["SITE_URL"] == "${{ vars.SITE_URL }}"
    assert "SITE_URL is not set" not in workflow_text("cd.yml")


def test_dependabot_updates_every_ecosystem_monthly_in_grouped_pull_requests() -> None:
    config = yaml.safe_load((REPO_ROOT / ".github" / "dependabot.yml").read_text(encoding="utf-8"))

    assert config["version"] == 2
    updates = config["updates"]
    assert {(u["package-ecosystem"], u["directory"]) for u in updates} == {
        ("uv", "/backend"),
        ("npm", "/frontend"),
        ("github-actions", "/"),
        ("docker", "/backend"),
        ("docker", "/frontend"),
    }
    for update in updates:
        name = f"{update['package-ecosystem']} {update['directory']}"
        assert update["schedule"]["interval"] == "monthly", name
        assert update["open-pull-requests-limit"] == 2, name
        groups = update["groups"].values()
        assert any(sorted(g["update-types"]) == ["minor", "patch"] for g in groups), name


def _dependabot_ignores(ecosystem: str, directory: str) -> list[dict[str, Any]]:
    config = yaml.safe_load((REPO_ROOT / ".github" / "dependabot.yml").read_text(encoding="utf-8"))
    (update,) = [
        u
        for u in config["updates"]
        if u["package-ecosystem"] == ecosystem and u["directory"] == directory
    ]
    return list(update.get("ignore", []))


def test_dependabot_keeps_the_stack_versions_the_constitution_names() -> None:
    # The backend runs Python 3.12; Docker tags read 3.12 -> 3.15 as a minor update.
    assert {"dependency-name": "python", "versions": [">=3.13"]} in _dependabot_ignores(
        "docker", "/backend"
    )
    # Node images move to the next LTS by hand (24 -> 25 is not an LTS).
    assert {
        "dependency-name": "node",
        "update-types": ["version-update:semver-major"],
    } in _dependabot_ignores("docker", "/frontend")
    # The frontend stack is TypeScript 5.x.
    assert {
        "dependency-name": "typescript",
        "update-types": ["version-update:semver-major"],
    } in _dependabot_ignores("npm", "/frontend")
    # Node's types follow the Node runtime (22 in CI, 24 in the Docker build), moved by hand with
    # it: newer types would let tsc accept APIs the runtime does not have.
    assert {
        "dependency-name": "@types/node",
        "update-types": ["version-update:semver-major"],
    } in _dependabot_ignores("npm", "/frontend")
    # The backend stack is SQLAlchemy 2.0.
    assert {"dependency-name": "sqlalchemy", "versions": [">=2.1"]} in _dependabot_ignores(
        "uv", "/backend"
    )


def test_openpyxl_stays_on_the_minor_whose_internals_the_workbook_guard_overrides() -> None:
    # `LedgerWorkbook` subclasses openpyxl's private worksheet parser: 3.2 is a reviewed upgrade.
    pyproject = tomllib.loads(
        (REPO_ROOT / "backend" / "pyproject.toml").read_text(encoding="utf-8")
    )
    (requirement,) = [
        dependency
        for dependency in pyproject["project"]["dependencies"]
        if dependency.startswith("openpyxl")
    ]

    assert requirement == "openpyxl>=3.1.5,<3.2"
    assert {"dependency-name": "openpyxl", "versions": [">=3.2"]} in _dependabot_ignores(
        "uv", "/backend"
    )


def test_google_genai_stays_on_the_major_whose_timeouts_the_advisors_retry() -> None:
    # A major may change the SDK's HTTP client, and so the timeouts `_is_transient` has to know, as
    # 3.0 did with httpx2. test_vertex_sdk.py would notice; the upgrade still needs its own change.
    pyproject = tomllib.loads(
        (REPO_ROOT / "backend" / "pyproject.toml").read_text(encoding="utf-8")
    )
    requirements = {
        re.split(r"[\[<>=!~;\s]", dependency, maxsplit=1)[0]: dependency
        for dependency in pyproject["project"]["dependencies"]
    }

    assert requirements["google-genai"] == "google-genai>=3.12,<4"
    assert {"dependency-name": "google-genai", "versions": [">=4"]} in _dependabot_ignores(
        "uv", "/backend"
    )
    # The service imports the SDK's client for its timeouts; only the tests still use httpx.
    assert requirements["httpx2"] == "httpx2>=2.0,<3"
    assert "httpx" not in requirements


def test_dependabot_leaves_planned_frontend_majors_to_a_manual_upgrade() -> None:
    ignores = _dependabot_ignores("npm", "/frontend")
    # react-dom 19 alone cannot install (its types need @types/react 19); jest-dom 8's matcher
    # types break the strict lint. Each is a planned migration, not an automatic bump.
    for name in (
        "react",
        "react-dom",
        "@types/react",
        "@types/react-dom",
        "@testing-library/jest-dom",
    ):
        assert {
            "dependency-name": name,
            "update-types": ["version-update:semver-major"],
        } in ignores, name


def test_the_production_image_carries_no_vertex_ai_platform_sdk() -> None:
    # Both advisors call Vertex AI through google-genai alone. google-cloud-aiplatform only grew
    # the image (and its cold start); agy dropped it on 2026-12-08. The lock is what the Docker
    # build installs, so a transitive comeback fails here too.
    lock = tomllib.loads((REPO_ROOT / "backend" / "uv.lock").read_text(encoding="utf-8"))
    locked = {package["name"] for package in lock["package"]}

    assert "google-genai" in locked
    assert "google-cloud-aiplatform" not in locked


def test_the_backend_does_not_install_pandas() -> None:
    # Nothing imports it: the audit engine reads spreadsheets with openpyxl and csv, and computes
    # with NumPy. agy dropped it from the constitution's stack on 2026-12-23 (v2.0.1).
    lock = tomllib.loads((REPO_ROOT / "backend" / "uv.lock").read_text(encoding="utf-8"))
    locked = {package["name"] for package in lock["package"]}

    assert {"numpy", "openpyxl"} <= locked
    assert not {"pandas", "pandas-stubs"} & locked


def test_pre_commit_ruff_rev_is_the_ruff_pinned_for_ci() -> None:
    # Dependabot bumps the dev dependency; the hook must lint with the same ruff, or a commit
    # that passes the hook fails CI (or the reverse).
    pyproject = tomllib.loads(
        (REPO_ROOT / "backend" / "pyproject.toml").read_text(encoding="utf-8")
    )
    (pin,) = [
        d for d in pyproject["project"]["optional-dependencies"]["dev"] if d.startswith("ruff==")
    ]
    config = yaml.safe_load((REPO_ROOT / ".pre-commit-config.yaml").read_text(encoding="utf-8"))
    (hook,) = [r for r in config["repos"] if r["repo"].endswith("/ruff-pre-commit")]

    assert hook["rev"] == "v" + pin.removeprefix("ruff==")


def test_backend_coverage_has_a_floor_of_93_percent() -> None:
    pyproject = tomllib.loads(
        (REPO_ROOT / "backend" / "pyproject.toml").read_text(encoding="utf-8")
    )

    assert pyproject["tool"]["coverage"]["report"]["fail_under"] == 93


# --- Polish P5: the end-to-end job ----------------------------------------------------------


def test_ci_e2e_job_runs_playwright_against_the_built_web_image() -> None:
    e2e = workflow("ci.yml")["jobs"]["e2e"]
    lines = job_commands(e2e)

    postgres = e2e["services"]["postgres"]
    assert postgres["image"] == "postgres:16-alpine"
    assert postgres["ports"] == ["127.0.0.1:5432:5432"]
    assert e2e["env"]["ENV"] == "local"
    assert "@127.0.0.1:5432/" in e2e["env"]["DATABASE_URL"]
    # Deterministic: the rules engine only, never a live model call.
    assert str(e2e["env"]["VERTEX_AI_ENABLED"]).lower() == "false"
    assert any("JWT_SECRET_KEY=$(openssl rand -hex 32)" in c for c in lines)

    order = [
        position(lines, fragment)
        for fragment in (
            "uv sync --frozen --extra dev",
            "alembic upgrade head",
            "uvicorn app.main:app --host 127.0.0.1 --port 8000",
            "docker build --build-arg VITE_API_BASE_URL=http://127.0.0.1:8000",
            "docker run --detach --publish 5173:8080",
            "http://127.0.0.1:8000/api/v1/health",
            "http://localhost:5173/",
            "npm ci",
            "npx playwright install --with-deps chromium",
            "npm run test:e2e",
        )
    ]
    assert order == sorted(order)
    assert len(set(order)) == len(order)
    waits = [c for c in lines if c.startswith("curl")]
    assert len(waits) == 2
    assert all("--fail" in c and "--retry" in c for c in waits)


# --- The load job (docs/superpowers/specs/2026-12-22-load-and-integration-tests-design.md) ------


def test_ci_load_job_runs_the_load_test_against_the_image_it_builds() -> None:
    load = workflow("ci.yml")["jobs"]["load"]

    assert load["timeout-minutes"] == 15
    assert working_directory(load) == "backend"
    lines = job_commands(load)
    build = position(lines, "docker build --tag quantis-api-load .")
    run = position(lines, "python3 -m scripts.load_test --image quantis-api-load")
    assert build < run
    # Every phase and the production memory: neither may be narrowed here.
    assert lines[run].endswith("--image quantis-api-load")


def test_ci_load_job_skips_only_on_an_explicit_no() -> None:
    load = workflow("ci.yml")["jobs"]["load"]
    checkout, decision, *rest = steps(load)

    # The merge commit and both its parents, which `load_changes` compares.
    assert checkout["with"]["fetch-depth"] == 2
    assert step_commands(decision) == ["python3 -m scripts.load_changes"]
    assert "if" not in decision
    assert "if" not in load
    assert len(rest) == 2
    # An empty output (a step that wrote nothing) must run the test, so the check is for "false".
    assert {step["if"] for step in rest} == {f"steps.{decision['id']}.outputs.run != 'false'"}
    assert not any("continue-on-error" in part for part in (load, *steps(load)))
