# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (c) 2025-2026 Sönke Pinkernelle

"""Health endpoint for the FastAPI variant.

Returns a liveness signal even when the database is unreachable.
Operations workflows depend on ``/health`` never producing a 5xx —
otherwise a brief Postgres outage would mark the web process itself
as unhealthy and trigger restart loops that compound the problem. The
deliberate exception to "always start" is a schema that is behind the
shipped migration head: then the process refuses to start at all
(#099, D-HS-1-4), and no ``/health`` answers.

The start-up schema check (:mod:`services.schema_revision`) runs once
in the app's lifespan and caches its verdict on ``app.state``; routes do
not re-query the database on every request. The payload carries
``schema`` (``ok``, ``ahead`` or ``unknown``), ``schema_revision`` (what
the database records) and ``schema_head`` (what this release ships).
HTTP is always 200; ``status`` is ``ok`` only when ``schema`` is ``ok``
and ``degraded`` otherwise (D-HS-1-7). A running process never reports
``behind`` — it refused to start; the word stays in the vocabulary for
the CLI.

The response also carries the built-in tick scheduler's health
(ADR-0117 §5) — read from in-process state, so it costs no query and
survives the database being down exactly as the rest of the endpoint
does. Its ``consecutive_failures`` is how a database that went away
after start becomes visible without a query: every tick then fails, the
count rises, and the hosted monitor alerts on it. ``status`` stays the
schema verdict alone (D-HS-1-7). ``readings_in_flight`` is the number of Reading Desk runs whose
worker is not done (D-HS-4-5), likewise read from process memory, so an
operator can look before a stop; it never changes ``status``.
"""

from __future__ import annotations

from fastapi import APIRouter, Request

from web.routes.scraper import readings_in_flight
from web.tick_scheduler import TickSchedulerView, read_tick_scheduler_view

router = APIRouter()


def _tick_scheduler_payload(view: TickSchedulerView) -> dict[str, object]:
    """Serialise the scheduler view (ADR-0117 §5).

    External mode reports the mode alone: with no in-process task there
    is no liveness to assert and no interval to name — the external timer
    owns the rhythm, and reporting ``null``s would suggest this process
    knew something about it.

    Args:
        view: The view built by
            :func:`web.tick_scheduler.read_tick_scheduler_view`.

    Returns:
        The ``tick_scheduler`` object of the health payload.
    """
    if view.mode == "external":
        return {"mode": "external"}
    return {
        "mode": "internal",
        "alive": view.alive,
        "last_tick_at": view.last_tick_at.isoformat() if view.last_tick_at else None,
        "interval_seconds": view.interval_seconds,
        "last_error_at": view.last_error_at.isoformat() if view.last_error_at else None,
        "consecutive_failures": view.consecutive_failures,
    }


@router.get("/health")
async def health(request: Request) -> dict[str, object]:
    """Return liveness, the schema verdict, the scheduler and readings in flight.

    Always HTTP 200. The ``getattr`` defaults are load-bearing: an app
    whose lifespan never ran still answers, as ``degraded``/``unknown``.

    Returns:
        A dict with ``status`` (``"ok"`` only when ``schema`` is ``"ok"``,
        ``"degraded"`` otherwise), ``schema`` (``"ok"``, ``"ahead"`` or
        ``"unknown"``; never ``"behind"`` — that process refused to
        start), ``schema_revision`` (what the database records, or
        ``None``), ``schema_head`` (what this release ships, or ``None``
        when the migration tree cannot be loaded), ``tick_scheduler``
        (see :func:`_tick_scheduler_payload`) and ``readings_in_flight``
        (the number of reading runs whose worker is not done; read from
        process memory, it costs no query and does not affect ``status``).
    """
    scheduler = _tick_scheduler_payload(read_tick_scheduler_view(request.app.state))
    state = request.app.state
    schema: str = getattr(state, "schema_state", "unknown")
    return {
        "status": "ok" if schema == "ok" else "degraded",
        "schema": schema,
        "schema_revision": getattr(state, "schema_revision", None),
        "schema_head": getattr(state, "schema_head", None),
        "tick_scheduler": scheduler,
        "readings_in_flight": readings_in_flight(request.app.state),
    }
