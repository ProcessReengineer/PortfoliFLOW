# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (c) 2025-2026 Sönke Pinkernelle

"""The platform database role against a live database (ADR-0143 clauses 1 and 7).

``portfoliflow_platform`` is what the web process builds its privileged
engine from. These tests connect as that role — the ``platform_engine``
fixture — and prove what ADR-0143 claims of it:

* R-1 — its attributes and its membership in the application role are
  those of clause 1, and it owns no relation.
* R-2 — on a plain connection it reads across tenants (``BYPASSRLS``),
  which the application role cannot.
* R-3 — the three ADR-0078 scenarios of
  ``test_tenant_context_rls_enforcement.py`` hold with the platform engine
  in place of the superuser engine (that module itself stays unchanged).
* R-4 — inside ``tenant_context`` the session runs as the application
  role, so RLS binds again: another tenant's row cannot be written.
* R-5 — it cannot do what only a superuser or an owner can: change the
  schema, drop a policy, create or alter a role, become the superuser,
  write a server file or truncate.
* R-6 — the start-up schema check reads ``alembic_version`` through it.

Fixtures come from ``tests/_db_fixtures`` via the repositories conftest;
``seed_tenant`` creates tenants on the superuser engine, as everywhere.
"""

from __future__ import annotations

from uuid import UUID, uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncEngine

from core.config import get_config
from core.repositories import AssetClassRepository, UserRepository, tenant_context
from core.tenant_constants import SYSTEM_TENANT_ID
from services import schema_revision
from services.super_admin import create_super_admin_idempotent, seed_tenant_defaults

PLATFORM_ROLE = "portfoliflow_platform"
INSUFFICIENT_PRIVILEGE = "42501"


def _sqlstate(exc: DBAPIError) -> str | None:
    """The SQLSTATE of a driver error, wherever the adapter keeps it."""
    orig = exc.orig
    return getattr(orig, "sqlstate", None) or getattr(
        getattr(orig, "__cause__", None), "sqlstate", None
    )


async def _tenant_with_actor(
    engine: AsyncEngine, seed_tenant, *, name: str, subdomain: str
) -> tuple[UUID, UUID]:
    """A tenant and one user in it, the user created in the tenant's context."""
    tenant_id = await seed_tenant(name=name, subdomain=subdomain)
    async with tenant_context(engine, tenant_id) as session:
        actor = await UserRepository(session).create(
            email=f"actor@{subdomain}.example", password_hash="x" * 8
        )
    return tenant_id, actor.id


# ---------------------------------------------------------------------------
# R-1 — the catalog
# ---------------------------------------------------------------------------


async def test_r1_role_attributes_and_membership_match_clause_1(
    superuser_engine: AsyncEngine, platform_engine: AsyncEngine
) -> None:
    """Six attributes, one membership with inherit and set but no admin, no relation owned."""
    app_role = get_config().APP_DB_ROLE
    async with superuser_engine.connect() as conn:
        attributes = (
            await conn.execute(
                text(
                    "SELECT rolcanlogin, rolbypassrls, rolsuper, rolcreatedb, "
                    "rolcreaterole, rolreplication FROM pg_roles WHERE rolname = :r"
                ),
                {"r": PLATFORM_ROLE},
            )
        ).one()
        membership = (
            await conn.execute(
                text(
                    "SELECT m.inherit_option, m.set_option, m.admin_option "
                    "FROM pg_auth_members m "
                    "WHERE m.roleid = (SELECT oid FROM pg_roles WHERE rolname = :app) "
                    "AND m.member = (SELECT oid FROM pg_roles WHERE rolname = :r)"
                ),
                {"app": app_role, "r": PLATFORM_ROLE},
            )
        ).all()
        owned = (
            await conn.execute(
                text(
                    "SELECT count(*) FROM pg_class "
                    "WHERE relowner = (SELECT oid FROM pg_roles WHERE rolname = :r)"
                ),
                {"r": PLATFORM_ROLE},
            )
        ).scalar_one()

    assert tuple(attributes) == (True, True, False, False, False, False)
    assert [tuple(row) for row in membership] == [(True, True, False)]
    assert owned == 0


# ---------------------------------------------------------------------------
# R-2 — a plain connection reads across tenants
# ---------------------------------------------------------------------------


