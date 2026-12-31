# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (c) 2025-2026 Sönke Pinkernelle

"""The seven privileged paths on the platform role (ADR-0143 clauses 3 and 7, ADR-0152 §8.5).

Each test drives one sanctioned consumer of the web process's privileged
engine with the ``platform_engine`` fixture — ``portfoliflow_platform``,
``BYPASSRLS`` and membership in the application role, nothing else — in
place of the superuser engine it was written against:

* S-1 — path 1, ``LocalPasswordAuthBackend``: the ``login_audit`` writes
  and the lockout count.
* S-2 — path 3, ``SubdomainTenantResolver``: the subdomain lookup.
* S-3 — path 4, ``discover_bot_tokens``: the cross-tenant token scan.
* S-4 — path 5, the shared tick runner: the market-data tick and the case
  wake-up, each due read plus its per-tenant ``tenant_context`` work.
* S-5 — path 6, the super-admin operations and the seed step.
* S-6 — path 7, the agents' start-up walk: the tenant enumeration.

Path 2 (the pre-tenant session resolve in ``web/auth.py``) runs through
HTTP in ``tests/web/test_platform_engine_lifespan.py`` (W-6).

The scenarios are taken from the existing tests of each consumer, which
the module names where it borrows one. Database-backed, against the test
container, on the shared fixtures of ``tests/_db_fixtures.py``.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from cryptography.fernet import Fernet
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

import services.scheduler.tick_runner as tick_runner
from bot.token_discovery import SOURCE_VAULT, DiscoveredBot, discover_bot_tokens
from core.config import get_config
from core.repositories import (
    AssetClassRepository,
    CaseRepository,
    IreneScheduleRepository,
    tenant_context,
)
from core.repositories.market_data_schedule_repository import MarketDataScheduleRepository
from core.tenant_constants import SYSTEM_TENANT_ID
from services.agents.store import DbRestartStore
from services.auth.local_password import LOCKOUT_THRESHOLD, LocalPasswordAuthBackend
from services.credential_vault import MASTER_KEY_ENV_VAR, VaultCipher
from services.investments.live_refresh import TenantRefreshReport
from services.password_hashing import hash_password
from services.scheduler.tick_runner import (
    CaseWakeTickSummary,
    MarketDataTickSummary,
    run_case_wake_tick,
    run_market_data_tick,
)
from services.super_admin.operations import (
    create_super_admin_idempotent,
    create_tenant_idempotent,
    deactivate_tenant,
    reactivate_tenant,
    reset_owner_password,
    seed_tenant_defaults,
)
from services.tenant_defaults import install_irene_schedule
from services.tenant_resolution import SubdomainTenantResolver, UnknownSubdomainError

_PASSWORD = "correct-horse-battery-staple"


async def _seed_user(
    superuser_engine: AsyncEngine,
    tenant_id: UUID,
    *,
    email: str,
    password: str = _PASSWORD,
    is_super_admin: bool = False,
) -> UUID:
    """Insert one active owner with a real password hash (a superuser path)."""
    async with superuser_engine.begin() as conn:
        result = await conn.execute(
            text(
                "INSERT INTO users "
                "(tenant_id, email, password_hash, roles, is_super_admin, is_active) "
                "VALUES (:tid, :email, :hash, ARRAY['owner']::text[], :sa, TRUE) "
                "RETURNING id"
            ),
            {
                "tid": str(tenant_id),
                "email": email,
                "hash": hash_password(password),
                "sa": is_super_admin,
            },
        )
        return UUID(str(result.scalar_one()))


async def _login_audit(superuser_engine: AsyncEngine, email: str) -> list[tuple[Any, ...]]:
    async with superuser_engine.connect() as conn:
        result = await conn.execute(
            text(
                "SELECT success, failure_reason FROM login_audit "
                "WHERE email_attempted = :email ORDER BY created_at, id"
            ),
            {"email": email},
        )
        return [tuple(row) for row in result]


# ---------------------------------------------------------------------------
# S-1 — path 1: LocalPasswordAuthBackend
# Model: tests/auth/test_local_password_backend.py
# (test_authenticate_succeeds_with_correct_credentials,
#  test_authenticate_returns_none_on_wrong_password)
# ---------------------------------------------------------------------------


async def test_s1_login_audit_writes_on_the_platform_engine(
    app_engine: AsyncEngine,
    superuser_engine: AsyncEngine,
    platform_engine: AsyncEngine,
    seed_tenant,
) -> None:
    """One failed and one successful attempt write two ``login_audit`` rows."""
    tenant_id = await seed_tenant(name="S1", subdomain="s1")
    email = "s1@example.com"
    user_id = await _seed_user(superuser_engine, tenant_id, email=email)
    backend = LocalPasswordAuthBackend(app_engine=app_engine, audit_engine=platform_engine)

    failed = await backend.authenticate(email, "wrong-password", tenant_id=tenant_id)
    succeeded = await backend.authenticate(email, _PASSWORD, tenant_id=tenant_id)

    assert failed is None
    assert succeeded is not None and succeeded.id == user_id
    assert await _login_audit(superuser_engine, email) == [
        (False, "invalid_credentials"),
        (True, None),
    ]


async def test_s1_lockout_count_is_read_on_the_platform_engine(
    app_engine: AsyncEngine,
    superuser_engine: AsyncEngine,
    platform_engine: AsyncEngine,
    seed_tenant,
) -> None:
    """At the threshold the correct password is refused as ``lockout``.

    The failures are written through the backend itself, so the count the
    lockout check reads is the one the platform engine wrote.
    """
    tenant_id = await seed_tenant(name="S1 lockout", subdomain="s1-lock")
    email = "s1-lock@example.com"
    await _seed_user(superuser_engine, tenant_id, email=email)
    backend = LocalPasswordAuthBackend(app_engine=app_engine, audit_engine=platform_engine)

    for _ in range(LOCKOUT_THRESHOLD):
        assert await backend.authenticate(email, "wrong-password", tenant_id=tenant_id) is None
    assert await backend.authenticate(email, _PASSWORD, tenant_id=tenant_id) is None

    rows = await _login_audit(superuser_engine, email)
    assert len(rows) == LOCKOUT_THRESHOLD + 1
    assert rows[-1] == (False, "lockout")


# ---------------------------------------------------------------------------
# S-2 — path 3: SubdomainTenantResolver
# Model: tests/services/test_tenant_resolution.py
# ---------------------------------------------------------------------------


async def test_s2_subdomain_resolver_on_the_platform_engine(
    platform_engine: AsyncEngine,
    seed_tenant,
) -> None:
    """An active tenant resolves; an unknown subdomain raises as before."""
    tenant_id = await seed_tenant(name="S2", subdomain="s2-active")
    resolver = SubdomainTenantResolver(platform_engine)

    assert await resolver.resolve(host="s2-active.portfoliflow.net") == tenant_id
    with pytest.raises(UnknownSubdomainError):
        await resolver.resolve(host=f"s2-{uuid4().hex[:8]}.portfoliflow.net")


# ---------------------------------------------------------------------------
# S-3 — path 4: discover_bot_tokens
# Model: tests/bot/test_token_discovery.py
# (test_a_stored_token_without_an_enabled_row_starts), there on a fake
# engine; here the row is real and the scan crosses tenants.
# ---------------------------------------------------------------------------


async def test_s3_token_discovery_on_the_platform_engine(
    superuser_engine: AsyncEngine,
    platform_engine: AsyncEngine,
    seed_tenant,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A stored token without an ``enabled`` row starts — the same on both engines."""
    key = Fernet.generate_key().decode()
    monkeypatch.setenv(MASTER_KEY_ENV_VAR, key)
    cipher = VaultCipher(key)
    tenant_a = await seed_tenant(name="S3 A", subdomain="s3-a")
    await seed_tenant(name="S3 B", subdomain="s3-b")
    async with superuser_engine.begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO scoped_settings "
                "(scope, tenant_id, provider, key, is_secret, value_ciphertext) "
                "VALUES ('tenant', :tid, 'telegram', 'bot_token', TRUE, :ct)"
            ),
            {"tid": str(tenant_a), "ct": cipher.encrypt("token-a")},
        )

    on_platform = await discover_bot_tokens(platform_engine)
    on_superuser = await discover_bot_tokens(superuser_engine)

    expected = [DiscoveredBot(tenant_id=tenant_a, token="token-a", source=SOURCE_VAULT)]
    assert on_platform == expected
    assert on_platform == on_superuser


