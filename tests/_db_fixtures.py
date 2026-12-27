# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (c) 2025-2026 Sönke Pinkernelle

"""The suite's one set of database fixtures.

``tests/conftest.py`` loads this module as a plugin (``pytest_plugins``), so
every test can name these fixtures and no package or module re-exports or
re-defines them. None is autouse. A test that names none of them opens no
connection and pays for no truncation; a test that reaches one of the three
engines or ``seed_tenant``, directly or through another fixture, starts on an
empty database and leaves an empty one behind:

* ``superuser_engine`` — bound to ``postgres``: seeds tenants, reads across
  them, bypasses RLS.
* ``app_engine`` — bound to ``portfoliflow_app``: RLS evaluates exactly as in
  production.
* ``platform_engine`` — bound to ``portfoliflow_platform`` (ADR-0143:
  ``BYPASSRLS``, member of the application role, nothing else), the role the
  web process builds its privileged engine from. Skips when no platform URL is
  configured (:func:`tests._test_database.platform_test_database_url`); a URL
  that does not connect **fails** the test, because the test container was
  then started before ``db/init`` created the role.
* ``seed_tenant`` — a superuser helper that creates a tenant row; the app role
  cannot do that (see the ``tenant_self_visibility`` policy).
* ``reset_schema`` — what the four above depend on: it empties the database
  before and after the test. Name it only where a test must start empty and
  uses none of them.
* ``bare_superuser_engine`` — the superuser engine without the emptying, for
  tests that only read the schema.

**What is emptied** comes from the catalogue: every table of the ``public``
schema except :data:`KEPT_TABLES`. A new table is covered from the migration
that creates it; a table a migration fills with reference data has to be added
to that set. ``tests/repositories/test_database_reset.py`` pins both.

**An unreachable database stops the run** (:func:`stop_unreachable`). With no
database configured at all, the tests that need one skip
(:func:`require_database`).

Every engine is function-scoped with ``NullPool``. ``pytest-asyncio`` creates
a fresh event loop per test; an engine that outlived one would stay bound to a
closed loop and raise "another operation is in progress" in the next test.
"""

from __future__ import annotations

import os
from collections.abc import AsyncGenerator
from pathlib import Path
from typing import NoReturn
from uuid import UUID, uuid4

import pytest
import pytest_asyncio
from dotenv import load_dotenv
from sqlalchemy import NullPool, text
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from tests._run_lock import RunLockRefused, redacted_url
from tests._test_database import TestDatabaseError, platform_test_database_url

_REPO_ROOT = Path(__file__).resolve().parents[1]

# Load .env from the repo root before any os.getenv() call.
load_dotenv(_REPO_ROOT / ".env")

DATABASE_URL = os.getenv("DATABASE_URL")
DATABASE_URL_SUPERUSER = os.getenv("DATABASE_URL_SUPERUSER")

#: The tables a reset leaves alone: Alembic's marker and the two global
#: reference tables that migrations b007 and b010 fill. They have no
#: ``tenant_id``, and no test writes them.
KEPT_TABLES = frozenset({"alembic_version", "anlv_categories", "countries"})

_TABLES_SQL = text(
    "SELECT c.relname, quote_ident(c.relname) "
    "FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace "
    "WHERE n.nspname = 'public' AND c.relkind IN ('r', 'p') AND NOT c.relispartition "
    "ORDER BY c.relname"
)

#: The reset statement, built once per run: the run migrates the test database
#: before its first statement, and no test changes the schema of that database.
_reset_statement: str | None = None


def require_database() -> None:
    """Skip the calling test or fixture when no database is configured."""
    if not DATABASE_URL or not DATABASE_URL_SUPERUSER:
        pytest.skip(
            "DATABASE_URL and DATABASE_URL_SUPERUSER are not set; "
            "this test needs a database (docs/testing.md, 'The database')."
        )


def stop_unreachable(request: pytest.FixtureRequest, url: str, exc: Exception) -> NoReturn:
    """Fail the current test and end the run: the configured database is not there.

    Every later database-bound test would fail for the same reason, so the
    run ends here with the remedy as its last line, the way the run lock ends
    it (``tests/conftest.py``).
    """
    message = (
        f"Cannot reach Postgres at {redacted_url(url)!r} ({type(exc).__name__}: {exc}). "
        "Start the test container: podman compose -f compose.test.yml up -d"
    )
    request.session.shouldfail = message
    pytest.fail(message, pytrace=False)


