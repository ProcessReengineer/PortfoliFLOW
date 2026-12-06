# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (c) 2025-2026 Sönke Pinkernelle

"""The start-up schema check's helper (#099, ``services/schema_revision.py``).

Database-free tests pin the verdict table of :func:`classify`, the shipped
tree, the never-raising reader and the log contract of
:func:`enforce_schema` (behind raises and logs nothing — each host logs the
one ERROR itself; every doubtful state logs exactly one WARNING).

One database-bound test walks one scratch database through every reading
the helper distinguishes: at head (through both roles), behind, ahead,
not readable by the app role, no row, no table. One scratch database,
because each costs a full ``alembic upgrade head``; the walk needs only
``UPDATE``s.

Every revision comes from the tree; fake ones are plainly fake.
"""

from __future__ import annotations

import logging
from collections.abc import Iterator
from pathlib import Path

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from core.exceptions import ConfigurationError
from services import schema_revision
from services.schema_revision import (
    UPGRADE_COMMAND,
    DatabaseRevision,
    MigrationTree,
    SchemaBehindError,
    SchemaCheck,
    check_schema,
    classify,
    enforce_schema,
    load_migration_tree,
    migration_tree_of,
    read_database_revision,
    unchecked,
)

_FAKE = "zz_not_in_this_tree"
_SCHEMA_LOGGER = "portfoliflow.schema"
_FAKE_TREE = MigrationTree(
    head="zz_fake_head", revisions=frozenset({"zz_fake_old", "zz_fake_head"})
)


@pytest.fixture(autouse=True)
def _fresh_tree_cache() -> Iterator[None]:
    """Every test sees a freshly loaded tree, and leaves none behind."""
    load_migration_tree.cache_clear()
    yield
    load_migration_tree.cache_clear()


def _real_tree() -> MigrationTree:
    tree = load_migration_tree()
    assert tree is not None
    return tree


def _warnings(caplog: pytest.LogCaptureFixture) -> list[logging.LogRecord]:
    return [r for r in caplog.records if r.levelno == logging.WARNING]


# ---------------------------------------------------------------------------
# classify — one test per row of the verdict table
# ---------------------------------------------------------------------------


def test_classify_row1_unreachable_is_unknown() -> None:
    assert classify(DatabaseRevision(kind="unreachable", detail="x"), _FAKE_TREE) == "unknown"


def test_classify_row1_unreadable_is_unknown() -> None:
    assert classify(DatabaseRevision(kind="unreadable", detail="x"), _FAKE_TREE) == "unknown"


def test_classify_row2_never_migrated_is_behind() -> None:
    assert classify(DatabaseRevision(kind="never_migrated"), _FAKE_TREE) == "behind"


def test_classify_n1_never_migrated_is_behind_without_a_tree() -> None:
    """N1: the verdict does not need the head."""
    assert classify(DatabaseRevision(kind="never_migrated"), None) == "behind"


def test_classify_row3_a_read_without_a_tree_is_unknown() -> None:
    assert classify(DatabaseRevision(kind="read", revision="zz_fake_head"), None) == "unknown"


def test_classify_row4_the_head_is_ok() -> None:
    assert classify(DatabaseRevision(kind="read", revision="zz_fake_head"), _FAKE_TREE) == "ok"


def test_classify_row5_a_known_older_revision_is_behind() -> None:
    assert classify(DatabaseRevision(kind="read", revision="zz_fake_old"), _FAKE_TREE) == "behind"


def test_classify_row6_an_unknown_revision_is_ahead() -> None:
    assert classify(DatabaseRevision(kind="read", revision=_FAKE), _FAKE_TREE) == "ahead"


# ---------------------------------------------------------------------------
# The shipped tree
# ---------------------------------------------------------------------------


def test_the_shipped_tree_loads_with_one_head_that_it_contains() -> None:
    tree = _real_tree()
    heads = schema_revision.alembic_script_directory().get_heads()
    assert len(heads) == 1
    assert tree.head == heads[0]
    assert tree.head in tree.revisions