# ---------------------------------------------------------------------------
# S-4 — path 5: the shared tick runner
# ---------------------------------------------------------------------------


async def _make_market_data_due(app_engine: AsyncEngine, tenant_id: UUID) -> None:
    async with tenant_context(app_engine, tenant_id) as session:
        await MarketDataScheduleRepository(session).upsert_tenant_schedule(
            cadence="daily",
            preferred_hour=6,
            timezone="UTC",
            enabled=True,
            next_due_at=datetime.now(UTC) - timedelta(days=1),
        )


async def test_s4_market_data_tick_on_the_platform_engine(
    app_engine: AsyncEngine,
    superuser_engine: AsyncEngine,
    platform_engine: AsyncEngine,
    seed_tenant,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """One due tenant: refreshed and advanced, the same summary on both engines.

    Model: ``tests/services/scheduler/test_market_data_tick_runner.py``
    (``test_two_due_tenants_two_refreshes_and_advances``), which fakes every
    seam. Here only the provider refresh is replaced — it would reach the
    network — while the due read, ``tenant_context`` and the schedule
    advance are real. The stand-in records the role the refresh runs as.
    """
    tenant_id = await seed_tenant(name="S4 market data", subdomain="s4-md")
    roles: list[tuple[str, str]] = []

    async def _refresh(session: Any, **_: Any) -> TenantRefreshReport:
        row = (await session.execute(text("SELECT current_user, session_user"))).one()
        roles.append((row[0], row[1]))
        return TenantRefreshReport(considered=1, refreshed=1, inserted=1)

    monkeypatch.setattr(tick_runner, "refresh_tenant_live_data", _refresh)

    await _make_market_data_due(app_engine, tenant_id)
    on_superuser = await run_market_data_tick(superuser_engine)
    await _make_market_data_due(app_engine, tenant_id)
    on_platform = await run_market_data_tick(platform_engine)

    expected = MarketDataTickSummary(due=1, refreshed=1, skipped=0, errors=0)
    assert on_superuser == expected
    assert on_platform == expected
    app_role = get_config().APP_DB_ROLE
    assert roles[-1] == (app_role, "portfoliflow_platform")

    async with tenant_context(app_engine, tenant_id) as session:
        schedule = await MarketDataScheduleRepository(session).get_for_tenant()
    assert schedule is not None
    assert schedule.next_due_at > datetime.now(UTC)


_T0 = datetime(2026, 11, 1, 9, 0, tzinfo=UTC)
_TICK = datetime(2026, 11, 3, 6, 0, tzinfo=UTC)
_TODAY = date(2026, 11, 3)


async def _waiting_cases(
    app_engine: AsyncEngine, tenant_id: UUID, user_id: UUID, *, label: str
) -> None:
    """Two due cases (today, overdue) and one for tomorrow — the WK-01 set."""
    for title, wait_until in (
        (f"{label} today", _TODAY),
        (f"{label} overdue", _TODAY - timedelta(days=1)),
        (f"{label} tomorrow", _TODAY + timedelta(days=1)),
    ):
        async with tenant_context(app_engine, tenant_id, user_id=user_id) as session:
            repo = CaseRepository(session)
            case = await repo.create(title=title, opened_by=user_id, opened_actor="pm", now=_T0)
            await repo.wait(case.id, wait_until=wait_until, by=user_id, now=_T0)


async def test_s4_case_wake_tick_on_the_platform_engine(
    app_engine: AsyncEngine,
    superuser_engine: AsyncEngine,
    platform_engine: AsyncEngine,
    seed_tenant,
) -> None:
    """Two due cases lifted, one left — the same summary on both engines.

    Model: ``tests/services/cases/test_wake_tick.py`` (WK-01). The first
    set runs on the superuser engine, the second on the platform engine.
    """
    tenant_id = await seed_tenant(name="S4 wake")
    user_id = await _seed_user(superuser_engine, tenant_id, email="s4-wake@example.com")
    async with tenant_context(app_engine, tenant_id) as session:
        await install_irene_schedule(IreneScheduleRepository(session), now=_T0)

    await _waiting_cases(app_engine, tenant_id, user_id, label="first")
    on_superuser = await run_case_wake_tick(superuser_engine, now=_TICK)
    await _waiting_cases(app_engine, tenant_id, user_id, label="second")
    on_platform = await run_case_wake_tick(platform_engine, now=_TICK)

    expected = CaseWakeTickSummary(
        tenants_seen=1,
        tenants_claimed=1,
        tenants_skipped_locked=0,
        tenants_failed=0,
        cases_lifted=2,
    )
    assert on_superuser == expected
    assert on_platform == expected


# ---------------------------------------------------------------------------
# S-5 — path 6: the super-admin operations and the seed step
# Model: tests/services/super_admin/test_operations.py and
# tests/services/super_admin/test_seed_tenant_defaults.py
# ---------------------------------------------------------------------------


async def test_s5_super_admin_operations_on_the_platform_engine(
    superuser_engine: AsyncEngine,
    platform_engine: AsyncEngine,
) -> None:
    """Every operation commits; the seeded catalogue is the new tenant's own."""
    async with superuser_engine.begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO tenants (id, name, subdomain) "
                "VALUES (:id, 'Platform Administration', 'admin')"
            ),
            {"id": str(SYSTEM_TENANT_ID)},
        )
    actor = await _seed_user(
        superuser_engine, SYSTEM_TENANT_ID, email="actor@super.example", is_super_admin=True
    )

    async with platform_engine.begin() as conn:
        summary = await create_tenant_idempotent(
            conn,
            name="S5 Customer",
            subdomain="s5cust",
            owner_email="owner@s5cust.example",
            owner_password=_PASSWORD,
            actor_super_admin_id=actor,
        )
    tenant_id = summary.id
    async with platform_engine.begin() as conn:
        await deactivate_tenant(conn, tenant_id=tenant_id, actor_super_admin_id=actor)
    async with platform_engine.begin() as conn:
        await reactivate_tenant(conn, tenant_id=tenant_id, actor_super_admin_id=actor)
    async with platform_engine.begin() as conn:
        await reset_owner_password(
            conn,
            tenant_id=tenant_id,
            new_password="another-correct-horse-battery",
            actor_super_admin_id=actor,
        )
    async with platform_engine.begin() as conn:
        await create_super_admin_idempotent(
            conn,
            email="second@super.example",
            password=_PASSWORD,
            actor_super_admin_id=actor,
        )

    async with superuser_engine.connect() as conn:
        tenant = (
            await conn.execute(
                text("SELECT is_active FROM tenants WHERE id = :id"), {"id": str(tenant_id)}
            )
        ).one()
        owner_id = (
            await conn.execute(
                text("SELECT id FROM users WHERE tenant_id = :tid AND email = :e"),
                {"tid": str(tenant_id), "e": "owner@s5cust.example"},
            )
        ).scalar_one()
        second_admin = (
            await conn.execute(
                text("SELECT is_super_admin FROM users WHERE email = 'second@super.example'")
            )
        ).scalar_one()
        actions = [
            row.action
            for row in await conn.execute(
                text("SELECT action FROM super_admin_audit ORDER BY created_at, id")
            )
        ]
    assert tenant.is_active is True
    assert second_admin is True
    assert actions == [
        "create_tenant",
        "deactivate_tenant",
        "reactivate_tenant",
        "reset_owner_password",
        "create_super_admin",
    ]

    await seed_tenant_defaults(
        platform_engine, tenant_id=tenant_id, actor_user_id=UUID(str(owner_id))
    )

    async with tenant_context(platform_engine, tenant_id) as session:
        unclassified = await AssetClassRepository(session).get_by_code("unclassified")
        catalogue = await AssetClassRepository(session).list_all()
    assert unclassified is not None
    assert len(catalogue) > 1
    assert {ac.tenant_id for ac in catalogue} == {tenant_id}
    async with superuser_engine.connect() as conn:
        seeded_tenants = {
            UUID(str(row.tenant_id))
            for row in await conn.execute(text("SELECT DISTINCT tenant_id FROM asset_classes"))
        }
    assert seeded_tenants == {tenant_id}


# ---------------------------------------------------------------------------
# S-6 — path 7: the agents' start-up walk
# ---------------------------------------------------------------------------


async def test_s6_the_start_up_walk_enumerates_the_tenants_on_the_platform_engine(
    app_engine: AsyncEngine,
    superuser_engine: AsyncEngine,
    platform_engine: AsyncEngine,
    seed_tenant,
) -> None:
    """Every tenant, a deactivated one included — the same on both engines.

    What the walk then does to a tenant's jobs runs on the application's
    engine: ``tests/web/test_agent_runner_lifespan.py`` (AL-01).
    """
    active = await seed_tenant(name="S6 active")
    deactivated = await seed_tenant(name="S6 deactivated", is_active=False)

    on_platform = await DbRestartStore(app_engine, privileged_engine=platform_engine).tenants()
    on_superuser = await DbRestartStore(app_engine, privileged_engine=superuser_engine).tenants()

    assert on_platform == sorted([active, deactivated])
    assert on_superuser == on_platform
