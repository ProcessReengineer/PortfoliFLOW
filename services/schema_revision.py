# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (c) 2025-2026 Sönke Pinkernelle

"""The start-up schema check: the shipped migration head against the database (#099).

Every host that touches tenant data — the ``portfoliflow-web`` lifespan and
the two external tick commands — compares, when it starts, the revision the
database records in ``alembic_version`` with the head of the migration tree
that ships next to the code (``db/migrations/``). The verdict is one of four
states:

- ``ok`` — the database is at the shipped head.
- ``behind`` — the database is at an older revision of the shipped tree, or
  it answers and carries no ``alembic_version`` table or row (never
  migrated). The host refuses to run (D-HS-1-4): :func:`enforce_schema`
  raises :class:`SchemaBehindError`, and the host logs the one ERROR.
- ``ahead`` — the database's revision is not known to the shipped tree: an
  older release on a newer schema. One WARNING; the host serves (D-HS-1-5).
- ``unknown`` — nothing could be compared: the database is unreachable, the
  role cannot read ``alembic_version``, or the migration tree cannot be
  loaded. One WARNING; the host serves (D-HS-1-6, D-HS-1-11, D-HS-1-13).

Migrations are never run from here, and nothing — no process variable, no
setting — skips or softens the check (D-HS-1-12). The module reads
``db/`` by path and imports no ``db`` package; loading the tree never runs
``db/migrations/env.py``.

``cli/status.py`` takes its migration helpers from here
(:func:`alembic_script_directory`, :func:`expected_head_revision`,
:func:`pending_revisions`, :func:`migration_tree_of`), judges "ahead" with
:func:`classify`, and prints :data:`UPGRADE_COMMAND` — so the verdict and
the command an operator is told to run are each spelled once.
"""

from __future__ import annotations

import functools
import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Final, Literal

from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from core.exceptions import ConfigurationError

_LOG = logging.getLogger("portfoliflow.schema")

#: ``db/alembic.ini`` of this installation — ``services/`` sits one level
#: below the repository root, exactly as ``cli/`` does. Tests patch it.
_ALEMBIC_INI: Path = Path(__file__).resolve().parents[1] / "db" / "alembic.ini"

#: The one command an operator runs to bring the schema to the shipped head
#: (``db/README.md``). Every message that names it is built from this.
UPGRADE_COMMAND: Final[str] = "cd db && alembic upgrade head"

SchemaState = Literal["ok", "behind", "ahead", "unknown"]
RevisionKind = Literal["read", "never_migrated", "unreachable", "unreadable"]

_NEVER_MIGRATED_TEXT: Final[str] = "no revision (never migrated)"
_UNNAMED_HEAD_TEXT: Final[str] = "a head it cannot name (migration tree not loadable)"


class SchemaBehindError(ConfigurationError):
    """The database schema is behind the head this release ships (D-HS-1-4)."""


@dataclass(frozen=True, slots=True)
class MigrationTree:
    """The migration tree that ships with this release.

    Attributes:
        head: The tree's head revision id.
        revisions: Every revision id of the tree, the head included.
    """

    head: str
    revisions: frozenset[str]


@dataclass(frozen=True, slots=True)
class DatabaseRevision:
    """What one read of ``alembic_version`` found.

    Attributes:
        kind: ``read`` (a revision was found), ``never_migrated`` (no table
            or no row), ``unreachable`` (the connection or the lookup
            failed) or ``unreadable`` (the table exists but the role cannot
            read it).
        revision: The recorded revision id; set only for ``read``.
        detail: What went wrong; set for ``unreachable`` and ``unreadable``.
    """

    kind: RevisionKind
    revision: str | None = None
    detail: str | None = None


@dataclass(frozen=True, slots=True)
class SchemaCheck:
    """The verdict of one schema check.

    Attributes:
        state: ``ok``, ``behind``, ``ahead`` or ``unknown``.
        revision: What the database records, or ``None``.
        head: What this release ships; ``None`` when the tree is not loadable.
        reading: The database read behind the verdict; ``None`` when no read
            was attempted (no database is configured).
    """

    state: SchemaState
    revision: str | None
    head: str | None
    reading: DatabaseRevision | None