async def test_r2_plain_platform_connection_sees_every_tenant(
    superuser_engine: AsyncEngine,
    platform_engine: AsyncEngine,
    app_engine: AsyncEngine,
    seed_tenant,
) -> None:
    """``BYPASSRLS``: both tenants' rows are visible without any context.

    The application role cannot read the table at all without a context:
    every tenant policy reads ``current_setting('app.tenant_id')`` without
    ``missing_ok``, so the statement is refused rather than answered with
    zero rows. Under an unrelated tenant's context it counts zero.
    """
    tenants: list[UUID] = []
    for label in ("r2-a", "r2-b"):
        tenant_id, actor = await _tenant_with_actor(
            superuser_engine, seed_tenant, name=label, subdomain=label
        )
        async with tenant_context(superuser_engine, tenant_id, user_id=actor) as session:
            await AssetClassRepository(session).create(code="equities", display_name="Equities")
        tenants.append(tenant_id)

    async with platform_engine.connect() as conn:
        user = (await conn.execute(text("SELECT current_user"))).scalar_one()
        visible = {
            UUID(str(row.tenant_id))
            for row in await conn.execute(text("SELECT tenant_id FROM asset_classes"))
        }
        platform_count = (
            await conn.execute(text("SELECT count(*) FROM asset_classes"))
        ).scalar_one()

    assert user == PLATFORM_ROLE
    assert visible == set(tenants)
    assert platform_count == 2

    with pytest.raises(DBAPIError, match="app.tenant_id"):
        async with app_engine.connect() as conn:
            await conn.execute(text("SELECT count(*) FROM asset_classes"))

    async with app_engine.begin() as conn:
        await conn.execute(
            text("SELECT set_config('app.tenant_id', :t, true)"), {"t": str(uuid4())}
        )
        app_count = (await conn.execute(text("SELECT count(*) FROM asset_classes"))).scalar_one()
    assert app_count == 0


# ---------------------------------------------------------------------------
# R-3 — the ADR-0078 scenarios on the platform engine
# ---------------------------------------------------------------------------


async def test_r3_get_by_code_hides_other_tenant_under_platform_engine(
    platform_engine: AsyncEngine, seed_tenant
) -> None:
    """``get_by_code`` in tenant B's context does not see tenant A's row."""
    tenant_a = await seed_tenant(name="Tenant A", subdomain="adr0143-a")
    tenant_b = await seed_tenant(name="Tenant B", subdomain="adr0143-b")

    async with tenant_context(platform_engine, tenant_a) as session:
        actor_a = await UserRepository(session).create(
            email="a@adr0143.example", password_hash="x" * 8
        )
    async with tenant_context(platform_engine, tenant_a, user_id=actor_a.id) as session:
        await AssetClassRepository(session).create(code="unclassified", display_name="Unclassified")

    async with tenant_context(platform_engine, tenant_b) as session:
        found = await AssetClassRepository(session).get_by_code("unclassified")

    assert found is None


async def test_r3_seed_tenant_defaults_installs_own_catalogue_per_tenant(
    platform_engine: AsyncEngine, seed_tenant
) -> None:
    """Two tenants seeded on the platform engine each get their own catalogue."""
    tenant_a = await seed_tenant(name="Tenant A", subdomain="adr0143-seed-a")
    tenant_b = await seed_tenant(name="Tenant B", subdomain="adr0143-seed-b")

    async with tenant_context(platform_engine, tenant_a) as session:
        owner_a = await UserRepository(session).create(
            email="owner-a@adr0143.example", password_hash="x" * 8
        )
    async with tenant_context(platform_engine, tenant_b) as session:
        owner_b = await UserRepository(session).create(
            email="owner-b@adr0143.example", password_hash="x" * 8
        )

    await seed_tenant_defaults(platform_engine, tenant_id=tenant_a, actor_user_id=owner_a.id)
    await seed_tenant_defaults(platform_engine, tenant_id=tenant_b, actor_user_id=owner_b.id)

    async with tenant_context(platform_engine, tenant_a) as session:
        a_unclassified = await AssetClassRepository(session).get_by_code("unclassified")
        a_all = await AssetClassRepository(session).list_all()
    async with tenant_context(platform_engine, tenant_b) as session:
        b_unclassified = await AssetClassRepository(session).get_by_code("unclassified")
        b_all = await AssetClassRepository(session).list_all()

    assert a_unclassified is not None
    assert b_unclassified is not None
    assert a_unclassified.id != b_unclassified.id
    assert a_unclassified.tenant_id == tenant_a
    assert b_unclassified.tenant_id == tenant_b
    assert len(b_all) > 0
    assert {ac.tenant_id for ac in a_all} == {tenant_a}
    assert {ac.tenant_id for ac in b_all} == {tenant_b}
    assert len(a_all) == len(b_all)


async def test_r3_super_admin_audit_reads_survive_role_switch(
    platform_engine: AsyncEngine, seed_tenant
) -> None:
    """The GUC-based ``super_admin_audit`` policy admits rows after the switch."""
    async with platform_engine.begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO tenants (id, name, subdomain) VALUES (:id, 'System', 'adr0143-admin')"
            ),
            {"id": str(SYSTEM_TENANT_ID)},
        )

    async with platform_engine.begin() as conn:
        await create_super_admin_idempotent(
            conn,
            email="sa@adr0143.example",
            password="pw-not-logged",
            actor_super_admin_id=None,
        )

    some_tenant = await seed_tenant(name="T", subdomain="adr0143-sa")

    async with tenant_context(platform_engine, some_tenant) as session:
        hidden = await session.execute(text("SELECT COUNT(*) FROM super_admin_audit"))
        assert int(hidden.scalar_one()) == 0

    async with tenant_context(platform_engine, some_tenant, is_super_admin=True) as session:
        visible = await session.execute(text("SELECT COUNT(*) FROM super_admin_audit"))
        assert int(visible.scalar_one()) >= 1


