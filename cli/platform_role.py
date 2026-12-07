# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (c) 2025-2026 Sönke Pinkernelle

"""``portfoliflow create-platform-role`` — the platform database role (ADR-0143).

Creates the role ``portfoliflow_platform``, or brings an existing one to
the state of ADR-0143 clause 1: ``LOGIN`` and ``BYPASSRLS``; explicitly
``NOSUPERUSER``, ``NOCREATEDB``, ``NOCREATEROLE`` and ``NOREPLICATION``;
member of the application role (``APP_DB_ROLE``) with the inherit and the
set option and without the admin option; and the given password. The web
process builds its privileged engine from this role through
``DATABASE_URL_PLATFORM`` (``web/settings.py``).

The command is idempotent: a re-run aligns the role and sets the password
again. It runs on the superuser connection (:func:`cli._db.superuser_engine`)
in one transaction, then reads the role's state back from ``pg_roles`` and
``pg_auth_members`` and prints it.

The password comes from standard input (``--password-stdin``, one line) or
from ``PLATFORM_DB_PASSWORD``; there is no option that takes it on the
command line. It is never printed or logged. ``CREATE ROLE … PASSWORD``
takes no bind parameter, so the password, the role name and the
application role's name travel as bind parameters into three
transaction-local settings, and one constant ``DO`` block reads them and
quotes them server-side with ``format()``. No name and no password is ever
interpolated into SQL in Python.

Exit codes mirror ``create-super-admin``: ``2`` for a configuration or
usage error (no or an unusable password, ``DATABASE_URL_SUPERUSER``
unset), ``3`` for a database or PortfoliFLOW error.
"""

from __future__ import annotations

import asyncio
import logging
import os
import sys
from dataclasses import dataclass

import typer
from sqlalchemy import text
from sqlalchemy.engine import URL
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncConnection

from cli._db import superuser_engine
from core.config import get_config
from core.exceptions import ConfigurationError, PortfoliFlowError
from core.logging_setup import configure_logging

PLATFORM_ROLE = "portfoliflow_platform"
PASSWORD_ENV = "PLATFORM_DB_PASSWORD"

_LOG = logging.getLogger("portfoliflow.cli")

# The constant statement of ADR-0143 clause 5. It reads its three inputs from
# transaction-local settings and quotes them server-side (%I, %L), so no
# value is ever part of this text. Run through ``exec_driver_sql`` so
# SQLAlchemy never scans it for ``:name`` parameters. The three ``EXECUTE``
# statements run in an inner block whose handler re-raises with the message
# and the SQLSTATE only. A failed statement's text carries the password
# literal, which PostgreSQL would otherwise report in the error's CONTEXT and
# write to the server log.
_ENSURE_PLATFORM_ROLE_SQL = """
DO $platform$
DECLARE
    v_role text := current_setting('app.platform_role_name');
    v_app  text := current_setting('app.platform_role_app_role');
    v_pw   text := current_setting('app.platform_role_password');
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = v_app) THEN
        RAISE EXCEPTION 'application role % does not exist', v_app;
    END IF;
    BEGIN
        IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = v_role) THEN
            EXECUTE format(
                'ALTER ROLE %I WITH LOGIN BYPASSRLS NOSUPERUSER NOCREATEDB '
                'NOCREATEROLE NOREPLICATION PASSWORD %L', v_role, v_pw);
        ELSE
            EXECUTE format(
                'CREATE ROLE %I WITH LOGIN BYPASSRLS NOSUPERUSER NOCREATEDB '
                'NOCREATEROLE NOREPLICATION PASSWORD %L', v_role, v_pw);
        END IF;
        EXECUTE format(
            'GRANT %I TO %I WITH ADMIN FALSE, INHERIT TRUE, SET TRUE', v_app, v_role);
    EXCEPTION WHEN OTHERS THEN
        -- The failed statement's text carries the password literal and
        -- would travel in the error's CONTEXT and into the server log.
        -- Re-raise with the message and the SQLSTATE only.
        RAISE EXCEPTION 'platform role statement failed: %', SQLERRM
            USING ERRCODE = SQLSTATE;
    END;
END
$platform$;
"""