# ---------------------------------------------------------------------------
# The migration tree (sync — Alembic's API is synchronous)
# ---------------------------------------------------------------------------


def alembic_script_directory() -> ScriptDirectory:
    """Return the Alembic :class:`ScriptDirectory` for this repo."""
    cfg = Config(str(_ALEMBIC_INI))
    cfg.set_main_option("script_location", str(_ALEMBIC_INI.parent / "migrations"))
    return ScriptDirectory.from_config(cfg)


def expected_head_revision(script: ScriptDirectory) -> str | None:
    """Return the latest revision in the migration tree, or ``None`` if empty."""
    heads = script.get_heads()
    return heads[0] if heads else None


def pending_revisions(script: ScriptDirectory, current: str | None) -> list[str]:
    """Return revisions present in the tree but not yet applied to the DB.

    Walks from the migration tree's head down to ``current``. If
    ``current`` is ``None`` (DB has no ``alembic_version`` row), every
    revision in the tree is pending.

    Args:
        script: Alembic's :class:`ScriptDirectory` for this repo.
        current: The revision currently recorded in
            ``alembic_version``, or ``None`` if the row is absent.

    Returns:
        Revision identifiers in head-first order. Empty when up to date.
    """
    head = expected_head_revision(script)
    if head is None:
        return []
    if current == head:
        return []
    pending: list[str] = []
    for revision in script.walk_revisions(base="base", head=head):
        if revision.revision == current:
            break
        pending.append(revision.revision)
    return pending


def migration_tree_of(script: ScriptDirectory) -> MigrationTree | None:
    """The head and the revision ids of a loaded script directory; None when it holds no head."""
    head = expected_head_revision(script)
    if head is None:
        return None
    revisions = frozenset(rev.revision for rev in script.walk_revisions())
    return MigrationTree(head=head, revisions=revisions | {head})


@functools.lru_cache(maxsize=1)
def load_migration_tree() -> MigrationTree | None:
    """Load the shipped migration tree once per process.

    Cached because a process may run many checks (the test suite runs
    several hundred lifespans) and loading the tree imports every migration
    module. Never runs ``db/migrations/env.py``.

    Returns:
        The tree's head and its revision ids, or ``None`` when the directory
        cannot be loaded or holds no head. Never raises.
    """
    try:
        return migration_tree_of(alembic_script_directory())
    except Exception:  # noqa: BLE001 - an unloadable tree is the "unknown" verdict
        return None


# ---------------------------------------------------------------------------
# The database's revision
# ---------------------------------------------------------------------------


async def read_database_revision(engine: AsyncEngine) -> DatabaseRevision:
    """Read the revision ``alembic_version`` records, on one connection.

    ``to_regclass`` answers whether the table exists without needing a
    privilege on it, so a role that cannot read the table is told apart from
    a database that never had one (D-HS-1-11).

    Args:
        engine: The engine to read through. Its role decides whether the
            table is readable.

    Returns:
        ``read`` with the revision; ``never_migrated`` when the table or its
        row is absent; ``unreadable`` with the exception's type name when
        the table exists but the read fails; ``unreachable`` with the
        exception's text when anything else fails. Never raises.
    """
    try:
        async with engine.connect() as conn:
            exists = await conn.execute(text("SELECT to_regclass('alembic_version') IS NOT NULL"))
            if not exists.scalar_one():
                return DatabaseRevision(kind="never_migrated")
            try:
                result = await conn.execute(text("SELECT version_num FROM alembic_version LIMIT 1"))
                row = result.first()
            except Exception as exc:  # noqa: BLE001 - D-HS-1-11: unreadable, never behind
                return DatabaseRevision(kind="unreadable", detail=type(exc).__name__)
            if row is None:
                return DatabaseRevision(kind="never_migrated")
            return DatabaseRevision(kind="read", revision=str(row[0]))
    except Exception as exc:  # noqa: BLE001 - D-HS-1-6: unreachable is degraded, not fatal
        return DatabaseRevision(kind="unreachable", detail=str(exc))


# ---------------------------------------------------------------------------
# The verdict
# ---------------------------------------------------------------------------


