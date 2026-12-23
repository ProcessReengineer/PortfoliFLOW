# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (c) 2025-2026 Sönke Pinkernelle

"""Session storage for the local auth backend.

Implements the Phase-2 session model from ADR-0036 §1: server-side
sessions persisted in Postgres, identified by a 256-bit random session
token. The token travels in the cookie and nowhere else: the table holds
its SHA-256 in ``session_token_hash`` (ADR-0150), so a read of the table
or of a dump yields no usable session. :func:`hash_session_token` is the
one place that computes the hash. A second random token bound to the
session, ``csrf_token``, is the value the CSRF dependency compares
against on every mutating request; it is stored as it is, because it is
useless without the session token.

Sessions have two timeouts:

- :data:`IDLE_TIMEOUT` — the session expires when ``last_seen_at`` is
  older than the idle window. ``last_seen_at`` is bumped, at most once per
  :data:`TOUCH_THROTTLE_SECONDS`, by the session dependency of every
  request a person makes (``web.auth.require_session``, ADR-0148 §1); the
  three background polls do not bump it.
- :data:`ABSOLUTE_TIMEOUT` — the session expires at ``expires_at``
  regardless of activity. Set to ``created_at + ABSOLUTE_TIMEOUT`` at
  creation time and never extended; rotation requires a fresh login.

Both bounds are enforced inside :meth:`SessionRepository.get_by_token`:
an expired session is treated as absent and the caller's
``require_session`` dependency redirects to the login page.

The repository is tenant-scoped — sessions are written and read inside
a :func:`tenant_context` block, which sets ``app.tenant_id`` on the
connection and lets RLS filter cross-tenant access. The login route
acquires the session-creating context with the just-authenticated
user's tenant id; everything else uses the cookie-derived session
already bound to its tenant via this row.
"""

from __future__ import annotations

import hashlib
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from uuid import UUID

from sqlalchemy import text

from core.repositories.base import BaseRepository
from core.repositories.user_repository import UserDTO

# Per ADR-0036 §1: idle 8 hours, absolute 24 hours.
IDLE_TIMEOUT: timedelta = timedelta(hours=8)
ABSOLUTE_TIMEOUT: timedelta = timedelta(hours=24)

# Per ADR-0065 §1a: collapse the per-request touch write-storm to at
# most one UPDATE per session per window. A 60-second granularity is
# invisible to an 8-hour idle timeout.
TOUCH_THROTTLE_SECONDS: int = 60


@dataclass(frozen=True)
class SessionDTO:
    """Plain data-only view of a ``sessions`` row.

    Returned by every repository method so callers do not depend on
    SQLAlchemy lifecycle. The ``session_token`` is the value placed
    in the user's session cookie. It is the caller's own value and is
    never read back from the row, which holds only its hash (ADR-0150).
    ``csrf_token`` is embedded in forms / sent via the ``X-CSRF-Token``
    header.
    """

    id: UUID
    tenant_id: UUID
    user_id: UUID
    session_token: str
    csrf_token: str
    created_at: datetime
    last_seen_at: datetime
    expires_at: datetime


def _now() -> datetime:
    """Return the current UTC time with timezone info attached."""
    return datetime.now(timezone.utc)


def hash_session_token(session_token: str) -> str:
    """Return the value ``sessions.session_token_hash`` holds for a token.

    The SHA-256 of the token's UTF-8 bytes as 64 lowercase hex digits
    (ADR-0150 §1). No salt and no slow hash: the token is 256 random bits,
    so there is nothing to guess, and a lookup needs the same value on
    every request. Every read and write of the column goes through this
    function.
    """
    return hashlib.sha256(session_token.encode("utf-8")).hexdigest()


