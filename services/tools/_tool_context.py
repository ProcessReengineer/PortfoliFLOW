# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (c) 2025-2026 Sönke Pinkernelle

"""Tool-execution context — the per-turn tenant + database-URL seam.

The Postgres-native AI tools (``services/tools/investment_tools.py``)
read through the repository layer, which needs two things the
:class:`~services.tool_registry.ToolRegistry` dispatch path does not
carry: the request's tenant identity and a way to reach the database.
``execute_tool`` passes only the arguments the LLM put in the tool
call; the tool functions are plain ``Callable[..., str]`` with no
access to the FastAPI request.

This module is that missing channel, in its minimal form. The consumer
that drives a turn (the chat route, the call job, the Telegram bot) hands
a :class:`ToolExecutionContext` to
:meth:`~services.ai_service_core.AIServiceCore.stream_response`; the core
carries it in the turn's :class:`~services.turn_state.TurnState`, and the
Postgres-native tools read it from the state bound during their dispatch.

Why the context carries a URL string, not an ``AsyncEngine``
------------------------------------------------------------
The context carries the **database connection URL** — a plain,
immutable string — not a live
:class:`~sqlalchemy.ext.asyncio.AsyncEngine`. A SQLAlchemy
``AsyncEngine`` backed by asyncpg holds a connection pool, and every
asyncpg connection is bound to the event loop it was created on. The
tools run their async workflows on a *fresh* event loop on a daemon
thread (via
:func:`services.tools._async_bridge.run_async_in_fresh_loop`), so the
application engine — created on the uvicorn loop and reachable as
``request.app.state.engine`` — must not be handed in: pulling a
connection from its pool on the fresh loop raises ``RuntimeError: ...
got Future ... attached to a different loop``.

The fix is to carry the URL across the thread boundary and have each
tool workflow construct its own short-lived engine *inside* the fresh
loop, then dispose it. An immutable string crosses a loop boundary
safely; a live engine does not. This is the same hazard class as the
``httpx.AsyncClient`` loop-binding note in
:meth:`services.ai_service_core.AIServiceCore.__init__`, and the same
per-job-engine pattern as :func:`web.main._read_schema_revision`. See
ADR-0047 (amended) for the decision record.

Why the state is per turn
-------------------------
This module holds no per-turn state of its own. The tool-execution
context and the data cache below belong to the turn: they are fields
of its :class:`~services.turn_state.TurnState`, which the core creates
for each turn and binds through a :mod:`contextvars` variable only for
the duration of a tool dispatch (ADR-0144 §5). Two concurrent turns
therefore never see each other's tenant or data handles, and the
``contextvars`` migration trigger of ADR-0047 is discharged for
concurrent turns. With nothing bound — outside a turn — a context read
returns ``None`` and a handle lookup misses (ADR-0144 §6).

:func:`set_tool_context`, :func:`clear_tool_context` and
:func:`clear_tool_data` survive as synchronous wrappers for callers
outside the core, such as the test suites; the core calls none of them.

The turn-scoped data cache
--------------------------
:func:`store_tool_data` / :func:`get_tool_data` / :func:`clear_tool_data`
back a second piece of per-turn server-side state: a small cache of
the structured-data envelopes ``get_investment_data`` produces, keyed
by an opaque handle. It exists so structured chart data never travels
*through the model*. A tool call's arguments are model-generated
output, so passing a multi-hundred-row envelope as a ``render_chart``
argument would force the model to read every row as input tokens and
then re-emit every row token-by-token as output — slow, expensive, and
corruption-prone. Instead ``get_investment_data`` stores the envelope
here and returns the model only a handle plus a compact summary;
``render_chart`` looks the rows back up by handle. This is
``generate_chart``'s ``datastore_key`` principle adapted to Postgres
data — the model
decides *which* data and *how* to chart it, but never transports the
data. See ADR-0048 (amended).

The cache shares the per-turn lifetime of the tool-execution context:
both are fields of the turn's :class:`~services.turn_state.TurnState`,
so the cache starts empty with each turn and ends with it. Nothing
clears it, and no envelope of one turn is visible to another.

The single multi-tenant seam
----------------------------
:func:`resolve_tenant_id` is the per-turn tenant accessor.
Multi-tenant activation (ADR-0063) makes it read from the
:class:`ToolExecutionContext` populated by the chat route from the
authenticated session's ``tenant_id``. An unset context is a
programming error and raises :class:`ToolContextNotSetError` so a
caller that never set a context produces a clear
diagnostic instead of leaking onto the primary tenant.

Since ADR-0132 the context carries a second, optional axis: the
``user_id`` of the turn's authenticated person. It exists because a
tool that resolves its own LLM credential per call — the web research
tool is the first — must be able to consult the *user* scope of the
credential chain, which the tenant alone cannot express. It is
``None`` whenever no person is bound to the turn, and it never widens
what a query can read: tenant isolation binds on ``tenant_id`` alone.

Layering: this module sits under ``services/`` (ADR-0038 — no PyQt6),
imports only the stdlib, :mod:`core.exceptions` and
:mod:`services.turn_state`, and must not import from ``web/`` — the
chat route imports *from* here, not the other way round. See ADR-0047
and ADR-0063 §3.
"""