def classify(reading: DatabaseRevision, tree: MigrationTree | None) -> SchemaState:
    """Classify a database reading against the shipped tree. Pure.

    A never-migrated database is ``behind`` even when the tree cannot be
    loaded: that verdict does not need the head.

    Args:
        reading: What :func:`read_database_revision` found.
        tree: What :func:`load_migration_tree` found, or ``None``.

    Returns:
        The schema state; the first matching rule wins.
    """
    if reading.kind in ("unreachable", "unreadable"):
        return "unknown"
    if reading.kind == "never_migrated":
        return "behind"
    if tree is None:
        return "unknown"
    if reading.revision == tree.head:
        return "ok"
    if reading.revision in tree.revisions:
        return "behind"
    return "ahead"


def unchecked() -> SchemaCheck:
    """Return the verdict for a host with no database configured.

    Returns:
        ``unknown`` with no reading; ``head`` is the shipped head when the
        tree loads.
    """
    tree = load_migration_tree()
    return SchemaCheck(
        state="unknown",
        revision=None,
        head=tree.head if tree is not None else None,
        reading=None,
    )


async def check_schema(engine: AsyncEngine) -> SchemaCheck:
    """Read the database's revision and classify it against the shipped tree.

    Args:
        engine: The engine to read through.

    Returns:
        The verdict. Never raises and never logs; :func:`enforce_schema`
        decides what the verdict means for the host.
    """
    reading = await read_database_revision(engine)
    tree = load_migration_tree()
    return SchemaCheck(
        state=classify(reading, tree),
        revision=reading.revision,
        head=tree.head if tree is not None else None,
        reading=reading,
    )


def enforce_schema(check: SchemaCheck, *, component: str) -> None:
    """Act on a verdict: refuse on ``behind``, warn on the doubtful states.

    ``behind`` raises and logs nothing here — each host logs the one ERROR
    itself, so a refusal carries exactly one line of ours.

    Args:
        check: The verdict of :func:`check_schema` or :func:`unchecked`.
        component: The host's name as an operator knows it
            (``portfoliflow-web``, ``irene-tick``, ``market-data-tick``).

    Raises:
        SchemaBehindError: The schema is behind the shipped head.
    """
    db = check.revision if check.revision is not None else _NEVER_MIGRATED_TEXT
    head = check.head if check.head is not None else _UNNAMED_HEAD_TEXT
    if check.state == "ok":
        return
    if check.state == "behind":
        raise SchemaBehindError(
            f"Database schema is behind this release: the database is at {db}, "
            f"this release ships {head}. Stop the service, run `{UPGRADE_COMMAND}` "
            f"from the installation directory, then start it again. {component} "
            "does not run on a schema that is behind."
        )
    if check.state == "ahead":
        _LOG.warning(
            "Database schema is ahead of this release: the database is at %s, which the "
            "migration tree of this release (head %s) does not know. %s continues; an "
            "older release on a newer schema may fail on changed tables. Deploy the "
            "release that matches the database.",
            db,
            head,
            component,
        )
        return
    reading = check.reading
    if reading is None:
        return
    if reading.kind == "unreachable":
        _LOG.warning("schema-revision lookup failed: %s", reading.detail)
    elif reading.kind == "unreadable":
        _LOG.warning(
            "Schema check skipped: alembic_version exists but could not be read (%s). "
            "%s continues unchecked; the database role needs SELECT on alembic_version.",
            reading.detail,
            component,
        )
    elif reading.kind == "read" and check.head is None:
        _LOG.warning(
            "Schema check skipped: the migration tree (db/alembic.ini, db/migrations) could "
            "not be loaded, so this release cannot name its schema head. %s continues "
            "unchecked; the database is at %s.",
            component,
            db,
        )


async def require_schema(engine: AsyncEngine, *, component: str) -> SchemaCheck:
    """Check the schema and enforce the verdict — the hosts' one call.

    Args:
        engine: The engine to read through.
        component: The host's name, for the messages.

    Returns:
        The verdict, when it lets the host run.

    Raises:
        SchemaBehindError: The schema is behind the shipped head.
    """
    check = await check_schema(engine)
    enforce_schema(check, component=component)
    return check
