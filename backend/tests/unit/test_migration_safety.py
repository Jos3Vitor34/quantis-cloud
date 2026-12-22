"""T018: the Expand-and-Contract gate for Alembic migrations (Feature 005, Constitution v1.1.0).

`cd.yml` runs `alembic upgrade head` while the previous Cloud Run revision still serves all
traffic, and nothing downgrades the database if the candidate's smoke check fails. So every
migration after `0004_tx_batch_evaluations` must be expand-only: no DDL that breaks the old
revision's reads or writes. A deliberate contract step (phase 2, once no live revision needs
the old shape) opts out by holding the line `# migration-safety: allow-contract`.

The SQL is Alembic's offline output (`alembic upgrade <down>:<rev> --sql`), generated one
revision at a time so a file's annotation covers only its own statements. No database is used.
"""

import io
import re
from dataclasses import dataclass
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from alembic.script import Script, ScriptDirectory

BACKEND_DIR = Path(__file__).resolve().parents[2]
GATE_BASE_REVISION = "0004_tx_batch_evaluations"
ALLOW_CONTRACT_ANNOTATION = "# migration-safety: allow-contract"
_ANNOTATION_LINE = re.compile(r"(?m)^\s*# migration-safety: allow-contract\s*$")

# --- The detector --------------------------------------------------------------------------------

_IDENTIFIER = r'(?:"[^"]+"|[\w$]+)'
_QUALIFIED = rf"{_IDENTIFIER}(?:\.{_IDENTIFIER})?"
_ALTER_TABLE = re.compile(
    rf"^ALTER\s+TABLE\s+(?:IF\s+EXISTS\s+)?(?:ONLY\s+)?(?P<table>{_QUALIFIED})\s+(?P<actions>.*)$",
    re.IGNORECASE | re.DOTALL,
)
# Destructive whatever the statement.
_STATEMENT_RULES: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("DROP TABLE", re.compile(r"^DROP\s+TABLE\b", re.IGNORECASE)),
    # Tables, indexes, sequences, views and types: any `ALTER <object> ... RENAME TO`.
    ("RENAME TO", re.compile(r"^ALTER\b.*\bRENAME\s+TO\b", re.IGNORECASE)),
)
# Destructive as an action of `ALTER TABLE`. `DROP CONSTRAINT`, `ALTER COLUMN ... DROP DEFAULT`
# and `DROP NOT NULL` only relax the schema, so they are not column drops.
_ACTION_RULES: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "DROP COLUMN",
        re.compile(
            r"(?:^|,)\s*DROP\s+(?:COLUMN\s+)?(?:IF\s+EXISTS\s+)?"
            r"(?!(?:CONSTRAINT|DEFAULT|NOT|IDENTITY|EXPRESSION)\b)",
            re.IGNORECASE,
        ),
    ),
    (
        "RENAME COLUMN",
        re.compile(
            rf"\bRENAME\s+(?:COLUMN\s+)?(?!(?:TO|CONSTRAINT)\b){_IDENTIFIER}\s+TO\b",
            re.IGNORECASE,
        ),
    ),
    (
        "ALTER COLUMN ... TYPE",
        re.compile(
            rf"\bALTER\s+(?:COLUMN\s+)?{_IDENTIFIER}\s+(?:SET\s+DATA\s+)?TYPE\b",
            re.IGNORECASE,
        ),
    ),
)
_SET_NOT_NULL = re.compile(
    rf"\bALTER\s+(?:COLUMN\s+)?(?P<column>{_IDENTIFIER})\s+SET\s+NOT\s+NULL\b", re.IGNORECASE
)
_SET_DEFAULT = re.compile(
    rf"\bALTER\s+(?:COLUMN\s+)?(?P<column>{_IDENTIFIER})\s+SET\s+DEFAULT\b", re.IGNORECASE
)
_ADD_COLUMN_WITH_DEFAULT = re.compile(
    rf"\bADD\s+(?:COLUMN\s+)?(?:IF\s+NOT\s+EXISTS\s+)?(?P<column>{_IDENTIFIER})\s"
    r"[^,]*?\bDEFAULT\b",
    re.IGNORECASE,
)


@dataclass(frozen=True, slots=True)
class Violation:
    rule: str
    statement: str


def _unquote(identifier: str) -> str:
    return identifier.strip('"').lower()


