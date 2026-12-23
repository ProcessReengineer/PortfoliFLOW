# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (c) 2025-2026 Sönke Pinkernelle

"""The idle timer and the dead sessions of a tenant (ADR-0148).

* A request a person makes resets the idle timer, whatever Area it comes
  from: the reset is :func:`web.auth.require_session`'s, the dependency of
  every such route, and not a loader's.
* Inside the throttle window it writes nothing.
* The three background polls depend on
  :func:`web.auth.require_session_without_touch` and leave the timer alone,
  so a tab left open does not keep its session alive.
* A sign-in deletes the tenant's dead sessions.

Two throwaway routes, one per dependency, are mounted on a freshly built
app. ``last_seen_at`` is rolled back and read on a separate superuser
connection.

Live-DB only, except the source test at the end; the live tests skip
cleanly when ``DATABASE_URL`` or ``DATABASE_URL_SUPERUSER`` is unset.
"""

from __future__ import annotations

import ast
import os
import pathlib
from collections.abc import AsyncGenerator
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest
import pytest_asyncio
from dotenv import load_dotenv
from fastapi import Depends, FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import NullPool, text
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from core.tenant_constants import SENTINEL_TENANT_ID
from services.auth.session import IDLE_TIMEOUT, TOUCH_THROTTLE_SECONDS, SessionDTO
from services.password_hashing import hash_password
from web.auth import require_session, require_session_without_touch
from web.main import create_app
from web.settings import WebSettings

_ROOT = pathlib.Path(__file__).resolve().parents[2]

load_dotenv(_ROOT / ".env")

DATABASE_URL = os.getenv("DATABASE_URL")
DATABASE_URL_SUPERUSER = os.getenv("DATABASE_URL_SUPERUSER")

_PERSON_ROUTE = "/__test__/a-request-a-person-makes"
_POLL_ROUTE = "/__test__/a-background-poll"

# The routes a page calls by itself, every 15 seconds (ADR-0148 §2).
_POLLS: dict[str, str] = {
    "web/routes/market_data.py": "poll_refresh",
    "web/routes/overview.py": "poll_overview_refresh",
    "web/routes/watch_desk.py": "poll_briefing",
}


def _require_db() -> None:
    if not DATABASE_URL or not DATABASE_URL_SUPERUSER:
        pytest.skip(
            "DATABASE_URL and DATABASE_URL_SUPERUSER must be set; "
            "skipping the live-DB session lifetime tests.",
            allow_module_level=False,
        )


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest_asyncio.fixture
async def observer_engine() -> AsyncGenerator[AsyncEngine, None]:
    """Superuser engine that rolls ``last_seen_at`` back and reads it."""
    _require_db()
    engine = create_async_engine(DATABASE_URL_SUPERUSER, future=True, poolclass=NullPool)
    try:
        yield engine
    finally:
        await engine.dispose()


@pytest_asyncio.fixture
async def seeded_owner(observer_engine: AsyncEngine) -> tuple[str, str]:
    """Seed the primary tenant plus an owner user; return (email, pw)."""
    async with observer_engine.begin() as conn:
        await conn.execute(
            text(
                "TRUNCATE TABLE sessions, login_audit, audit_log, "
                "users, tenants RESTART IDENTITY CASCADE"
            )
        )
        await conn.execute(
            text(
                "INSERT INTO tenants (id, name, subdomain) "
                "VALUES (:id, :name, 'minathena-capital') "
                "ON CONFLICT (id) DO NOTHING"
            ),
            {"id": str(SENTINEL_TENANT_ID), "name": "Primary Tenant"},
        )
        email = f"owner-{uuid4().hex}@example.com"
        plaintext = "correct-horse-battery-staple"
        await conn.execute(
            text(
                """
                INSERT INTO users
                    (id, tenant_id, email, password_hash, roles, is_active)
                VALUES
                    (:id, :tid, :email, :hash,
                     ARRAY['owner']::text[], TRUE)
                """
            ),
            {
                "id": str(uuid4()),
                "tid": str(SENTINEL_TENANT_ID),
                "email": email,
                "hash": hash_password(plaintext),
            },
        )
    return email, plaintext


def _build_app() -> FastAPI:
    settings = WebSettings(
        web_host="127.0.0.1",
        web_port=8000,
        session_cookie_name="portfoliflow_session",
        csrf_cookie_name="portfoliflow_csrf_pre_session",
        database_url=DATABASE_URL,
        database_url_superuser=DATABASE_URL_SUPERUSER,
        session_cookie_secure=False,
    )
    app = create_app(settings)

    @app.get(_PERSON_ROUTE)
    async def _a_request_a_person_makes(
        _session: SessionDTO = Depends(require_session),
    ) -> dict[str, bool]:
        return {"ok": True}

    @app.get(_POLL_ROUTE)
    async def _a_background_poll(
        _session: SessionDTO = Depends(require_session_without_touch),
    ) -> dict[str, bool]:
        return {"ok": True}

    return app


@pytest_asyncio.fixture
async def client(seeded_owner: tuple[str, str]) -> AsyncGenerator[AsyncClient, None]:
    app = _build_app()
    transport = ASGITransport(app=app)
    async with (
        AsyncClient(transport=transport, base_url="http://testserver") as http,
        app.router.lifespan_context(app),
    ):
        yield http