async def empty_database(engine: AsyncEngine) -> None:
    """Truncate every table except :data:`KEPT_TABLES`, on a superuser engine.

    Runs as superuser because ``TRUNCATE`` needs the table's owner or a
    superuser. ``CASCADE`` spares the foreign-key order; it reaches no kept
    table, which ``tests/repositories/test_database_reset.py`` checks.
    """
    global _reset_statement
    async with engine.begin() as conn:
        if _reset_statement is None:
            rows = (await conn.execute(_TABLES_SQL)).all()
            tables = ", ".join(quoted for name, quoted in rows if name not in KEPT_TABLES)
            _reset_statement = f"TRUNCATE TABLE {tables} RESTART IDENTITY CASCADE"
        await conn.execute(text(_reset_statement))


@pytest_asyncio.fixture
async def bare_superuser_engine(
    request: pytest.FixtureRequest,
) -> AsyncGenerator[AsyncEngine, None]:
    """Engine bound to the Postgres superuser; the database is left as it is."""
    require_database()
    engine = create_async_engine(DATABASE_URL_SUPERUSER, future=True, poolclass=NullPool)
    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
    except (RunLockRefused, TestDatabaseError):
        # Another run holds the test database, or it could not be migrated:
        # an error, never a skip (tests/conftest.py then stops the run).
        await engine.dispose()
        raise
    except Exception as exc:  # noqa: BLE001 - intentional, ends the run
        await engine.dispose()
        stop_unreachable(request, DATABASE_URL_SUPERUSER, exc)
    try:
        yield engine
    finally:
        await engine.dispose()


@pytest_asyncio.fixture
async def reset_schema(bare_superuser_engine: AsyncEngine) -> AsyncGenerator[None, None]:
    """Empty the database before and after the test (:func:`empty_database`)."""
    await empty_database(bare_superuser_engine)
    try:
        yield
    finally:
        await empty_database(bare_superuser_engine)


@pytest.fixture
def superuser_engine(bare_superuser_engine: AsyncEngine, reset_schema: None) -> AsyncEngine:
    """Engine bound to the Postgres superuser, on an emptied database."""
    return bare_superuser_engine


_PLATFORM_ROLE_MISSING = (
    "portfoliflow_platform cannot connect to the test database. Re-create the test "
    "container so db/init creates the role: podman compose -f compose.test.yml down "
    "&& podman compose -f compose.test.yml up -d"
)


@pytest_asyncio.fixture
async def platform_engine(
    superuser_engine: AsyncEngine,
) -> AsyncGenerator[AsyncEngine, None]:
    """Engine bound to the platform role ``portfoliflow_platform`` (ADR-0143).

    Depends on ``superuser_engine`` so the database is reachable and the run
    lock held before it connects. It does not stop the run on a connection
    failure: the database is up, so a refused login means the container
    predates the role, and the test fails with the remedy.
    """
    url = platform_test_database_url(_REPO_ROOT)
    if not url:
        pytest.skip("No platform-role URL is configured (TEST_DATABASE_URL_PLATFORM).")
    engine = create_async_engine(url, future=True, poolclass=NullPool)
    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
    except RunLockRefused:
        await engine.dispose()
        raise
    except Exception as exc:  # noqa: BLE001 - intentional, turned into a failure
        await engine.dispose()
        pytest.fail(f"{_PLATFORM_ROLE_MISSING} ({type(exc).__name__})")
    try:
        yield engine
    finally:
        await engine.dispose()


@pytest_asyncio.fixture
async def app_engine(reset_schema: None) -> AsyncGenerator[AsyncEngine, None]:
    """Engine bound to the unprivileged ``portfoliflow_app`` role."""
    engine = create_async_engine(DATABASE_URL, future=True, poolclass=NullPool)
    try:
        yield engine
    finally:
        await engine.dispose()


@pytest_asyncio.fixture
async def seed_tenant(superuser_engine: AsyncEngine):
    """Insert a tenant row and return its id.

    Tenant creation is a superuser path: the
    ``tenant_self_visibility`` policy and the structural constraint
    (Phase 5 owns the workflow) mean the app role cannot insert
    tenants. Tests that need one ask the fixture to mint it.

    Per ADR-0063 §1 ``tenants.subdomain`` is NOT NULL UNIQUE. The
    fixture generates a unique subdomain per call from the tenant
    id so concurrent tests cannot collide on the partial unique
    index.
    """

    async def _seed(
        name: str = "Test Tenant",
        subdomain: str | None = None,
        is_active: bool = True,
    ) -> UUID:
        new_id = uuid4()
        # The default per-call subdomain is derived from the new UUID
        # so back-to-back fixture calls in the same test cannot
        # collide on the unique index.
        resolved_subdomain = subdomain or f"t-{new_id.hex[:12]}"
        async with superuser_engine.begin() as conn:
            await conn.execute(
                text(
                    "INSERT INTO tenants (id, name, subdomain, is_active) "
                    "VALUES (:id, :name, :subdomain, :is_active)"
                ),
                {
                    "id": str(new_id),
                    "name": name,
                    "subdomain": resolved_subdomain,
                    "is_active": is_active,
                },
            )
        return new_id

    return _seed