def _table_name(qualified: str) -> str:
    """The table without its schema, so `public.users` and `users` are one table."""
    return _unquote(re.split(rf"\.(?={_IDENTIFIER}$)", qualified)[-1])


def sql_statements(sql: str) -> list[str]:
    """Statements of Alembic offline SQL, comments dropped and whitespace collapsed.

    Alembic ends every statement with `;` at the end of a line, so a `;` inside a string
    literal on the same line does not split it.
    """
    without_comments = re.sub(r"(?m)--.*$", "", sql)
    chunks = re.split(r";[ \t]*(?:\r?\n|$)", without_comments)
    return [" ".join(chunk.split()) for chunk in chunks if chunk.strip()]


def find_destructive_ddl(sql: str) -> list[Violation]:
    """Every statement that would break the previous application revision.

    `DROP TABLE`, `DROP COLUMN`, `RENAME COLUMN`, `RENAME TO`, `ALTER COLUMN ... TYPE`, and
    `ALTER COLUMN ... SET NOT NULL` on a column the same SQL gives no default (`SET DEFAULT`,
    or `ADD COLUMN ... DEFAULT`): the old revision's inserts omit a column it does not know.
    """
    statements = sql_statements(sql)
    defaulted: set[tuple[str, str]] = set()
    for statement in statements:
        if match := _ALTER_TABLE.match(statement):
            table = _table_name(match["table"])
            for pattern in (_SET_DEFAULT, _ADD_COLUMN_WITH_DEFAULT):
                defaulted.update(
                    (table, _unquote(found["column"]))
                    for found in pattern.finditer(match["actions"])
                )
    violations: list[Violation] = []
    for statement in statements:
        violations.extend(
            Violation(rule, statement)
            for rule, pattern in _STATEMENT_RULES
            if pattern.search(statement)
        )
        if match := _ALTER_TABLE.match(statement):
            table = _table_name(match["table"])
            violations.extend(
                Violation(rule, statement)
                for rule, pattern in _ACTION_RULES
                if pattern.search(match["actions"])
            )
            violations.extend(
                Violation("ALTER COLUMN ... SET NOT NULL without a default", statement)
                for found in _SET_NOT_NULL.finditer(match["actions"])
                if (table, _unquote(found["column"])) not in defaulted
            )
    return violations


def allows_contract(migration_source: str) -> bool:
    """Whether a migration file opts out with its own `# migration-safety: allow-contract` line."""
    return _ANNOTATION_LINE.search(migration_source) is not None


def unsafe_statements(sql: str, migration_source: str) -> list[Violation]:
    """The gate for one migration: its destructive DDL, unless the file is annotated."""
    return [] if allows_contract(migration_source) else find_destructive_ddl(sql)


# --- Offline SQL from the real migrations --------------------------------------------------------


ALEMBIC_DIR = BACKEND_DIR / "alembic"


def alembic_config(buffer: io.StringIO, script_location: Path = ALEMBIC_DIR) -> Config:
    # No ini file, so env.py does not reconfigure logging; it reads the URL from Settings.
    config = Config(output_buffer=buffer)
    config.set_main_option("script_location", str(script_location))
    return config


def offline_upgrade_sql(revision_range: str, script_location: Path = ALEMBIC_DIR) -> str:
    buffer = io.StringIO()
    command.upgrade(alembic_config(buffer, script_location), revision_range, sql=True)
    return buffer.getvalue()


def revisions_after_gate_base(script_location: Path = ALEMBIC_DIR) -> list[Script]:
    scripts = ScriptDirectory.from_config(alembic_config(io.StringIO(), script_location))
    revisions = [
        script
        for script in scripts.walk_revisions(base=GATE_BASE_REVISION, head="heads")
        if script.revision != GATE_BASE_REVISION
    ]
    return list(reversed(revisions))  # oldest first


def gate_violations(script_location: Path = ALEMBIC_DIR) -> dict[str, list[Violation]]:
    """Unsafe statements of every migration after the gate base, by revision (oldest first)."""
    found: dict[str, list[Violation]] = {}
    for script in revisions_after_gate_base(script_location):
        down = script.down_revision
        if not isinstance(down, str):
            raise AssertionError(
                f"{script.revision} merges {down}: extend the migration-safety gate for merges"
            )
        sql = offline_upgrade_sql(f"{down}:{script.revision}", script_location)
        source = Path(script.path).read_text(encoding="utf-8")
        if violations := unsafe_statements(sql, source):
            found[script.revision] = violations
    return found


