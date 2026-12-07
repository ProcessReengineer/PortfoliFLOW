# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (c) 2025-2026 Sönke Pinkernelle

"""The web process's privileged engine under ADR-0143.

``WebSettings.privileged_database_url`` resolves "``DATABASE_URL_PLATFORM``,
else ``DATABASE_URL_SUPERUSER``"; the lifespan builds
``app.state.audit_engine`` from the result, names the variable in one INFO
line and hands the same URL to the Telegram bot. Pinned here:

* W-1 — the resolver: platform set, unset, blank, neither (no database).
* W-2 — the hazard the suite's pin closes: a ``DATABASE_URL_PLATFORM`` in
  an env file never reaches a test's ``WebSettings``, because
  ``tests/_test_database.py`` sets the variable to the empty string.
* W-3 — the start-up log line names the variable and never the URL.
* W-4 — ``start_bot`` receives the resolved URL.
* W-5 — a real lifespan on the platform role, with an empty superuser URL:
  the engine connects as ``portfoliflow_platform`` and ``/health`` is ok.
* W-6 — paths 1, 2 and 3 through HTTP on that app: a login round trip and
  one authenticated request.
* The suite's own helper, :func:`tests._test_database.platform_test_database_url`.

W-1 to W-4 and the helper's tests are database-free: the URLs there are
never connected to (``create_async_engine`` builds a lazy pool). W-5 and
W-6 run against the test container through ``platform_engine``.
"""

from __future__ import annotations

import logging
import os
from collections.abc import AsyncGenerator
from pathlib import Path
from uuid import UUID

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

import bot.config
import bot.telegram_bot
import web.main
from core.tenant_constants import SENTINEL_TENANT_ID
from services.password_hashing import hash_password
from services.tenant_resolution import TenantResolver, UnknownSubdomainError
from tests._db_fixtures import platform_engine, superuser_engine  # noqa: F401 — fixtures
from tests._test_database import (
    DEFAULT_TEST_DATABASE_URL_PLATFORM,
    TestDatabaseError,
    platform_test_database_url,
)
from web.main import create_app
from web.settings import PrivilegedDatabaseUrl, WebSettings

_PLATFORM_URL = "postgresql+asyncpg://plat_user:plat-secret-pw@127.0.0.1:1/absent"
_SUPERUSER_URL = "postgresql+asyncpg://su_user:su-secret-pw@127.0.0.1:1/absent"
_PLATFORM_LINE = "privileged engine: built from DATABASE_URL_PLATFORM"
_FALLBACK_LINE = (
    "privileged engine: built from DATABASE_URL_SUPERUSER "
    "(fallback — DATABASE_URL_PLATFORM is not set)"
)


def _settings(**overrides: object) -> WebSettings:
    """Offline web settings: no app database, no scheduler."""
    values: dict[str, object] = {
        "web_host": "127.0.0.1",
        "web_port": 8000,
        "database_url": None,
        "tick_scheduler_enabled": False,
    }
    values.update(overrides)
    return WebSettings(**values)  # type: ignore[arg-type]


# ---------------------------------------------------------------------------
# W-1 — the resolver
# ---------------------------------------------------------------------------


def test_w1_platform_url_wins_when_set() -> None:
    settings = _settings(database_url_platform=_PLATFORM_URL, database_url_superuser=_SUPERUSER_URL)

    assert settings.privileged_database_url() == PrivilegedDatabaseUrl(
        _PLATFORM_URL, "DATABASE_URL_PLATFORM"
    )


def test_w1_superuser_url_is_the_fallback_when_platform_is_unset() -> None:
    settings = _settings(database_url_platform=None, database_url_superuser=_SUPERUSER_URL)

    assert settings.privileged_database_url() == PrivilegedDatabaseUrl(
        _SUPERUSER_URL, "DATABASE_URL_SUPERUSER"
    )


