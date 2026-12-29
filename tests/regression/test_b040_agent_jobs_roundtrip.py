# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (c) 2025-2026 Sönke Pinkernelle

"""Migration round-trip guard for b040 (ADR-0152 §11).

Exercises the b040 migration's reversibility and pins the shape it lands.
From ``head`` it asserts that ``agent_jobs`` and ``agent_job_steps`` exist
in full shape and puts one job with one step into them. It downgrades to
b039 and asserts that both tables are gone and that the package the job
pointed at is still there, upgrades to ``head`` again and asserts the full
shape and two empty tables.

Three absences are pinned, on purpose:

1. **No trigger on either table.** The two tables are the record of a job;
   an audit image would copy the ask, the plan and the notes into
   ``audit_log`` (the b031 / b037 idiom, the owner's ruling of 2026-12-29).
2. **No column for a tool's result.** A step keeps the tools called with
   their arguments and nothing a tool returned (ADR-0152 §11).
3. **No ``updated_at``.** A row says when it was requested, started and
   ended; an ended job's rows are not changed.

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

#: The revision immediately below b040 — i.e. b040's own ``down_revision``.
_BELOW = "b039_hash_session_tokens"

_EXPECTED_COLUMNS: dict[str, frozenset[str]] = {
    "agent_jobs": frozenset(
        {
            "id",
            "tenant_id",
            "case_id",
            "proposal_id",
            "requested_by",
            "ask",
            "state",
            "reason",
            "plan",
            "limits",
            "usage",
            "usage_estimated",
            "requested_at",
            "started_at",
            "ended_at",
            "stopped_by",
            "stopped_at",
            "created_at",
        }
    ),
    "agent_job_steps": frozenset(
        {
            "id",
            "tenant_id",
            "job_id",
            "position",
            "kind",
            "title",
            "instruction",
            "tool_calls",
            "note",
            "model",
            "usage",
            "usage_estimated",
            "started_at",
            "ended_at",
            "outcome",
            "created_at",
        }
    ),
}
_NEW_TABLES: tuple[str, ...] = tuple(_EXPECTED_COLUMNS)

_NULLABLE: dict[str, frozenset[str]] = {
    "agent_jobs": frozenset(
        {"reason", "plan", "started_at", "ended_at", "stopped_by", "stopped_at"}
    ),
    "agent_job_steps": frozenset({"title", "instruction", "note", "model", "ended_at", "outcome"}),
}


async def _table_exists(engine: AsyncEngine, table: str) -> bool:
    async with engine.connect() as conn:
        result = await conn.execute(
            text(
                "SELECT 1 FROM information_schema.tables "
                "WHERE table_schema = 'public' AND table_name = :t"
            ),
            {"t": table},
        )
        return result.scalar_one_or_none() is not None


async def _column_nullability(engine: AsyncEngine, table: str) -> dict[str, str]:
    """Return ``{column_name: is_nullable}`` for ``table``."""
    async with engine.connect() as conn:
        result = await conn.execute(
            text(
                "SELECT column_name, is_nullable FROM information_schema.columns "
                "WHERE table_schema = 'public' AND table_name = :t"
            ),
            {"t": table},
        )
        return {row[0]: row[1] for row in result.fetchall()}


async def _index_defs(engine: AsyncEngine, table: str) -> dict[str, str]:
    """Return ``{indexname: indexdef}`` for ``table``."""
    async with engine.connect() as conn:
        result = await conn.execute(
            text(
                "SELECT indexname, indexdef FROM pg_indexes "
                "WHERE schemaname = 'public' AND tablename = :t"
            ),
            {"t": table},
        )
        return {row[0]: row[1] for row in result.fetchall()}


async def _constraint_names(engine: AsyncEngine, table: str, contype: str) -> set[str]:
    async with engine.connect() as conn:
        result = await conn.execute(
            text(
                """
                SELECT c.conname
                FROM pg_constraint c
                JOIN pg_class t ON c.conrelid = t.oid
                JOIN pg_namespace n ON t.relnamespace = n.oid
                WHERE n.nspname = 'public'
                  AND t.relname = :t
                  AND c.contype::text = :contype
                """
            ),
            {"t": table, "contype": contype},
        )
        return {row[0] for row in result.fetchall()}


async def _rls_enabled_and_forced(engine: AsyncEngine, table: str) -> tuple[bool, bool]:
    async with engine.connect() as conn:
        row = (
            await conn.execute(
                text(
                    "SELECT relrowsecurity, relforcerowsecurity FROM pg_class "
                    "WHERE relname = :t AND relnamespace = 'public'::regnamespace"
                ),
                {"t": table},
            )
        ).first()
    assert row is not None
    return bool(row.relrowsecurity), bool(row.relforcerowsecurity)


async def _has_tenant_isolation_policy(engine: AsyncEngine, table: str) -> bool:
    async with engine.connect() as conn:
        result = await conn.execute(
            text(
                "SELECT 1 FROM pg_policies "
                "WHERE schemaname = 'public' AND tablename = :t "
                "AND policyname = 'tenant_isolation'"
            ),
            {"t": table},
        )
        return result.scalar_one_or_none() is not None


async def _trigger_names(engine: AsyncEngine, table: str) -> set[str]:
    """Return every non-internal trigger of ``table``, whatever function it calls."""
    async with engine.connect() as conn:
        result = await conn.execute(
            text(
                """
                SELECT tg.tgname
                FROM pg_trigger tg
                JOIN pg_class t ON tg.tgrelid = t.oid
                JOIN pg_namespace n ON t.relnamespace = n.oid
                WHERE n.nspname = 'public'
                  AND t.relname = :t
                  AND NOT tg.tgisinternal
                """
            ),
            {"t": table},
        )
        return {row[0] for row in result.fetchall()}


async def _row_count(engine: AsyncEngine, table: str) -> int:
    assert table in (*_NEW_TABLES, "case_proposals")
    async with engine.connect() as conn:
        return int((await conn.execute(text(f"SELECT COUNT(*) FROM {table}"))).scalar_one())


async def _seed_job(engine: AsyncEngine) -> dict[str, str]:
    """Insert a tenant, a user, a case, a package, a job and one step; return their ids."""
    ids = {k: str(uuid4()) for k in ("tenant", "user", "case", "proposal", "job")}
    async with engine.begin() as conn:
        await conn.execute(
            text("INSERT INTO tenants (id, name, subdomain) VALUES (:id, 'b040 RT', :sub)"),
            {"id": ids["tenant"], "sub": f"b040-rt-{ids['tenant'][:12]}"},
        )
        await conn.execute(
            text(
                "INSERT INTO users (id, tenant_id, email, password_hash) "
                "VALUES (:id, :t, :email, :pw)"
            ),
            {
                "id": ids["user"],
                "t": ids["tenant"],
                "email": f"b040-{ids['user'][:8]}@example.com",
                "pw": "x" * 16,
            },
        )
        await conn.execute(
            text(
                "INSERT INTO cases "
                "(id, tenant_id, case_number, title, opened_by, opened_at, owner_user_id) "
                "VALUES (:id, :t, 1, 'b040 case', :u, "
                "TIMESTAMPTZ '2026-12-29 09:00:00+00', :u)"
            ),
            {"id": ids["case"], "t": ids["tenant"], "u": ids["user"]},
        )
        await conn.execute(
            text(
                "INSERT INTO case_proposals "
                "(id, tenant_id, case_id, requested_by, requested_at, request_text) "
                "VALUES (:id, :t, :c, :u, TIMESTAMPTZ '2026-12-29 09:05:00+00', 'b040 ask')"
            ),
            {"id": ids["proposal"], "t": ids["tenant"], "c": ids["case"], "u": ids["user"]},
        )
        await conn.execute(
            text(
                "INSERT INTO agent_jobs "
                "(id, tenant_id, case_id, proposal_id, requested_by, ask, state, limits, "
                "requested_at) "
                "VALUES (:id, :t, :c, :p, :u, 'b040 ask', 'running', "
                "CAST('{}' AS jsonb), TIMESTAMPTZ '2026-12-29 09:05:00+00')"
            ),
            {
                "id": ids["job"],
                "t": ids["tenant"],
                "c": ids["case"],
                "p": ids["proposal"],
                "u": ids["user"],
            },
        )
        await conn.execute(
            text(
                "INSERT INTO agent_job_steps (tenant_id, job_id, position, kind, started_at) "
                "VALUES (:t, :j, 1, 'plan', TIMESTAMPTZ '2026-12-29 09:06:00+00')"
            ),
            {"t": ids["tenant"], "j": ids["job"]},
        )
    return ids


async def _assert_full_shape(engine: AsyncEngine) -> None:
    """Assert both tables carry the ADR-0152 §11 shape."""
    for table, expected in _EXPECTED_COLUMNS.items():
        nullability = await _column_nullability(engine, table)
        columns = set(nullability)
        assert columns == expected, (
            f"{table} column set drifted from ADR-0152 §11: "
            f"missing={sorted(expected - columns)}, extra={sorted(columns - expected)}"
        )
        nullable = {name for name, flag in nullability.items() if flag == "YES"}
        assert nullable == _NULLABLE[table], (
            f"{table} nullable columns drifted: {sorted(nullable ^ _NULLABLE[table])}"
        )
        # Absence 2 and 3: nothing a tool returned, and no working stamp.
        for column in ("result", "tool_results", "updated_at"):
            assert column not in columns, f"{table} must carry no {column!r} column."

        enabled, forced = await _rls_enabled_and_forced(engine, table)
        assert enabled and forced, (
            f"{table} must have RLS enabled AND forced after apply_tenant_rls."
        )
        assert await _has_tenant_isolation_policy(engine, table), (
            f"{table} is missing the standard tenant_isolation policy."
        )
        # Absence 1: the tables are the record; nothing copies them into audit_log.
        triggers = await _trigger_names(engine, table)
        assert triggers == set(), f"{table} must carry no trigger; found {sorted(triggers)}."

    job_indexes = await _index_defs(engine, "agent_jobs")
    assert "ix_agent_jobs_case_id" in job_indexes, "agent_jobs is missing ix_agent_jobs_case_id."
    assert "ix_agent_jobs_tenant_state" in job_indexes, (
        "agent_jobs is missing ix_agent_jobs_tenant_state."
    )
    assert "uq_agent_jobs_proposal_id" in await _constraint_names(engine, "agent_jobs", "u"), (
        "agent_jobs is missing uq_agent_jobs_proposal_id."
    )
    assert "uq_agent_job_steps_job_position" in await _constraint_names(
        engine, "agent_job_steps", "u"
    ), "agent_job_steps is missing uq_agent_job_steps_job_position."


async def test_b040_round_trip(
    scratch_db: ScratchDatabase,
    scratch_superuser_engine: AsyncEngine,
) -> None:
    engine = scratch_superuser_engine

    # Precondition: the fixture built the scratch database at head.
    for table in _NEW_TABLES:
        assert await _table_exists(engine, table), (
            f"{table} missing before round-trip — is the DB at head?"
        )
    await _assert_full_shape(engine)

    await _seed_job(engine)
    assert await _row_count(engine, "agent_jobs") == 1
    assert await _row_count(engine, "agent_job_steps") == 1

    try:
        # 1) downgrade to b039: both tables are gone, the package stays.
        down = scratch_db.alembic("downgrade", _BELOW)
        assert down.returncode == 0, f"downgrade failed:\n{down.stderr}"
        for table in _NEW_TABLES:
            assert not await _table_exists(engine, table), (
                f"{table} still present after downgrade to {_BELOW}"
            )
        assert await _row_count(engine, "case_proposals") == 1, (
            "the downgrade must not touch case_proposals (ADR-0152 §9)."
        )

        # 2) upgrade head: both tables are back, in full shape, and empty.
        up = scratch_db.alembic("upgrade", "head")
        assert up.returncode == 0, f"re-upgrade failed:\n{up.stderr}"
        for table in _NEW_TABLES:
            assert await _table_exists(engine, table), f"{table} missing after re-upgrade to head"
            assert await _row_count(engine, table) == 0
        await _assert_full_shape(engine)
    finally:
        # Always restore head so a mid-test failure does not leave the schema
        # downgraded under the assertions above.
        scratch_db.alembic("upgrade", "head")