def test_the_gate_base_is_an_ancestor_of_every_head() -> None:
    scripts = ScriptDirectory.from_config(alembic_config(io.StringIO()))

    for head in scripts.get_heads():
        ancestors = {script.revision for script in scripts.walk_revisions(base="base", head=head)}
        assert GATE_BASE_REVISION in ancestors, head


def test_every_migration_after_0004_is_expand_only_or_annotated() -> None:
    violations = gate_violations()

    assert violations == {}, (
        "These migrations emit destructive DDL that breaks the live previous revision "
        "(Expand-and-Contract). Split each into an expand migration now and a contract "
        "migration later, or mark a deliberate contract step with "
        f"'{ALLOW_CONTRACT_ANNOTATION}':\n"
        + "\n".join(
            f"  {revision} [{v.rule}] {v.statement}"
            for revision, found in violations.items()
            for v in found
        )
    )


def test_the_whole_gated_range_generates_offline_sql() -> None:
    # The range the spec names must render offline, inside the transaction Alembic wraps it in.
    statements = sql_statements(offline_upgrade_sql(f"{GATE_BASE_REVISION}:head"))

    assert statements[0] == "BEGIN"
    assert statements[-1] == "COMMIT"


# A synthetic 0005 next to copies of the real 0001 to 0004 proves the gate end to end.
SYNTHETIC_MIGRATION = """\
\"\"\"Synthetic migration for the safety gate tests.\"\"\"

import sqlalchemy as sa
from alembic import op

{annotation}
revision = "0005_synthetic"
down_revision = "0004_tx_batch_evaluations"
branch_labels = None
depends_on = None


def upgrade() -> None:
{body}


def downgrade() -> None:
    pass
"""


def scripts_with_synthetic_migration(tmp_path: Path, body: str, annotation: str = "") -> Path:
    location = tmp_path / "alembic"
    (location / "versions").mkdir(parents=True)
    for name in ("env.py", "script.py.mako"):
        (location / name).write_bytes((ALEMBIC_DIR / name).read_bytes())
    # Only up to the gate base, so the synthetic migration stays the one head.
    for migration in (ALEMBIC_DIR / "versions").glob("000[1-4]_*.py"):
        (location / "versions" / migration.name).write_bytes(migration.read_bytes())
    (location / "versions" / "0005_synthetic.py").write_text(
        SYNTHETIC_MIGRATION.format(annotation=annotation, body=body), encoding="utf-8"
    )
    return location


@pytest.mark.parametrize(
    ("body", "rule"),
    [
        ('    op.drop_column("users", "is_demo")', "DROP COLUMN"),
        ('    op.drop_table("refresh_tokens")', "DROP TABLE"),
        (
            '    op.alter_column("users", "email", new_column_name="email_address")',
            "RENAME COLUMN",
        ),
        ('    op.rename_table("users", "accounts")', "RENAME TO"),
        (
            '    op.alter_column("audit_jobs", "row_count", type_=sa.BigInteger())',
            "ALTER COLUMN ... TYPE",
        ),
        (
            '    op.alter_column("audit_jobs", "error_message", nullable=False)',
            "ALTER COLUMN ... SET NOT NULL without a default",
        ),
    ],
)
def test_the_gate_fails_a_destructive_migration(tmp_path: Path, body: str, rule: str) -> None:
    location = scripts_with_synthetic_migration(tmp_path, body)

    violations = gate_violations(location)

    assert list(violations) == ["0005_synthetic"]
    assert rule in {violation.rule for violation in violations["0005_synthetic"]}


def test_the_gate_passes_an_annotated_contract_migration(tmp_path: Path) -> None:
    location = scripts_with_synthetic_migration(
        tmp_path, '    op.drop_column("users", "is_demo")', annotation=ALLOW_CONTRACT_ANNOTATION
    )

    assert gate_violations(location) == {}