from __future__ import annotations

import secrets
from dataclasses import dataclass
from uuid import UUID

from core.exceptions import PortfoliFlowError
from services.turn_state import current_turn_state, ensure_turn_state


class ToolContextNotSetError(PortfoliFlowError):
    """The Postgres-native tools were invoked outside a chat turn.

    Per ADR-0063 §3 there is no fallback tenant — the chat route
    must populate the :class:`ToolExecutionContext` (with the
    authenticated session's ``tenant_id``) before driving
    :meth:`AIServiceCore.stream_response`. Reaching this exception
    means a code path called a Postgres-native tool without going
    through a chat turn.
    """


@dataclass(frozen=True)
class ToolExecutionContext:
    """Per-turn context the Postgres-native tools read.

    Attributes:
        tenant_id: The tenant the turn's tool reads are scoped to.
            Passed to :func:`core.repositories.tenant_context` so RLS
            evaluates against it.
        database_url: The asyncpg connection URL. The tools construct
            a short-lived ``AsyncEngine`` from this *inside their own
            event loop* — see the module docstring for why the engine
            object itself must not be carried here. Never empty — the
            chat route does not construct a context when the database
            URL is unconfigured (see ADR-0047 §Decision).
        user_id: The authenticated user of the turn — the session's
            user on the web chat surface, the paired user in a
            Telegram chat, and ``None`` when no person is bound to the
            turn. Carried so a tool that resolves credentials per call
            can consult the **user** scope of the chain (ADR-0112 §1);
            it also reaches ``app.user_id`` for the audit trigger via
            :func:`services.tools._tool_session.tool_session`. Nothing
            else reads it, and it plays no part in RLS. ADR-0132.
    """

    tenant_id: UUID
    database_url: str
    user_id: UUID | None = None


def set_tool_context(ctx: ToolExecutionContext) -> None:
    """Store a tool-execution context on the turn state bound in the calling context.

    A synchronous wrapper for callers outside the core, such as the
    test suites: it takes the state bound in the calling context, or
    binds a new one (with no open turn). The core does not call it —
    it carries the context in the turn's state (ADR-0144 §5). It must
    not be called from inside an async generator.

    Args:
        ctx: The context to store.
    """
    ensure_turn_state().tool_context = ctx


def get_tool_context() -> ToolExecutionContext | None:
    """Return the current tool-execution context, or ``None`` if unset.

    The Postgres-native tools call this first; a ``None`` return is the
    graceful-degradation signal (no context is set when the web chat
    route runs without ``DATABASE_URL`` or a Telegram dispatcher has no
    tenant or database URL, so the tools explain that the data is
    unavailable rather than raising).

    Returns:
        The context of the turn state bound in the calling context, or
        ``None`` when nothing is bound or the bound state carries none.
    """
    state = current_turn_state()
    return state.tool_context if state is not None else None


