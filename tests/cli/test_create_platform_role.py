# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (c) 2025-2026 Sönke Pinkernelle

"""``portfoliflow create-platform-role`` (ADR-0143 clause 5, D-HS-2-14).

Database-backed, against the test container, whose ``db/init`` already
created ``portfoliflow_platform`` with the password of the configured
platform URL. Every test that changes the real role restores it in a
``finally`` block through :func:`cli.platform_role.ensure_platform_role`
itself, with that password, and proves the restore with a login.

* C-1 — ``ensure_platform_role`` on a scratch role name, twice: created,
  then aligned; clause 1 holds both times. The scratch role is dropped.
* C-1b — a ``CREATE ROLE`` the server refuses (a reserved ``pg_`` name):
  the error carries the SQLSTATE and the block's own message, and the
  password appears nowhere in it (P-HS-2b2).
* C-2 — the real role degraded (``NOBYPASSRLS``, membership revoked), then
  ensured with a hostile password, which logs in.
* C-3 — the command through typer's ``CliRunner``: no password and a blank
  one exit 2, ``--password-stdin`` exits 0, and the password appears in no
  output and no log record.

Models: ``tests/cli/test_vault.py`` (a CLI command driven by ``CliRunner``
from a synchronous test, the database reached through ``asyncio.run``) and
``cli/create_super_admin.py``'s password and exit-code shape.
"""

from __future__ import annotations

import asyncio
import logging
import os
from collections.abc import Iterator
from pathlib import Path
from uuid import uuid4

import pytest
from sqlalchemy import NullPool, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine
from typer.testing import CliRunner

from cli import app
from cli.platform_role import PLATFORM_ROLE, PlatformRoleState, ensure_platform_role
from tests._db_fixtures import platform_engine, superuser_engine  # noqa: F401 — fixtures
from tests._test_database import platform_test_database_url

_REPO_ROOT = Path(__file__).resolve().parents[2]

# Quotes, a backslash, dollar forms, format directives, a psql-style
# variable and a statement terminator — everything that would break, or
# inject into, an interpolated statement.
_HOSTILE_PASSWORD = "p'w\"\\$2 %s %L :pw ${HOME} `id`;DROP ROLE x;--"

# The password of C-1b. A fixed value, so that a gate can look for it in the
# test container's server log; it must appear there no more than in the error.
_PROBE_PASSWORD = "probe-hs2b2-7f3a9c41d2"
_RESERVED_ROLE = "pg_reserved_probe"
_RESERVED_NAME = "42939"

runner = CliRunner()


def _platform_url() -> str:
    url = platform_test_database_url(_REPO_ROOT)
    if not url:
        pytest.skip("No platform-role URL is configured (TEST_DATABASE_URL_PLATFORM).")
    return url


def _configured_password() -> str:
    password = make_url(_platform_url()).password
    assert password, "The platform-role test URL carries no password."
    return password


def _sqlstate(exc: DBAPIError) -> str | None:
    """The SQLSTATE of a driver error, wherever the adapter keeps it."""
    orig = exc.orig
    return getattr(orig, "sqlstate", None) or getattr(
        getattr(orig, "__cause__", None), "sqlstate", None
    )


def _assert_clause_1(state: PlatformRoleState) -> None:
    assert (
        state.can_login,
        state.bypass_rls,
        state.is_superuser,
        state.can_create_db,
        state.can_create_role,
        state.replication,
    ) == (True, True, False, False, False, False)
    assert (state.member_inherit, state.member_set, state.member_admin) == (True, True, False)
    assert state.owned_objects == 0
    assert state.deviations() == []


async def _ensure(engine: AsyncEngine, **kwargs: object) -> PlatformRoleState:
    async with engine.begin() as conn:
        return await ensure_platform_role(conn, **kwargs)  # type: ignore[arg-type]


async def _login(url: str, password: str) -> str:
    """Log in as the platform role with *password*; return ``current_user``."""
    target = make_url(url).set(password=password).render_as_string(hide_password=False)
    engine = create_async_engine(target, future=True, poolclass=NullPool)
    try:
        async with engine.connect() as conn:
            return (await conn.execute(text("SELECT current_user"))).scalar_one()
    finally:
        await engine.dispose()


# ---------------------------------------------------------------------------
# C-1 — create, then align, on a scratch role
# ---------------------------------------------------------------------------


async def test_c1_ensure_creates_then_aligns_a_scratch_role(
    superuser_engine: AsyncEngine,
) -> None:
    scratch = f"pf_platform_scratch_{uuid4().hex[:12]}"
    try:
        first = await _ensure(superuser_engine, password="scratch-one", role_name=scratch)
        second = await _ensure(superuser_engine, password="scratch-two", role_name=scratch)

        assert (first.role_name, first.created) == (scratch, True)
        assert (second.role_name, second.created) == (scratch, False)
        _assert_clause_1(first)
        _assert_clause_1(second)
    finally:
        async with superuser_engine.begin() as conn:
            # The name is generated above from a UUID; nothing external reaches it.
            await conn.execute(text(f'DROP ROLE IF EXISTS "{scratch}"'))
    async with superuser_engine.connect() as conn:
        left = (
            await conn.execute(
                text("SELECT count(*) FROM pg_roles WHERE rolname = :r"), {"r": scratch}
            )
        ).scalar_one()
    assert left == 0


# ---------------------------------------------------------------------------
# C-1b — a failed statement does not carry the password
# ---------------------------------------------------------------------------