# The read-back. PostgreSQL 16 keeps one pg_auth_members row per grantor, so
# the options are aggregated: any row granting admin counts as admin.
_STATE_SQL = text(
    "SELECT r.rolcanlogin, r.rolbypassrls, r.rolsuper, r.rolcreatedb, "
    "r.rolcreaterole, r.rolreplication, "
    "coalesce(bool_or(m.inherit_option), false) AS member_inherit, "
    "coalesce(bool_or(m.set_option), false) AS member_set, "
    "coalesce(bool_or(m.admin_option), false) AS member_admin, "
    "(SELECT count(*) FROM pg_class c WHERE c.relowner = r.oid) AS owned_objects "
    "FROM pg_roles r "
    "LEFT JOIN pg_auth_members m ON m.member = r.oid "
    "AND m.roleid = (SELECT a.oid FROM pg_roles a WHERE a.rolname = :app_role) "
    "WHERE r.rolname = :role_name "
    "GROUP BY r.oid, r.rolcanlogin, r.rolbypassrls, r.rolsuper, r.rolcreatedb, "
    "r.rolcreaterole, r.rolreplication"
)

_ROLE_EXISTS_SQL = text("SELECT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = :role_name)")


class PlatformRoleError(PortfoliFlowError):
    """The platform role could not be read back after it was ensured."""


@dataclass(frozen=True)
class PlatformRoleState:
    """The platform role as ``pg_roles`` and ``pg_auth_members`` report it.

    Attributes:
        role_name: The role's name.
        created: ``True`` when this run created the role, ``False`` when it
            existed and was aligned.
        can_login: ``rolcanlogin``.
        bypass_rls: ``rolbypassrls``.
        is_superuser: ``rolsuper``.
        can_create_db: ``rolcreatedb``.
        can_create_role: ``rolcreaterole``.
        replication: ``rolreplication``.
        app_role: The application role the membership is in.
        member_inherit: The membership carries the inherit option.
        member_set: The membership carries the set option.
        member_admin: The membership carries the admin option.
        owned_objects: Relations in ``pg_class`` owned by the role; expected 0.
    """

    role_name: str
    created: bool
    can_login: bool
    bypass_rls: bool
    is_superuser: bool
    can_create_db: bool
    can_create_role: bool
    replication: bool
    app_role: str
    member_inherit: bool
    member_set: bool
    member_admin: bool
    owned_objects: int

    def deviations(self) -> list[str]:
        """Return how the state departs from ADR-0143 clause 1.

        Returns:
            One short phrase per departure; empty when the role matches.
        """
        expected = (
            ("LOGIN", self.can_login, True),
            ("BYPASSRLS", self.bypass_rls, True),
            ("SUPERUSER", self.is_superuser, False),
            ("CREATEDB", self.can_create_db, False),
            ("CREATEROLE", self.can_create_role, False),
            ("REPLICATION", self.replication, False),
            ("membership INHERIT", self.member_inherit, True),
            ("membership SET", self.member_set, True),
            ("membership ADMIN", self.member_admin, False),
        )
        found = [
            f"{name} is {'on' if actual else 'off'}, expected {'on' if want else 'off'}"
            for name, actual, want in expected
            if actual is not want
        ]
        if self.owned_objects:
            found.append(f"owns {self.owned_objects} relation(s), expected none")
        return found


async def ensure_platform_role(
    conn: AsyncConnection,
    *,
    password: str,
    role_name: str = PLATFORM_ROLE,
    app_role: str | None = None,
) -> PlatformRoleState:
    """Create the platform role or align it with ADR-0143 clause 1.

    Runs inside the caller's transaction: the three settings are
    transaction-local, and the password setting is blanked again before the
    function returns.

    Args:
        conn: A connection on the superuser engine, inside a transaction.
        password: The role's password. Never logged.
        role_name: The role to ensure; tests pass a scratch name, the
            command always the default.
        app_role: The application role to grant membership in; ``None``
            means ``get_config().APP_DB_ROLE``.

    Returns:
        The role's state as read back after the statement.

    Raises:
        PlatformRoleError: The role is not in ``pg_roles`` afterwards.
        sqlalchemy.exc.SQLAlchemyError: The statement failed, e.g. because
            the application role does not exist.
    """
    resolved_app_role = app_role if app_role is not None else get_config().APP_DB_ROLE
    existed = bool((await conn.execute(_ROLE_EXISTS_SQL, {"role_name": role_name})).scalar_one())
    await conn.execute(
        text("SELECT set_config('app.platform_role_name', :v, true)"), {"v": role_name}
    )
    await conn.execute(
        text("SELECT set_config('app.platform_role_app_role', :v, true)"),
        {"v": resolved_app_role},
    )
    await conn.execute(
        text("SELECT set_config('app.platform_role_password', :v, true)"), {"v": password}
    )
    await conn.exec_driver_sql(_ENSURE_PLATFORM_ROLE_SQL)
    await conn.execute(text("SELECT set_config('app.platform_role_password', '', true)"))

    row = (
        await conn.execute(_STATE_SQL, {"role_name": role_name, "app_role": resolved_app_role})
    ).one_or_none()
    if row is None:
        raise PlatformRoleError(f"Role {role_name!r} is not in pg_roles after it was ensured.")
    return PlatformRoleState(
        role_name=role_name,
        created=not existed,
        can_login=bool(row.rolcanlogin),
        bypass_rls=bool(row.rolbypassrls),
        is_superuser=bool(row.rolsuper),
        can_create_db=bool(row.rolcreatedb),
        can_create_role=bool(row.rolcreaterole),
        replication=bool(row.rolreplication),
        app_role=resolved_app_role,
        member_inherit=bool(row.member_inherit),
        member_set=bool(row.member_set),
        member_admin=bool(row.member_admin),
        owned_objects=int(row.owned_objects),
    )


