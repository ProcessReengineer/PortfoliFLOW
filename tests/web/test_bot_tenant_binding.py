# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (c) 2025-2026 Sönke Pinkernelle

"""The lifespan's environment-token binding after D-HS-1-1.

The deprecated ``TELEGRAM_BOT_TOKEN`` dispatcher is bound to the tenant the
web lifespan resolves ``SHIRLEY_BOT_TENANT_SUBDOMAIN`` to. These tests pin
what that binding guarantees:

* :func:`web.main._resolve_env_bot_tenant` never raises. A missing
  resolver, an unknown subdomain and a failing lookup each cost one
  WARNING naming the cause and yield ``None`` — and a failing lookup is
  named by its exception type only, never its text, which may carry
  connection detail.
* A subdomain that does not resolve costs the environment-token dispatcher
  only: the lifespan still calls :func:`bot.telegram_bot.start_bot`, with no
  tenant and the superuser URL, so discovery starts the bots of tenants
  that store their own token. ``start_bot`` then refuses the environment
  token itself (``tests/bot/test_telegram_bot.py``).

All DB-free and network-free: the resolvers are stand-ins, the superuser
engine is built lazily and never connected, and ``start_bot`` is replaced
by a recording sentinel, so no polling thread starts.
"""

from __future__ import annotations

import logging
from uuid import UUID

import pytest

import bot.config
import bot.telegram_bot
import web.main
from services.tenant_resolution import (
    ExplicitHostHeaderResolver,
    TenantResolver,
    UnknownSubdomainError,
)
from web.main import _resolve_env_bot_tenant, create_app
from web.settings import WebSettings

_TENANT = UUID("33333333-3333-3333-3333-333333333333")
_DUMMY_SUPERUSER_URL = "postgresql+asyncpg://su:pw@127.0.0.1:1/never"


def _warnings(caplog: pytest.LogCaptureFixture) -> list[logging.LogRecord]:
    """Return the WARNING records the web logger emitted."""
    return [
        r for r in caplog.records if r.name == "portfoliflow.web" and r.levelno == logging.WARNING
    ]


class _FailingResolver(TenantResolver):
    """A resolver whose lookup fails the way an unreachable database does."""

    async def resolve(self, *, host: str) -> UUID:
        raise RuntimeError("secret-detail")


async def test_no_resolver_yields_no_tenant(caplog: pytest.LogCaptureFixture) -> None:
    """Without an audit engine there is no resolver: one WARNING, no tenant."""
    with caplog.at_level(logging.INFO, logger="portfoliflow.web"):
        assert await _resolve_env_bot_tenant(None, "acme") is None

    warnings = _warnings(caplog)
    assert len(warnings) == 1
    assert "(audit engine missing)" in warnings[0].getMessage()


async def test_an_unknown_subdomain_yields_no_tenant(caplog: pytest.LogCaptureFixture) -> None:
    """A subdomain no active tenant carries: one WARNING, no tenant."""
    with caplog.at_level(logging.INFO, logger="portfoliflow.web"):
        assert await _resolve_env_bot_tenant(ExplicitHostHeaderResolver({}), "acme") is None

    warnings = _warnings(caplog)
    assert len(warnings) == 1
    assert "names no active tenant" in warnings[0].getMessage()


async def test_a_known_subdomain_yields_its_tenant() -> None:
    """The ordinary case: the subdomain's tenant id comes back."""
    resolver = ExplicitHostHeaderResolver({"acme": _TENANT})

    assert await _resolve_env_bot_tenant(resolver, "acme") == _TENANT


async def test_a_failing_lookup_is_named_by_type_only(caplog: pytest.LogCaptureFixture) -> None:
    """Any other failure: one WARNING with the exception type, never its text."""
    with caplog.at_level(logging.DEBUG):
        assert await _resolve_env_bot_tenant(_FailingResolver(), "acme") is None

    warnings = _warnings(caplog)
    assert len(warnings) == 1
    assert "failed (RuntimeError)" in warnings[0].getMessage()
    assert not any("secret-detail" in r.getMessage() for r in caplog.records)
    assert not any(r.exc_info for r in caplog.records)


async def test_an_unresolvable_subdomain_still_starts_the_bot_for_discovery(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An unknown subdomain no longer takes every tenant's bot down (D-HS-1-1).

    Before the fix the resolver's exception reached the lifespan's outer
    ``except`` and ``start_bot`` was never called — so no bot started for
    any tenant. The sentinel records its calls and is asserted after the
    lifespan has exited, because the lifespan swallows bot exceptions and a
    raising sentinel would pass vacuously.
    """
    # Override the package's autouse ``_telegram_bot_disabled`` for this test.
    monkeypatch.setenv("TELEGRAM_BOT_ENABLED", "true")
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "tok")
    monkeypatch.setenv("SHIRLEY_BOT_TENANT_SUBDOMAIN", "nope")
    # The bot settings require a database URL when enabled; never connected.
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

    settings = WebSettings(
        web_host="127.0.0.1",
        web_port=8000,
        session_cookie_name="portfoliflow_session",
        database_url=None,
        database_url_superuser=_DUMMY_SUPERUSER_URL,
        tick_scheduler_enabled=False,
    )
    app = create_app(settings)
    async with app.router.lifespan_context(app):
        pass

    assert calls == [
        {
            "tenant_id": None,
            "database_url": "",
            "superuser_url": _DUMMY_SUPERUSER_URL,
        }
    ]
