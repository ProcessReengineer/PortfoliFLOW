# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (c) 2025-2026 Sönke Pinkernelle

"""The shared database reset (``tests/_db_fixtures.py``).

The reset derives its table list from the catalogue, so a new table needs no
entry anywhere. What has to be named is the opposite: the reference tables a
migration fills and a reset must leave alone (``KEPT_TABLES``). Pinned here:

* the kept tables exist and still hold their rows after a reset;
* no kept table references an emptied one, so ``CASCADE`` cannot reach it;
* every other table is empty after a reset, seeded rows included;
* an unreachable database ends the run, and its message carries the remedy
  and no password.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from tests._db_fixtures import KEPT_TABLES, empty_database, stop_unreachable

_TABLES = text("SELECT tablename FROM pg_tables WHERE schemaname = 'public'")
_REFERENCES = text(
    "SELECT conrelid::regclass::text, confrelid::regclass::text "
    "FROM pg_constraint WHERE contype = 'f' AND connamespace = 'public'::regnamespace"
)


async def _row_counts(engine: AsyncEngine) -> dict[str, int]:
    """Rows per table of the ``public`` schema."""
    async with engine.connect() as conn:
        tables = [row[0] for row in (await conn.execute(_TABLES)).all()]
        return {
            table: (await conn.execute(text(f'SELECT count(*) FROM "{table}"'))).scalar_one()
            for table in tables
        }


async def test_a_reset_leaves_the_reference_tables_filled(superuser_engine: AsyncEngine) -> None:
    counts = await _row_counts(superuser_engine)

    assert counts.keys() >= KEPT_TABLES
    assert [table for table in sorted(KEPT_TABLES) if counts[table] == 0] == []


async def test_no_kept_table_references_an_emptied_one(superuser_engine: AsyncEngine) -> None:
    async with superuser_engine.connect() as conn:
        references = (await conn.execute(_REFERENCES)).all()

    assert [r for r in references if r[0] in KEPT_TABLES and r[1] not in KEPT_TABLES] == []


async def test_a_reset_empties_every_other_table(
    superuser_engine: AsyncEngine, seed_tenant
) -> None:
    await seed_tenant()
    assert (await _row_counts(superuser_engine))["tenants"] == 1

    await empty_database(superuser_engine)

    counts = await _row_counts(superuser_engine)
    assert {t: n for t, n in counts.items() if n and t not in KEPT_TABLES} == {}


def test_an_unreachable_database_ends_the_run() -> None:
    session = SimpleNamespace(shouldfail=False)
    request = SimpleNamespace(session=session)
    url = "postgresql+asyncpg://postgres:a-secret@127.0.0.1:1/absent"

    with pytest.raises(pytest.fail.Exception, match="Cannot reach Postgres"):
        stop_unreachable(request, url, ConnectionRefusedError("refused"))  # type: ignore[arg-type]

    assert "podman compose -f compose.test.yml up -d" in session.shouldfail
    assert "a-secret" not in session.shouldfail
