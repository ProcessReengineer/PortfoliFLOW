# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (c) 2025-2026 Sönke Pinkernelle

"""Migration round-trip guard for b039 (ADR-0150).

Exercises the b039 migration's reversibility. From ``head`` it asserts that
``sessions`` carries ``session_token_hash`` and
``uq_sessions_session_token_hash`` and neither predecessor, and puts one
session into the table. It downgrades to b038 and asserts that the old
names are back and the session is gone, puts one session in under the old
name, upgrades to ``head`` again and asserts the new names and an empty
table. Both directions end every session (ADR-0150 §3): a row that survived
would carry a token where a hash is expected, or the reverse.

The downgrade names its **target revision** rather than using
``downgrade -1``, so the guard stays honest for every future head. Runs
against a **per-test scratch database** (``tests/regression/conftest.py``);
if the server is unreachable the test skips.
"""

from __future__ import annotations

from uuid import uuid4

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from tests.regression.conftest import ScratchDatabase

#: The revision immediately below b039 — i.e. b039's own ``down_revision``.
_BELOW = "b038_add_document_readings"

_NEW_COLUMN, _OLD_COLUMN = "session_token_hash", "session_token"
_NEW_CONSTRAINT = "uq_sessions_session_token_hash"
_OLD_CONSTRAINT = "uq_sessions_session_token"


async def _column_names(engine: AsyncEngine) -> set[str]:
    async with engine.connect() as conn:
        rows = await conn.execute(
            text(
                "SELECT column_name FROM information_schema.columns "
                "WHERE table_schema = current_schema() AND table_name = 'sessions'"
            )
        )
        return {str(row[0]) for row in rows}


async def _constraint_names(engine: AsyncEngine) -> set[str]:
    async with engine.connect() as conn:
        rows = await conn.execute(
            text("SELECT conname FROM pg_constraint WHERE conrelid = 'sessions'::regclass")
        )
        return {str(row[0]) for row in rows}


async def _session_count(engine: AsyncEngine) -> int:
    async with engine.connect() as conn:
        return int((await conn.execute(text("SELECT COUNT(*) FROM sessions"))).scalar_one())


async def _seed_user(engine: AsyncEngine) -> dict[str, str]:
    """Insert a tenant and a user; return their ids."""
    ids = {k: str(uuid4()) for k in ("tenant", "user")}
    async with engine.begin() as conn:
        await conn.execute(
            text("INSERT INTO tenants (id, name, subdomain) VALUES (:id, 'b039 RT', :sub)"),
            {"id": ids["tenant"], "sub": f"b039-rt-{ids['tenant'][:12]}"},
        )
        await conn.execute(
            text(
                "INSERT INTO users (id, tenant_id, email, password_hash) "
                "VALUES (:id, :t, :email, :pw)"
            ),
            {
                "id": ids["user"],
                "t": ids["tenant"],
                "email": f"b039-{ids['user'][:8]}@example.com",
                "pw": "x" * 16,
            },
        )
    return ids


async def _insert_session(engine: AsyncEngine, ids: dict[str, str], column: str) -> None:
    """Insert one live session, naming the token column as the revision has it."""
    assert column in (_NEW_COLUMN, _OLD_COLUMN)
    async with engine.begin() as conn:
        await conn.execute(
            text(
                f"INSERT INTO sessions (tenant_id, user_id, {column}, csrf_token, expires_at) "
                "VALUES (:t, :u, :value, :csrf, NOW() + INTERVAL '8 hours')"
            ),
            {
                "t": ids["tenant"],
                "u": ids["user"],
                "value": f"b039-{uuid4().hex}",
                "csrf": f"csrf-{uuid4().hex}",
            },
        )


async def test_b039_round_trip(
    scratch_db: ScratchDatabase,
    scratch_superuser_engine: AsyncEngine,
) -> None:
    engine = scratch_superuser_engine

    # Precondition: the scratch database is at head.
    columns, constraints = await _column_names(engine), await _constraint_names(engine)
    assert _NEW_COLUMN in columns and _OLD_COLUMN not in columns, (
        f"sessions columns at head: {sorted(columns)} — is the DB at head?"
    )
    assert _NEW_CONSTRAINT in constraints and _OLD_CONSTRAINT not in constraints, sorted(
        constraints
    )

    ids = await _seed_user(engine)
    await _insert_session(engine, ids, _NEW_COLUMN)
    assert await _session_count(engine) == 1

    try:
        # 1) downgrade to b038: the old names are back and the session is gone.
        down = scratch_db.alembic("downgrade", _BELOW)
        assert down.returncode == 0, f"downgrade failed:\n{down.stderr}"
        columns, constraints = await _column_names(engine), await _constraint_names(engine)
        assert _OLD_COLUMN in columns and _NEW_COLUMN not in columns, sorted(columns)
        assert _OLD_CONSTRAINT in constraints and _NEW_CONSTRAINT not in constraints, sorted(
            constraints
        )
        assert await _session_count(engine) == 0, "a session survived the downgrade"

        await _insert_session(engine, ids, _OLD_COLUMN)
        assert await _session_count(engine) == 1

        # 2) upgrade head: the new names, and again no session.
        up = scratch_db.alembic("upgrade", "head")
        assert up.returncode == 0, f"re-upgrade failed:\n{up.stderr}"
        columns, constraints = await _column_names(engine), await _constraint_names(engine)
        assert _NEW_COLUMN in columns and _OLD_COLUMN not in columns, sorted(columns)
        assert _NEW_CONSTRAINT in constraints and _OLD_CONSTRAINT not in constraints, sorted(
            constraints
        )
        assert await _session_count(engine) == 0, "a session survived the upgrade"
    finally:
        # Always restore head so a mid-test failure does not leave the schema
        # downgraded under the assertions above.
        scratch_db.alembic("upgrade", "head")