@pytest.mark.parametrize(
    "body",
    [
        '    op.add_column("users", sa.Column("nickname", sa.String(64), nullable=True))',
        '    op.create_index("ix_audit_jobs_created_at", "audit_jobs", ["created_at"])',
        "    op.alter_column(\n"
        '        "audit_jobs", "error_message", nullable=False, server_default=sa.text("\'\'")\n'
        "    )",
    ],
)
def test_the_gate_passes_an_expand_only_migration(tmp_path: Path, body: str) -> None:
    location = scripts_with_synthetic_migration(tmp_path, body)

    assert [script.revision for script in revisions_after_gate_base(location)] == ["0005_synthetic"]
    assert gate_violations(location) == {}


def test_offline_sql_of_a_real_migration_is_read_by_the_detector() -> None:
    # 0004 only creates tables and indexes: the pipeline sees its statements and passes them.
    sql = offline_upgrade_sql(f"0003_exec_report_export:{GATE_BASE_REVISION}")
    statements = sql_statements(sql)

    assert any(s.startswith("CREATE TABLE transaction_batch_evaluations") for s in statements)
    assert any(s.startswith("CREATE TABLE flagged_transaction_anomalies") for s in statements)
    assert find_destructive_ddl(sql) == []


def test_the_downgrade_of_a_real_migration_is_destructive() -> None:
    # Proves the detector against Alembic's own rendering: 0004's downgrade drops its tables.
    buffer = io.StringIO()
    command.downgrade(
        alembic_config(buffer), f"{GATE_BASE_REVISION}:0003_exec_report_export", sql=True
    )

    rules = {violation.rule for violation in find_destructive_ddl(buffer.getvalue())}

    assert "DROP TABLE" in rules


# --- The detector on synthetic SQL ---------------------------------------------------------------


@pytest.mark.parametrize(
    "sql",
    [
        "CREATE TABLE ledgers (id UUID NOT NULL, PRIMARY KEY (id));",
        "ALTER TABLE users ADD COLUMN nickname VARCHAR(64);",
        "ALTER TABLE users ADD COLUMN tier VARCHAR(16) DEFAULT 'free' NOT NULL;",
        "CREATE INDEX ix_users_nickname ON users (nickname);",
        "ALTER TABLE audit_jobs ADD CONSTRAINT ck_x CHECK (row_count >= 0);",
        "ALTER TABLE audit_jobs ALTER COLUMN error_message DROP NOT NULL;",
        "ALTER TABLE audit_jobs ALTER COLUMN status DROP DEFAULT;",
        "ALTER TABLE audit_jobs DROP CONSTRAINT ck_old;",
        "DROP INDEX ix_users_old;",
        "UPDATE alembic_version SET version_num='0005_x' WHERE alembic_version.version_num = "
        "'0004_tx_batch_evaluations';",
        "INSERT INTO notes (body) VALUES ('drop table; rename to');",
        # A default first (separate statements, as Alembic renders them), then NOT NULL.
        "ALTER TABLE users ALTER COLUMN tier SET DEFAULT 'free';\n"
        "UPDATE users SET tier = 'free' WHERE tier IS NULL;\n"
        "ALTER TABLE users ALTER COLUMN tier SET NOT NULL;",
        "ALTER TABLE users ADD COLUMN region TEXT DEFAULT 'us';\n"
        "ALTER TABLE public.users ALTER COLUMN region SET NOT NULL;",
        "-- DROP TABLE users;\nCREATE TABLE ledgers (id UUID);",
    ],
)
def test_expand_only_sql_passes(sql: str) -> None:
    assert find_destructive_ddl(sql) == []