def test_migration_tree_of_the_shipped_directory_is_the_loaded_tree() -> None:
    assert migration_tree_of(schema_revision.alembic_script_directory()) == load_migration_tree()


def test_an_unloadable_tree_is_none_and_does_not_raise(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(schema_revision, "_ALEMBIC_INI", tmp_path / "absent" / "alembic.ini")
    assert load_migration_tree() is None


async def test_reading_through_something_that_is_no_engine_is_unreachable() -> None:
    reading = await read_database_revision(object())  # type: ignore[arg-type]
    assert reading.kind == "unreachable"
    assert reading.revision is None
    assert reading.detail


# ---------------------------------------------------------------------------
# enforce_schema — the log contract
# ---------------------------------------------------------------------------


def test_behind_raises_a_configuration_error_naming_everything_and_logs_nothing(
    caplog: pytest.LogCaptureFixture,
) -> None:
    tree = _real_tree()
    older = next(iter(tree.revisions - {tree.head}))
    check = SchemaCheck(
        state="behind",
        revision=older,
        head=tree.head,
        reading=DatabaseRevision(kind="read", revision=older),
    )
    caplog.set_level(logging.DEBUG)
    caplog.clear()
    with pytest.raises(SchemaBehindError) as info:
        enforce_schema(check, component="zz-component")

    assert isinstance(info.value, ConfigurationError)
    message = info.value.message
    assert UPGRADE_COMMAND in message
    assert older in message
    assert tree.head in message
    assert "zz-component" in message
    assert caplog.records == []


def test_behind_on_a_never_migrated_database_says_so(caplog: pytest.LogCaptureFixture) -> None:
    check = SchemaCheck(
        state="behind", revision=None, head=None, reading=DatabaseRevision(kind="never_migrated")
    )
    caplog.set_level(logging.DEBUG)
    with pytest.raises(SchemaBehindError) as info:
        enforce_schema(check, component="zz-component")
    assert "no revision (never migrated)" in info.value.message
    assert "a head it cannot name (migration tree not loadable)" in info.value.message
    assert caplog.records == []


def test_ok_logs_nothing(caplog: pytest.LogCaptureFixture) -> None:
    tree = _real_tree()
    caplog.set_level(logging.DEBUG)
    caplog.clear()
    enforce_schema(
        SchemaCheck(
            state="ok",
            revision=tree.head,
            head=tree.head,
            reading=DatabaseRevision(kind="read", revision=tree.head),
        ),
        component="zz-component",
    )
    assert caplog.records == []


def test_unchecked_logs_nothing(caplog: pytest.LogCaptureFixture) -> None:
    check = unchecked()
    caplog.set_level(logging.DEBUG)
    caplog.clear()
    enforce_schema(check, component="zz-component")
    assert check.state == "unknown"
    assert check.reading is None
    assert check.head == _real_tree().head
    assert caplog.records == []


@pytest.mark.parametrize(
    ("check", "fragment"),
    [
        pytest.param(
            SchemaCheck(
                state="ahead",
                revision=_FAKE,
                head="zz_fake_head",
                reading=DatabaseRevision(kind="read", revision=_FAKE),
            ),
            "Database schema is ahead of this release",
            id="ahead",
        ),
        pytest.param(
            SchemaCheck(
                state="unknown",
                revision=None,
                head="zz_fake_head",
                reading=DatabaseRevision(kind="unreachable", detail="zz refused"),
            ),
            "schema-revision lookup failed: zz refused",
            id="unreachable",
        ),
        pytest.param(
            SchemaCheck(
                state="unknown",
                revision=None,
                head="zz_fake_head",
                reading=DatabaseRevision(kind="unreadable", detail="ProgrammingError"),
            ),
            "alembic_version exists but could not be read (ProgrammingError)",
            id="unreadable",
        ),
        pytest.param(
            SchemaCheck(
                state="unknown",
                revision=_FAKE,
                head=None,
                reading=DatabaseRevision(kind="read", revision=_FAKE),
            ),
            "the migration tree (db/alembic.ini, db/migrations) could not be loaded",
            id="tree-not-loadable",
        ),
    ],
)
def test_each_doubtful_state_logs_exactly_one_warning_and_returns(
    caplog: pytest.LogCaptureFixture, check: SchemaCheck, fragment: str
) -> None:
    caplog.set_level(logging.DEBUG)
    enforce_schema(check, component="zz-component")

    assert len(caplog.records) == 1
    (record,) = _warnings(caplog)
    assert record.name == _SCHEMA_LOGGER
    assert fragment in record.getMessage()


# ---------------------------------------------------------------------------
# check_schema goes through the module's globals
# ---------------------------------------------------------------------------


async def test_check_schema_uses_the_module_globals(monkeypatch: pytest.MonkeyPatch) -> None:
    async def _reader(engine: object) -> DatabaseRevision:
        return DatabaseRevision(kind="read", revision="zz_fake_old")

    monkeypatch.setattr(schema_revision, "read_database_revision", _reader)
    monkeypatch.setattr(schema_revision, "load_migration_tree", lambda: _FAKE_TREE)

    check = await check_schema(object())  # type: ignore[arg-type]

    assert check == SchemaCheck(
        state="behind",
        revision="zz_fake_old",
        head="zz_fake_head",
        reading=DatabaseRevision(kind="read", revision="zz_fake_old"),
    )


# ---------------------------------------------------------------------------
# Database-bound: one walk on one scratch database
# ---------------------------------------------------------------------------


async def _exec(engine: AsyncEngine, statement: str, **params: str) -> None:
    async with engine.begin() as conn:
        await conn.execute(text(statement), params)


async def test_the_walk_through_every_reading_on_one_scratch_database(
    scratch_superuser_engine: AsyncEngine,
    scratch_app_engine: AsyncEngine,
) -> None:
    su, app = scratch_superuser_engine, scratch_app_engine
    tree = _real_tree()
    down = schema_revision.alembic_script_directory().get_revision(tree.head).down_revision
    previous = down[0] if isinstance(down, tuple) else down
    assert isinstance(previous, str)

    # 1. At head — through both roles; the app role is the web process's grant path.
    assert await read_database_revision(su) == DatabaseRevision(kind="read", revision=tree.head)
    assert await read_database_revision(app) == DatabaseRevision(kind="read", revision=tree.head)
    assert (await check_schema(app)).state == "ok"

    # 2. A known older revision.
    await _exec(su, "UPDATE alembic_version SET version_num = :v", v=previous)
    assert (await check_schema(su)).state == "behind"

    # 3. A revision the tree does not know.
    await _exec(su, "UPDATE alembic_version SET version_num = :v", v=_FAKE)
    ahead = await check_schema(su)
    assert ahead.state == "ahead"
    assert ahead.revision == _FAKE

    # 4. The app role loses SELECT: unreadable, unknown — never behind.
    await _exec(su, "REVOKE SELECT ON alembic_version FROM portfoliflow_app")
    unreadable = await read_database_revision(app)
    assert unreadable.kind == "unreadable"
    assert unreadable.detail
    assert (await check_schema(app)).state == "unknown"
    assert (await read_database_revision(su)).kind == "read"

    # 5. No row.
    await _exec(su, "DELETE FROM alembic_version")
    assert await read_database_revision(su) == DatabaseRevision(kind="never_migrated")
    assert (await check_schema(su)).state == "behind"

    # 6. No table.
    await _exec(su, "DROP TABLE alembic_version")
    assert await read_database_revision(su) == DatabaseRevision(kind="never_migrated")
    assert (await check_schema(su)).state == "behind"
    assert await read_database_revision(app) == DatabaseRevision(kind="never_migrated")