async def test_c1b_failed_role_statement_does_not_leak_the_password(
    superuser_engine: AsyncEngine,
) -> None:
    with pytest.raises(DBAPIError) as refused:
        await _ensure(superuser_engine, password=_PROBE_PASSWORD, role_name=_RESERVED_ROLE)

    exc = refused.value
    assert _sqlstate(exc) == _RESERVED_NAME
    cause = getattr(exc.orig, "__cause__", None)
    texts = [str(exc), str(exc.orig), str(cause)]
    for message in texts:
        assert "platform role statement failed" in message
        assert _PROBE_PASSWORD not in message
    # asyncpg keeps the server's CONTEXT in a field of its own, which str()
    # does not show; the unwrapped block leaked the password there.
    as_dict = getattr(cause, "as_dict", None)
    raw = as_dict() if callable(as_dict) else None
    fields = raw if isinstance(raw, dict) else {}
    assert fields, "the driver error exposes no server fields to check"
    assert not [key for key, value in fields.items() if _PROBE_PASSWORD in str(value)]
    async with superuser_engine.connect() as conn:
        left = (
            await conn.execute(
                text("SELECT count(*) FROM pg_roles WHERE rolname = :r"), {"r": _RESERVED_ROLE}
            )
        ).scalar_one()
    assert left == 0


# ---------------------------------------------------------------------------
# C-2 — align the degraded real role, hostile password
# ---------------------------------------------------------------------------


async def test_c2_ensure_aligns_the_degraded_role_with_a_hostile_password(
    superuser_engine: AsyncEngine,
    platform_engine: AsyncEngine,
) -> None:
    url = _platform_url()
    restore = _configured_password()
    try:
        async with superuser_engine.begin() as conn:
            await conn.execute(text("ALTER ROLE portfoliflow_platform NOBYPASSRLS"))
            await conn.execute(text("REVOKE portfoliflow_app FROM portfoliflow_platform"))
        async with superuser_engine.connect() as conn:
            degraded = (
                await conn.execute(
                    text("SELECT rolbypassrls FROM pg_roles WHERE rolname = :r"),
                    {"r": PLATFORM_ROLE},
                )
            ).scalar_one()
        assert degraded is False

        state = await _ensure(superuser_engine, password=_HOSTILE_PASSWORD)

        assert state.created is False
        _assert_clause_1(state)
        assert await _login(url, _HOSTILE_PASSWORD) == PLATFORM_ROLE
    finally:
        _assert_clause_1(await _ensure(superuser_engine, password=restore))
    async with platform_engine.connect() as conn:
        assert (await conn.execute(text("SELECT current_user"))).scalar_one() == PLATFORM_ROLE


# ---------------------------------------------------------------------------
# C-3 — the command
# ---------------------------------------------------------------------------


@pytest.fixture
def _restored_platform_role() -> Iterator[None]:
    """Run the test, then put the configured password back and prove it."""
    url = _platform_url()
    restore = _configured_password()
    try:
        yield
    finally:

        async def _restore() -> str:
            engine = create_async_engine(
                os.environ["DATABASE_URL_SUPERUSER"], future=True, poolclass=NullPool
            )
            try:
                _assert_clause_1(await _ensure(engine, password=restore))
            finally:
                await engine.dispose()
            return await _login(url, restore)

        assert asyncio.run(_restore()) == PLATFORM_ROLE


def _all_output(result, caplog: pytest.LogCaptureFixture) -> str:
    parts = [result.output, caplog.text]
    stderr = getattr(result, "stderr", None) if result.stderr_bytes is not None else None
    if stderr:
        parts.append(stderr)
    return "\n".join(parts)


def test_c3_command_refuses_without_a_password(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setenv("PLATFORM_DB_PASSWORD", "")
    with caplog.at_level(logging.DEBUG):
        result = runner.invoke(app, ["create-platform-role"])

    assert result.exit_code == 2, result.output


def test_c3_command_refuses_a_blank_password(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    blank = "  \t  "
    monkeypatch.setenv("PLATFORM_DB_PASSWORD", blank)
    with caplog.at_level(logging.DEBUG):
        result = runner.invoke(app, ["create-platform-role"])

    assert result.exit_code == 2, result.output
    stdin_result = runner.invoke(app, ["create-platform-role", "--password-stdin"], input="\n")
    assert stdin_result.exit_code == 2, stdin_result.output


def test_c3_command_with_password_stdin_succeeds_and_never_echoes_it(
    _restored_platform_role: None,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    password = f"stdin-{uuid4().hex}-secret"
    # The environment must not be what answers: a different value there.
    monkeypatch.setenv("PLATFORM_DB_PASSWORD", "not-the-one-used")
    with caplog.at_level(logging.DEBUG):
        result = runner.invoke(
            app, ["create-platform-role", "--password-stdin"], input=f"{password}\n"
        )

    assert result.exit_code == 0, result.output
    output = _all_output(result, caplog)
    assert password not in output
    assert "not-the-one-used" not in output
    assert "LOGIN BYPASSRLS NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION" in result.output
    assert "inherit=true set=true admin=false" in result.output
    assert "WARNING" not in result.output
    assert (
        "Set DATABASE_URL_PLATFORM=postgresql+asyncpg://portfoliflow_platform:<password>@"
        in result.output
    )
    assert asyncio.run(_login(_platform_url(), password)) == PLATFORM_ROLE