@pytest.mark.parametrize(
    ("sql", "rule"),
    [
        ("DROP TABLE webhook_logs;", "DROP TABLE"),
        ("DROP TABLE IF EXISTS webhook_logs CASCADE;", "DROP TABLE"),
        ("ALTER TABLE users DROP COLUMN legacy_flag;", "DROP COLUMN"),
        ("ALTER TABLE users DROP COLUMN IF EXISTS legacy_flag;", "DROP COLUMN"),
        ("ALTER TABLE users DROP legacy_flag;", "DROP COLUMN"),
        ("ALTER TABLE users RENAME COLUMN email TO email_address;", "RENAME COLUMN"),
        ("ALTER TABLE users RENAME email TO email_address;", "RENAME COLUMN"),
        ("ALTER TABLE users RENAME TO accounts;", "RENAME TO"),
        ("ALTER INDEX ix_users_email RENAME TO ix_accounts_email;", "RENAME TO"),
        ("ALTER TABLE audit_jobs ALTER COLUMN row_count TYPE BIGINT;", "ALTER COLUMN ... TYPE"),
        (
            "ALTER TABLE audit_jobs ALTER COLUMN filename SET DATA TYPE TEXT;",
            "ALTER COLUMN ... TYPE",
        ),
        (
            "ALTER TABLE audit_jobs ALTER COLUMN filename TYPE VARCHAR(128) "
            "USING filename::VARCHAR(128);",
            "ALTER COLUMN ... TYPE",
        ),
        (
            "ALTER TABLE users ALTER COLUMN nickname SET NOT NULL;",
            "ALTER COLUMN ... SET NOT NULL without a default",
        ),
        (
            # A default on another column, or on the same column of another table, is no help.
            "ALTER TABLE users ALTER COLUMN tier SET DEFAULT 'free';\n"
            "ALTER TABLE users ALTER COLUMN nickname SET NOT NULL;",
            "ALTER COLUMN ... SET NOT NULL without a default",
        ),
        (
            "ALTER TABLE audit_jobs ALTER COLUMN nickname SET DEFAULT 'x';\n"
            "ALTER TABLE users ALTER COLUMN nickname SET NOT NULL;",
            "ALTER COLUMN ... SET NOT NULL without a default",
        ),
        (
            'alter table "users" alter column "nickname" set not null;',
            "ALTER COLUMN ... SET NOT NULL without a default",
        ),
        (
            "ALTER TABLE users ADD COLUMN x INT, ALTER COLUMN nickname SET NOT NULL;",
            "ALTER COLUMN ... SET NOT NULL without a default",
        ),
    ],
)
def test_destructive_sql_is_reported(sql: str, rule: str) -> None:
    violations = find_destructive_ddl(sql)

    assert rule in {violation.rule for violation in violations}


def test_each_violation_names_its_statement() -> None:
    sql = (
        "CREATE TABLE ledgers (id UUID);\n"
        "ALTER TABLE users DROP COLUMN legacy_flag;\n"
        "DROP TABLE webhook_logs;\n"
    )

    assert find_destructive_ddl(sql) == [
        Violation("DROP COLUMN", "ALTER TABLE users DROP COLUMN legacy_flag"),
        Violation("DROP TABLE", "DROP TABLE webhook_logs"),
    ]


DESTRUCTIVE_SQL = "ALTER TABLE users DROP COLUMN legacy_flag;"
EXPAND_SQL = "ALTER TABLE users ADD COLUMN nickname VARCHAR(64);"


def migration_source(*extra_lines: str) -> str:
    return "\n".join(
        [
            '"""Drop the legacy flag (contract step of 0005)."""',
            "",
            "from alembic import op",
            "",
            *extra_lines,
            'revision = "0006_drop_legacy_flag"',
            'down_revision = "0005_add_nickname"',
            "",
            "",
            "def upgrade() -> None:",
            '    op.drop_column("users", "legacy_flag")',
        ]
    )


def test_an_annotated_contract_migration_passes_the_gate() -> None:
    source = migration_source(ALLOW_CONTRACT_ANNOTATION)

    assert unsafe_statements(DESTRUCTIVE_SQL, source) == []


def test_an_unannotated_destructive_migration_fails_the_gate() -> None:
    assert unsafe_statements(DESTRUCTIVE_SQL, migration_source()) == [
        Violation("DROP COLUMN", "ALTER TABLE users DROP COLUMN legacy_flag")
    ]


def test_an_expand_only_migration_passes_without_an_annotation() -> None:
    assert unsafe_statements(EXPAND_SQL, migration_source()) == []


@pytest.mark.parametrize(
    "line",
    [
        "# migration-safety: allow-contract-later",  # another word
        "# migration-safety allow-contract",  # missing colon
        'NOTE = "# migration-safety: allow-contract"',  # not a comment line
        "#migration-safety: allow-contract",  # not the documented spelling
    ],
)
def test_only_the_exact_annotation_line_opts_out(line: str) -> None:
    assert allows_contract(migration_source(line)) is False
    assert unsafe_statements(DESTRUCTIVE_SQL, migration_source(line)) != []


def test_the_annotation_may_be_indented() -> None:
    assert allows_contract(migration_source("    " + ALLOW_CONTRACT_ANNOTATION)) is True