def _read_password(password_stdin: bool) -> str:
    """Return the password from standard input or ``PLATFORM_DB_PASSWORD``.

    Raises:
        ConfigurationError: No password, a blank one, or one containing a
            line break or a NUL character. The message never quotes it.
    """
    password = sys.stdin.readline().rstrip("\n") if password_stdin else os.getenv(PASSWORD_ENV, "")
    if not password.strip():
        raise ConfigurationError(
            f"create-platform-role: --password-stdin or {PASSWORD_ENV} required "
            "(a blank password is refused)"
        )
    if any(ch in password for ch in ("\n", "\r", "\x00")):
        raise ConfigurationError(
            "create-platform-role: the password must not contain a line break or a NUL"
        )
    return password


def _platform_url_hint(url: URL) -> str:
    """Return the ``DATABASE_URL_PLATFORM`` line, the password a placeholder."""
    host = url.host or "localhost"
    port = url.port or 5432
    database = url.database or ""
    return (
        f"Set DATABASE_URL_PLATFORM=postgresql+asyncpg://{PLATFORM_ROLE}:<password>"
        f"@{host}:{port}/{database} in the web process's environment."
    )


def _report(state: PlatformRoleState, url: URL) -> None:
    """Print the role's state, a WARNING on any departure, and the URL hint."""

    def _flag(value: bool, name: str) -> str:
        return name if value else f"NO{name}"

    verb = "created" if state.created else "already existed; aligned"
    typer.echo(f"Role {state.role_name}: {verb}.")
    typer.echo(
        "Attributes: "
        + " ".join(
            (
                _flag(state.can_login, "LOGIN"),
                _flag(state.bypass_rls, "BYPASSRLS"),
                _flag(state.is_superuser, "SUPERUSER"),
                _flag(state.can_create_db, "CREATEDB"),
                _flag(state.can_create_role, "CREATEROLE"),
                _flag(state.replication, "REPLICATION"),
            )
        )
    )
    typer.echo(
        f"Membership in {state.app_role}: "
        f"inherit={str(state.member_inherit).lower()} "
        f"set={str(state.member_set).lower()} "
        f"admin={str(state.member_admin).lower()}"
    )
    deviations = state.deviations()
    if deviations:
        typer.echo(
            "WARNING: the role differs from ADR-0143 clause 1: " + "; ".join(deviations) + "."
        )
    typer.echo(_platform_url_hint(url))


def _redacted(message: str, password: str) -> str:
    """Return *message* with every occurrence of *password* masked."""
    return message.replace(password, "***") if password else message


async def _run(password: str) -> None:
    engine = superuser_engine()
    try:
        async with engine.begin() as conn:
            state = await ensure_platform_role(conn, password=password)
        _report(state, engine.url)
    finally:
        await engine.dispose()


def create_platform_role_command(
    password_stdin: bool = typer.Option(
        False,
        "--password-stdin",
        help=f"Read the role's password from one line of standard input "
        f"(else from {PASSWORD_ENV}).",
    ),
) -> None:
    """Create the platform database role or align it with ADR-0143."""
    configure_logging()
    password = ""
    try:
        password = _read_password(password_stdin)
        asyncio.run(_run(password))
    except ConfigurationError as exc:
        _LOG.error("create-platform-role: %s", _redacted(exc.message, password))
        raise typer.Exit(code=2) from exc
    except PortfoliFlowError as exc:
        _LOG.error("create-platform-role: %s", _redacted(exc.message, password))
        raise typer.Exit(code=3) from exc
    except (SQLAlchemyError, OSError) as exc:
        # A DBAPIError's text quotes the statement and its parameters, and
        # one parameter is the password: log the driver's message only,
        # masked once more for good measure.
        detail = str(getattr(exc, "orig", None) or exc).splitlines()[0:1]
        _LOG.error(
            "create-platform-role: database error (%s): %s",
            type(exc).__name__,
            _redacted(detail[0] if detail else "", password),
        )
        raise typer.Exit(code=3) from exc