# ---------------------------------------------------------------------------
# R-4 — tenant_context drops to the application role
# ---------------------------------------------------------------------------


async def test_r4_tenant_context_runs_as_app_role_and_rls_binds(
    platform_engine: AsyncEngine, seed_tenant
) -> None:
    """Inside the context: current_user is the app role, session_user the platform role."""
    tenant_a, actor_a = await _tenant_with_actor(
        platform_engine, seed_tenant, name="R4 A", subdomain="r4-a"
    )
    tenant_b = await seed_tenant(name="R4 B", subdomain="r4-b")

    async with tenant_context(platform_engine, tenant_a, user_id=actor_a) as session:
        current, session_user = (
            await session.execute(text("SELECT current_user, session_user"))
        ).one()
    assert current == get_config().APP_DB_ROLE
    assert session_user == PLATFORM_ROLE

    with pytest.raises(DBAPIError, match="row-level security") as refused:
        async with tenant_context(platform_engine, tenant_a, user_id=actor_a) as session:
            await session.execute(
                text(
                    "INSERT INTO asset_classes (tenant_id, code, display_name) "
                    "VALUES (:tid, 'smuggled', 'Smuggled')"
                ),
                {"tid": str(tenant_b)},
            )
    assert _sqlstate(refused.value) == INSUFFICIENT_PRIVILEGE

    async with platform_engine.connect() as conn:
        smuggled = (
            await conn.execute(text("SELECT count(*) FROM asset_classes WHERE code = 'smuggled'"))
        ).scalar_one()
    assert smuggled == 0


# ---------------------------------------------------------------------------
# R-5 — what the role cannot do
# ---------------------------------------------------------------------------

_FORBIDDEN_STATEMENTS: tuple[tuple[str, str], ...] = (
    ("create table", "CREATE TABLE platform_probe (i integer)"),
    ("disable rls", "ALTER TABLE tenants DISABLE ROW LEVEL SECURITY"),
    ("drop policy", "DROP POLICY tenant_isolation ON asset_classes"),
    ("create role", "CREATE ROLE platform_probe_role"),
    ("bypassrls for app role", "ALTER ROLE portfoliflow_app BYPASSRLS"),
    ("set role superuser", "SET ROLE postgres"),
    ("copy to server file", "COPY tenants TO '/tmp/portfoliflow_platform_probe'"),
    ("truncate", "TRUNCATE tenants"),
)


async def _guarded_state(engine: AsyncEngine) -> tuple[object, ...]:
    """The objects R-5 tries to change, as the superuser sees them."""
    async with engine.connect() as conn:
        policy = (
            await conn.execute(
                text(
                    "SELECT qual, with_check FROM pg_policies "
                    "WHERE tablename = 'asset_classes' AND policyname = 'tenant_isolation'"
                )
            )
        ).one()
        table = (
            await conn.execute(
                text(
                    "SELECT relrowsecurity, relforcerowsecurity FROM pg_class "
                    "WHERE oid = 'public.tenants'::regclass"
                )
            )
        ).one()
        tenants = (await conn.execute(text("SELECT count(*) FROM tenants"))).scalar_one()
        probe = (
            await conn.execute(text("SELECT to_regclass('public.platform_probe') IS NOT NULL"))
        ).scalar_one()
        role = (
            await conn.execute(
                text(
                    "SELECT count(*) FROM pg_roles WHERE rolname = 'platform_probe_role' "
                    "OR (rolname = 'portfoliflow_app' AND rolbypassrls)"
                )
            )
        ).scalar_one()
    return (tuple(policy), tuple(table), tenants, probe, role)


async def test_r5_platform_role_cannot_change_structure(
    superuser_engine: AsyncEngine, platform_engine: AsyncEngine, seed_tenant
) -> None:
    """Every statement fails with 42501; afterwards nothing it targeted has changed."""
    await seed_tenant(name="R5", subdomain="r5")
    before = await _guarded_state(superuser_engine)
    assert before[2] == 1 and before[3] is False and before[4] == 0

    outcomes: dict[str, str | None] = {}
    for label, statement in _FORBIDDEN_STATEMENTS:
        try:
            async with platform_engine.begin() as conn:
                await conn.execute(text(statement))
        except DBAPIError as exc:
            outcomes[label] = _sqlstate(exc)
        else:
            outcomes[label] = "succeeded"

    assert outcomes == {label: INSUFFICIENT_PRIVILEGE for label, _ in _FORBIDDEN_STATEMENTS}
    assert await _guarded_state(superuser_engine) == before


# ---------------------------------------------------------------------------
# R-6 — the start-up schema check
# ---------------------------------------------------------------------------


async def test_r6_schema_check_is_ok_on_the_platform_engine(
    platform_engine: AsyncEngine,
) -> None:
    """``alembic_version`` is readable through the membership; the state is ``ok``."""
    check = await schema_revision.require_schema(platform_engine, component="platform-role test")

    assert check.state == "ok"