@pytest.mark.parametrize("blank", ["", "   ", "\t\n"])
def test_w1_a_blank_platform_url_counts_as_unset(blank: str) -> None:
    settings = _settings(database_url_platform=blank, database_url_superuser=_SUPERUSER_URL)

    assert settings.privileged_database_url() == PrivilegedDatabaseUrl(
        _SUPERUSER_URL, "DATABASE_URL_SUPERUSER"
    )


@pytest.mark.parametrize("superuser", [None, "", "  "])
def test_w1_neither_set_resolves_to_nothing(superuser: str | None) -> None:
    settings = _settings(database_url_platform=None, database_url_superuser=superuser)

    assert settings.privileged_database_url() == PrivilegedDatabaseUrl(None, None)


# ---------------------------------------------------------------------------
# W-2 — the pin keeps an env-file platform URL out of the suite
# ---------------------------------------------------------------------------


def test_w2_env_file_platform_url_never_reaches_a_test(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The pinned empty value outranks the file; without the pin the file wins.

    The env file stands in for a developer's ``.env``. ``WebSettings`` reads
    it as its env file; the pinned environment is never written to, and the
    one ``delenv`` below (the counter-proof) builds no engine.
    """
    file_url = "postgresql+asyncpg://from_env_file:file-secret@file-host:5999/dev_db"
    env_file = tmp_path / ".env"
    env_file.write_text(f"DATABASE_URL_PLATFORM={file_url}\n", encoding="utf-8")

    assert os.environ.get("DATABASE_URL_PLATFORM") == ""
    pinned = WebSettings(_env_file=env_file).privileged_database_url()  # type: ignore[call-arg]
    assert pinned.url != file_url
    assert pinned.variable != "DATABASE_URL_PLATFORM"

    monkeypatch.delenv("DATABASE_URL_PLATFORM")
    unpinned = WebSettings(_env_file=env_file).privileged_database_url()  # type: ignore[call-arg]
    assert unpinned == PrivilegedDatabaseUrl(file_url, "DATABASE_URL_PLATFORM")


# ---------------------------------------------------------------------------
# W-3 — one INFO line, the variable's name, never the URL
# Model for the unconnected URLs: tests/web/test_tick_scheduler_lifespan.py
# ---------------------------------------------------------------------------


async def _lifespan_records(
    settings: WebSettings, caplog: pytest.LogCaptureFixture
) -> list[logging.LogRecord]:
    with caplog.at_level(logging.DEBUG):
        app = create_app(settings)
        async with app.router.lifespan_context(app):
            pass
    return list(caplog.records)


def _assert_no_url_leaks(records: list[logging.LogRecord]) -> None:
    for record in records:
        message = record.getMessage()
        for secret in (_PLATFORM_URL, _SUPERUSER_URL, "plat-secret-pw", "su-secret-pw"):
            assert secret not in message, f"{record.name}: {message}"


async def test_w3_platform_start_logs_the_variable_once(
    caplog: pytest.LogCaptureFixture,
) -> None:
    records = await _lifespan_records(
        _settings(database_url_platform=_PLATFORM_URL, database_url_superuser=_SUPERUSER_URL),
        caplog,
    )

    lines = [r for r in records if r.getMessage().startswith("privileged engine:")]
    assert [(r.levelno, r.getMessage()) for r in lines] == [(logging.INFO, _PLATFORM_LINE)]
    _assert_no_url_leaks(records)


async def test_w3_fallback_start_logs_the_fallback_once(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """``DATABASE_URL_PLATFORM`` is left to the pinned environment (blank)."""
    records = await _lifespan_records(_settings(database_url_superuser=_SUPERUSER_URL), caplog)

    lines = [r for r in records if r.getMessage().startswith("privileged engine:")]
    assert [(r.levelno, r.getMessage()) for r in lines] == [(logging.INFO, _FALLBACK_LINE)]
    _assert_no_url_leaks(records)


async def test_w3_no_line_when_neither_is_set(caplog: pytest.LogCaptureFixture) -> None:
    records = await _lifespan_records(
        _settings(database_url_platform=None, database_url_superuser=None), caplog
    )

    assert not [r for r in records if r.getMessage().startswith("privileged engine:")]


# ---------------------------------------------------------------------------
# W-4 — start_bot receives the resolved URL
# Model: tests/web/test_bot_tenant_binding.py
# (test_an_unresolvable_subdomain_still_starts_the_bot_for_discovery)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("platform", "expected"),
    [(_PLATFORM_URL, _PLATFORM_URL), (None, _SUPERUSER_URL)],
    ids=["platform-set", "platform-unset"],
)
async def test_w4_start_bot_gets_the_privileged_url(
    monkeypatch: pytest.MonkeyPatch, platform: str | None, expected: str
) -> None:
    monkeypatch.setenv("TELEGRAM_BOT_ENABLED", "true")
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "tok")
    monkeypatch.setenv("SHIRLEY_BOT_TENANT_SUBDOMAIN", "nope")
    monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://app:pw@127.0.0.1:1/never")
    monkeypatch.setattr(bot.config, "_instance", None)

    class _UnknownSubdomainResolver(TenantResolver):
        def __init__(self, engine: object) -> None:
            pass

        async def resolve(self, *, host: str) -> UUID:
            raise UnknownSubdomainError(f"No tenant registered for host {host!r}")

    monkeypatch.setattr(web.main, "SubdomainTenantResolver", _UnknownSubdomainResolver)

    calls: list[dict[str, object]] = []

    def _sentinel_start_bot(**kwargs: object) -> None:
        calls.append(kwargs)

    monkeypatch.setattr(bot.telegram_bot, "start_bot", _sentinel_start_bot)

    app = create_app(
        _settings(database_url_platform=platform, database_url_superuser=_SUPERUSER_URL)
    )
    async with app.router.lifespan_context(app):
        pass

    assert calls == [{"tenant_id": None, "database_url": "", "superuser_url": expected}]


# ---------------------------------------------------------------------------
# W-5 / W-6 — a real lifespan on the platform role
# Model for W-6: tests/web/test_login_flow.py
# (test_get_root_with_session_redirects_to_front_office)
# ---------------------------------------------------------------------------

_TRUNCATE = text(
    "TRUNCATE TABLE login_audit, sessions, audit_log, data_store_entries, users, tenants "
    "RESTART IDENTITY CASCADE"
)
_EMAIL = "platform-login@example.com"
_PASSWORD = "correct-horse-battery-staple"


@pytest_asyncio.fixture
async def platform_app_client(
    superuser_engine: AsyncEngine,
    platform_engine: AsyncEngine,
) -> AsyncGenerator[tuple[AsyncClient, object], None]:
    """An app whose privileged engine is the platform role; superuser URL empty."""
    async with superuser_engine.begin() as conn:
        await conn.execute(_TRUNCATE)
        await conn.execute(
            text(
                "INSERT INTO tenants (id, name, subdomain) "
                "VALUES (:id, 'Sentinel Tenant', 'minathena-capital')"
            ),
            {"id": str(SENTINEL_TENANT_ID)},
        )
        await conn.execute(
            text(
                "INSERT INTO users (tenant_id, email, password_hash, roles, is_active) "
                "VALUES (:tid, :email, :hash, ARRAY['owner']::text[], TRUE)"
            ),
            {
                "tid": str(SENTINEL_TENANT_ID),
                "email": _EMAIL,
                "hash": hash_password(_PASSWORD),
            },
        )
    settings = WebSettings(
        web_host="127.0.0.1",
        web_port=8000,
        database_url=os.environ["DATABASE_URL"],
        database_url_platform=platform_engine.url.render_as_string(hide_password=False),
        database_url_superuser="",
        session_cookie_secure=False,
        tick_scheduler_enabled=False,
    )
    app = create_app(settings)
    try:
        async with (
            AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client,
            app.router.lifespan_context(app),
        ):
            yield client, app
    finally:
        async with superuser_engine.begin() as conn:
            await conn.execute(_TRUNCATE)


async def test_w5_lifespan_runs_on_the_platform_role(
    platform_app_client: tuple[AsyncClient, object],
) -> None:
    client, app = platform_app_client
    audit_engine: AsyncEngine = app.state.audit_engine  # type: ignore[attr-defined]

    async with audit_engine.connect() as conn:
        user = (await conn.execute(text("SELECT current_user"))).scalar_one()
    response = await client.get("/health")

    assert user == "portfoliflow_platform"
    assert response.status_code == 200
    body = response.json()
    assert (body["status"], body["schema"]) == ("ok", "ok")


async def test_w6_login_and_an_authenticated_request(
    platform_app_client: tuple[AsyncClient, object],
    superuser_engine: AsyncEngine,
) -> None:
    """Paths 1 (login_audit), 3 (subdomain lookup) and 2 (session resolve) over HTTP."""
    client, _app = platform_app_client

    login_page = await client.get("/login")
    csrf = login_page.cookies.get("portfoliflow_csrf_pre_session")
    assert csrf is not None
    login = await client.post(
        "/login",
        data={"email": _EMAIL, "password": _PASSWORD, "csrf_token": csrf},
        follow_redirects=False,
    )
    assert login.status_code == 303

    page = await client.get("/front-office", follow_redirects=False)

    assert page.status_code == 200
    assert _EMAIL in page.text
    async with superuser_engine.connect() as conn:
        rows = (
            await conn.execute(
                text("SELECT success FROM login_audit WHERE email_attempted = :e"),
                {"e": _EMAIL},
            )
        ).all()
    assert [tuple(r) for r in rows] == [(True,)]


# ---------------------------------------------------------------------------
# The suite's helper: platform_test_database_url
# ---------------------------------------------------------------------------

_PINNED_SUPERUSER = "postgresql+asyncpg://postgres:pw@localhost:5433/portfoliflow_test"


@pytest.fixture
def _bare_rootdir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A root with an empty ``.env`` and a known pinned superuser URL."""
    (tmp_path / ".env").write_text("", encoding="utf-8")
    monkeypatch.setenv("DATABASE_URL_SUPERUSER", _PINNED_SUPERUSER)
    for name in ("TEST_DATABASE_URL", "TEST_DATABASE_URL_SUPERUSER", "TEST_DATABASE_URL_PLATFORM"):
        monkeypatch.setenv(name, "")
    return tmp_path


def test_helper_defaults_when_the_test_defaults_are_in_use(_bare_rootdir: Path) -> None:
    before = dict(os.environ)

    assert platform_test_database_url(_bare_rootdir) == DEFAULT_TEST_DATABASE_URL_PLATFORM
    assert dict(os.environ) == before


def test_helper_takes_an_explicit_url_from_env_file(_bare_rootdir: Path) -> None:
    explicit = "postgresql+asyncpg://portfoliflow_platform:x@127.0.0.1:5433/portfoliflow_test"
    (_bare_rootdir / ".env").write_text(f"TEST_DATABASE_URL_PLATFORM={explicit}\n", "utf-8")

    assert platform_test_database_url(_bare_rootdir) == explicit


def test_helper_returns_none_beside_explicit_test_urls(
    _bare_rootdir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TEST_DATABASE_URL", "postgresql+asyncpg://a:b@localhost:5433/x")
    monkeypatch.setenv("TEST_DATABASE_URL_SUPERUSER", "postgresql+asyncpg://c:d@localhost:5433/x")

    assert platform_test_database_url(_bare_rootdir) is None


def test_helper_refuses_another_database(
    _bare_rootdir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(
        "TEST_DATABASE_URL_PLATFORM",
        "postgresql+asyncpg://portfoliflow_platform:x@localhost:5432/portfoliflow_dev",
    )

    with pytest.raises(TestDatabaseError):
        platform_test_database_url(_bare_rootdir)