async def _login(client: AsyncClient, email: str, password: str) -> None:
    """Establish a session cookie via GET /login + POST /login."""
    get_response = await client.get("/login")
    csrf = get_response.cookies.get("portfoliflow_csrf_pre_session")
    assert csrf is not None
    resp = await client.post(
        "/login",
        data={"email": email, "password": password, "csrf_token": csrf},
        follow_redirects=False,
    )
    assert resp.status_code in (302, 303)


async def _roll_last_seen_back(engine: AsyncEngine, by: timedelta) -> None:
    """Set ``last_seen_at`` of every session to ``by`` before now."""
    async with engine.begin() as conn:
        await conn.execute(
            text("UPDATE sessions SET last_seen_at = :ts"),
            {"ts": datetime.now(timezone.utc) - by},
        )


async def _seconds_since_last_seen(engine: AsyncEngine) -> float:
    """Age of the one session's ``last_seen_at``, on the database's clock."""
    async with engine.connect() as conn:
        result = await conn.execute(
            text("SELECT EXTRACT(EPOCH FROM (NOW() - last_seen_at)) FROM sessions")
        )
        return float(result.scalar_one())


# ---------------------------------------------------------------------------
# The idle timer
# ---------------------------------------------------------------------------


async def test_a_request_a_person_makes_resets_the_idle_timer(
    client: AsyncClient,
    seeded_owner: tuple[str, str],
    observer_engine: AsyncEngine,
) -> None:
    email, password = seeded_owner
    await _login(client, email, password)
    await _roll_last_seen_back(observer_engine, timedelta(hours=1))

    response = await client.get(_PERSON_ROUTE)

    assert response.status_code == 200
    assert await _seconds_since_last_seen(observer_engine) < TOUCH_THROTTLE_SECONDS


async def test_inside_the_throttle_window_the_request_writes_nothing(
    client: AsyncClient,
    seeded_owner: tuple[str, str],
    observer_engine: AsyncEngine,
) -> None:
    email, password = seeded_owner
    await _login(client, email, password)
    rolled_back = TOUCH_THROTTLE_SECONDS / 2
    await _roll_last_seen_back(observer_engine, timedelta(seconds=rolled_back))

    response = await client.get(_PERSON_ROUTE)

    assert response.status_code == 200
    assert await _seconds_since_last_seen(observer_engine) >= rolled_back - 1


async def test_a_background_poll_leaves_the_idle_timer_alone(
    client: AsyncClient,
    seeded_owner: tuple[str, str],
    observer_engine: AsyncEngine,
) -> None:
    email, password = seeded_owner
    await _login(client, email, password)
    await _roll_last_seen_back(observer_engine, timedelta(hours=1))

    response = await client.get(_POLL_ROUTE)

    assert response.status_code == 200
    assert await _seconds_since_last_seen(observer_engine) >= 3600 - 1


async def test_a_poll_does_not_revive_a_session_that_idled_out(
    client: AsyncClient,
    seeded_owner: tuple[str, str],
    observer_engine: AsyncEngine,
) -> None:
    email, password = seeded_owner
    await _login(client, email, password)
    await _roll_last_seen_back(observer_engine, IDLE_TIMEOUT + timedelta(minutes=1))

    poll = await client.get(_POLL_ROUTE, follow_redirects=False)
    person = await client.get(_PERSON_ROUTE, follow_redirects=False)

    assert poll.status_code == 303
    assert person.status_code == 303


# ---------------------------------------------------------------------------
# Dead sessions
# ---------------------------------------------------------------------------


async def test_a_sign_in_deletes_the_dead_sessions_of_the_tenant(
    client: AsyncClient,
    seeded_owner: tuple[str, str],
    observer_engine: AsyncEngine,
) -> None:
    email, password = seeded_owner
    await _login(client, email, password)
    await _roll_last_seen_back(observer_engine, IDLE_TIMEOUT + timedelta(minutes=1))

    await _login(client, email, password)

    async with observer_engine.connect() as conn:
        count = (await conn.execute(text("SELECT count(*) FROM sessions"))).scalar_one()
    assert count == 1
    assert await _seconds_since_last_seen(observer_engine) < TOUCH_THROTTLE_SECONDS


# ---------------------------------------------------------------------------
# The polls stay on the dependency without touch (source test, no database)
# ---------------------------------------------------------------------------


def _session_dependency_of(source: str, function: str) -> str:
    """Name inside ``Depends(…)`` of ``function``'s ``session`` parameter."""
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.AsyncFunctionDef) and node.name == function:
            arguments = node.args
            positional = arguments.posonlyargs + arguments.args
            defaults = dict(zip(reversed(positional), reversed(arguments.defaults), strict=False))
            for argument, default in defaults.items():
                if argument.arg == "session":
                    assert isinstance(default, ast.Call)
                    assert isinstance(default.args[0], ast.Name)
                    return default.args[0].id
    raise AssertionError(f"{function} has no session parameter with a default")


@pytest.mark.parametrize(("path", "function"), sorted(_POLLS.items()))
def test_each_background_poll_depends_on_the_session_without_touch(
    path: str, function: str
) -> None:
    source = (_ROOT / path).read_text(encoding="utf-8")
    assert _session_dependency_of(source, function) == "require_session_without_touch"