def clear_tool_context() -> None:
    """Reset the tool-execution context of the bound turn state to ``None``.

    A synchronous wrapper for callers outside the core, such as the
    test suites: it acts on the state bound in the calling context, if
    there is one, and never binds. The core does not call it — a
    turn's context ends with the turn (ADR-0144 §5).
    """
    state = current_turn_state()
    if state is not None:
        state.tool_context = None


def resolve_tenant_id() -> UUID:
    """Resolve the tenant id for the current chat turn.

    Per ADR-0063 §3 this reads directly from the
    :class:`ToolExecutionContext` the chat route populates with the
    authenticated session's ``tenant_id``.

    Returns:
        The active tenant id for the current chat turn.

    Raises:
        ToolContextNotSetError: No turn has set a context. This is
            a programming error — every Postgres-native tool call
            must run inside a chat turn whose route populates the
            context.
    """
    ctx = get_tool_context()
    if ctx is None:
        raise ToolContextNotSetError(
            "Tool context is not set — a Postgres-native tool was "
            "invoked outside a tenant-scoped chat turn."
        )
    return ctx.tenant_id


# ---------------------------------------------------------------------------
# The turn-scoped data cache
# ---------------------------------------------------------------------------

# Defensive cap on how many envelopes the cache holds at once. A single
# turn realistically calls ``get_investment_data`` a handful of times;
# this limit is a guard, not a feature — it stops a pathological tool
# loop from growing the cache without bound. Past the cap the oldest
# entry is evicted first (the ``OrderedDict`` preserves insertion
# order). See the module docstring "The turn-scoped data cache".
_DATA_CACHE_LIMIT = 32


def store_tool_data(envelope: dict) -> str:
    """Store a structured-data envelope and return an opaque handle.

    The handle pattern keeps structured chart data out of the model's
    token stream: ``get_investment_data`` stores the rows here and
    hands the model only the handle, and ``render_chart`` resolves the
    rows back by handle. The model decides *which* data and *how* to
    chart it, but never transports the data itself. See the module
    docstring "The turn-scoped data cache" and ADR-0048 (amended).

    The envelope goes into the cache of the turn state bound in the
    calling context. Inside a tool dispatch that is the turn's state;
    a synchronous caller outside the core with nothing bound gets a new
    state bound (with no open turn).

    Args:
        envelope: The structured-data envelope to cache, verbatim.

    Returns:
        A freshly generated, short, opaque handle the caller surfaces
        to the model; ``render_chart`` later resolves it via
        :func:`get_tool_data`.
    """
    cache = ensure_turn_state().data_cache
    handle = secrets.token_hex(6)
    cache[handle] = envelope
    while len(cache) > _DATA_CACHE_LIMIT:
        cache.popitem(last=False)
    return handle


def get_tool_data(handle: str) -> dict | None:
    """Return the cached envelope for ``handle``, or ``None`` if absent.

    A ``None`` return is the stale-or-wrong-handle signal —
    ``render_chart`` turns it into a clear explanatory string rather
    than raising.

    Args:
        handle: The handle :func:`store_tool_data` returned.

    Returns:
        The cached envelope, or ``None`` when no entry matches (a
        stale handle, a handle from a previous turn, an evicted entry,
        or a typo) or nothing is bound.
    """
    state = current_turn_state()
    if state is None:
        return None
    return state.data_cache.get(handle)


def clear_tool_data() -> None:
    """Empty the data cache of the bound turn state.

    A synchronous wrapper for callers outside the core, such as the
    test suites: it acts on the state bound in the calling context, if
    there is one, and never binds. The core does not call it — a
    turn's cache ends with the turn (ADR-0144 §5).
    """
    state = current_turn_state()
    if state is not None:
        state.data_cache.clear()