class SessionRepository(BaseRepository):
    """CRUD for the ``sessions`` table.

    Sessions live for at most :data:`ABSOLUTE_TIMEOUT` and at most
    :data:`IDLE_TIMEOUT` of inactivity. ``get_by_token`` enforces
    both bounds; expired sessions are returned as ``None`` and
    treated as absent by the caller.

    Construction follows the standard repository pattern: pass a
    tenant-scoped :class:`AsyncSession` (acquired via
    :func:`tenant_context`).
    """

    async def create_session(
        self,
        user: UserDTO,
        ip: str | None,
        ua: str | None,
    ) -> SessionDTO:
        """Create a fresh session for ``user`` and persist it.

        ``session_token`` and ``csrf_token`` are 256-bit random values
        from :func:`secrets.token_urlsafe`. The row receives the hash of
        the session token (ADR-0150); the token itself exists only in the
        returned DTO, from where the login route puts it into the cookie.
        ``expires_at`` is set to ``NOW() + ABSOLUTE_TIMEOUT``; the idle
        bound is enforced independently by :meth:`get_by_token`.
        """
        session_token = secrets.token_urlsafe(32)
        csrf_token = secrets.token_urlsafe(32)

        # ``expires_at`` is computed in Python to avoid asyncpg's
        # type-inference quirk on ``NOW() + interval`` placeholders.
        expires_at = _now() + ABSOLUTE_TIMEOUT
        result = await self._session.execute(
            text(
                """
                INSERT INTO sessions (
                    tenant_id, user_id, session_token_hash, csrf_token,
                    expires_at, ip_address, user_agent
                ) VALUES (
                    :tenant_id, :user_id, :session_token_hash, :csrf_token,
                    :expires_at, :ip, :ua
                )
                RETURNING id, tenant_id, user_id, csrf_token,
                          created_at, last_seen_at, expires_at
                """
            ),
            {
                "tenant_id": str(user.tenant_id),
                "user_id": str(user.id),
                "session_token_hash": hash_session_token(session_token),
                "csrf_token": csrf_token,
                "expires_at": expires_at,
                "ip": ip,
                "ua": ua,
            },
        )
        row = result.mappings().one()
        return _row_to_dto(row, session_token)

    async def get_by_token(self, session_token: str) -> SessionDTO | None:
        """Return the session matching ``session_token`` or ``None``.

        The row is found by the token's hash (ADR-0150); the returned DTO
        carries the token the caller presented.

        Returns ``None`` when:

        - No row matches the token.
        - The row's ``expires_at`` is in the past (absolute timeout).
        - The row's ``last_seen_at`` is older than
          :data:`IDLE_TIMEOUT` (idle timeout).

        The caller treats every ``None`` return as "session absent"
        and redirects to login. The read path simply ignores an expired
        row; the next sign-in of the tenant deletes it
        (:meth:`delete_expired`, ADR-0148 §3).
        """
        result = await self._session.execute(
            text(
                """
                SELECT id, tenant_id, user_id, csrf_token,
                       created_at, last_seen_at, expires_at
                FROM sessions
                WHERE session_token_hash = :session_token_hash
                """
            ),
            {"session_token_hash": hash_session_token(session_token)},
        )
        row = result.mappings().one_or_none()
        if row is None:
            return None

        now = _now()
        if row["expires_at"] <= now:
            return None
        if row["last_seen_at"] + IDLE_TIMEOUT <= now:
            return None
        return _row_to_dto(row, session_token)

    async def touch(self, session_id: UUID) -> None:
        """Bump ``last_seen_at`` to NOW() — the idle-timeout reset.

        Called on every authenticated request by the session
        middleware. The update intentionally does not extend
        ``expires_at`` — the absolute bound is preserved.
        """
        await self._session.execute(
            text("UPDATE sessions SET last_seen_at = NOW() WHERE id = :session_id"),
            {"session_id": str(session_id)},
        )

    async def touch_throttled(
        self, session_id: UUID, window_seconds: int = TOUCH_THROTTLE_SECONDS
    ) -> None:
        """Bump ``last_seen_at`` at most once per ``window_seconds``.

        Per ADR-0065 §1a. A single atomic conditional UPDATE — no
        read-then-write race. On the common path (a session already
        touched within the window) the statement matches zero rows,
        dirties nothing, and acquires no row lock beyond the statement
        itself. This is what removes the latent ``sessions``-row
        contention without changing the idle-timeout's behaviour.

        ``make_interval(secs => :window)`` is used rather than a
        string-interpolated interval so the window is a bound
        parameter (asyncpg-safe), consistent with the rest of the
        repository.
        """
        await self._session.execute(
            text(
                "UPDATE sessions SET last_seen_at = NOW() "
                "WHERE id = :session_id "
                "AND last_seen_at < NOW() - make_interval(secs => :window)"
            ),
            {"session_id": str(session_id), "window": window_seconds},
        )

    async def delete(self, session_id: UUID) -> None:
        """Delete a single session row — used by the logout route."""
        await self._session.execute(
            text("DELETE FROM sessions WHERE id = :session_id"),
            {"session_id": str(session_id)},
        )

    async def delete_expired(self) -> None:
        """Delete the tenant's sessions that can no longer be used.

        Per ADR-0148 §3. A row is dead once its absolute bound has passed
        or it has not been seen for :data:`IDLE_TIMEOUT` — the two
        conditions under which :meth:`get_by_token` and the cookie resolve
        already treat it as absent. Runs inside the caller's
        ``tenant_context``, so row-level security confines the delete to
        that tenant. Called by the login route before it creates the new
        session: rows are only ever created there, so the table cannot
        grow without this running.
        """
        await self._session.execute(
            text(
                "DELETE FROM sessions "
                "WHERE expires_at <= NOW() "
                "OR last_seen_at <= NOW() - make_interval(secs => :idle)"
            ),
            {"idle": int(IDLE_TIMEOUT.total_seconds())},
        )

    async def delete_all_for_user(self, user_id: UUID) -> None:
        """Delete every session belonging to ``user_id``.

        Called on password rotation (per OWASP guidance) and on
        explicit "log out everywhere" requests. The CASCADE on
        ``users(id)`` would also handle the case of user deletion,
        but rotation does not delete the user row.
        """
        await self._session.execute(
            text("DELETE FROM sessions WHERE user_id = :user_id"),
            {"user_id": str(user_id)},
        )


def _row_to_dto(row, session_token: str) -> SessionDTO:  # type: ignore[no-untyped-def]
    return SessionDTO(
        id=row["id"],
        tenant_id=row["tenant_id"],
        user_id=row["user_id"],
        session_token=session_token,
        csrf_token=row["csrf_token"],
        created_at=row["created_at"],
        last_seen_at=row["last_seen_at"],
        expires_at=row["expires_at"],
    )
