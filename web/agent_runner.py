# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (c) 2025-2026 Sönke Pinkernelle

"""The agents' runner in the web process: its start and its end (ADR-0152 §8.5, §8.6).

ADR-0152 §8.6: "The runner lives in the web process, as tasks on its loop."
:func:`start_agent_runner` builds it and walks the tenants once, so that no
job the process before left as running stays so and every queued one waits
again. The lifespan (``web/main.py``) awaits it before the first request is
served and parks the runner on ``app.state.agent_runner``: whoever finds a
runner there finds one whose walk has ended.

The walk's tenant enumeration is the seventh consumer of the privileged
engine (ADR-0143, extended by ADR-0152 §8.5): one read of ``tenants``. The
job tables are read and written on the application's engine, inside a
tenant's context only. The regression guard
``tests/regression/test_audit_engine_only_writes_login_audit.py`` pins both.

:func:`stop_agent_runner` ends the runner before the application's engine is
disposed. The record is left as it is; a job that was running is ended as
interrupted by the next start-up. A press query that is under way ends in
its thread, and the process waits for that thread before it exits.

Single-worker only, like the turn gate and the tick scheduler: a second
process would take the first one's running jobs for its predecessor's.
"""

from __future__ import annotations

import asyncio
import logging
from datetime import UTC, datetime

from sqlalchemy.ext.asyncio import AsyncEngine

from services.agents.admission import AdmissionLimits
from services.agents.allowlist import work_step_tools
from services.agents.restart import walk
from services.agents.runner import Runner
from services.agents.store import DbRestartStore, db_runner
from services.ai_service_core import AIServiceCore
from services.tool_registry import get_tool_registry
from web.settings import WebSettings

_LOG = logging.getLogger("portfoliflow.web.agent_runner")

AGENT_RUNNER_CLOSE_SECONDS = 5.0
"""How long the shutdown waits for the runner to end. Part of the stop budget
``tests/regression/test_stop_budget_fits_the_unit.py`` adds up."""


def _now() -> datetime:
    """Return the moment of a write."""
    return datetime.now(UTC)


async def start_agent_runner(
    engine: AsyncEngine,
    privileged_engine: AsyncEngine,
    *,
    core: AIServiceCore,
    settings: WebSettings,
) -> Runner:
    """Build the runner of this process and walk the tenants once.

    A database that does not answer costs the walk, never the start-up: it
    is logged, and the runner takes starts all the same.

    Args:
        engine: The application's engine; every job is read and written on it.
        privileged_engine: The engine the tenants are enumerated on, and
            nothing else.
        core: The AI core every run calls. Building it has registered the
            tools the allowlist is derived from.
        settings: The two limits, and what a run resolves its endpoint with.

    Returns:
        The runner, its walk ended.
    """
    runner = db_runner(
        engine,
        core=core,
        tools=work_step_tools(get_tool_registry()),
        limits=AdmissionLimits.for_machine(
            tenant_running=settings.agent_jobs_per_tenant,
            machine_running=settings.resolved_agent_concurrency_limit(),
        ),
        default_base_url=settings.openrouter_base_url,
        database_url=settings.database_url or "",
    )
    walked = await walk(
        DbRestartStore(engine, privileged_engine=privileged_engine),
        take=runner.take,
        clock=_now,
    )
    _LOG.info(
        "Agents: runner started; %d interrupted by the restart, %d back in the queue%s",
        walked.interrupted,
        walked.requeued,
        "" if walked.complete else " (not every job could be looked at, see above)",
    )
    return runner


async def stop_agent_runner(
    runner: Runner, *, grace_seconds: float = AGENT_RUNNER_CLOSE_SECONDS
) -> None:
    """End the runner before the engine it writes on is disposed.

    Every run is cancelled and nothing is written for it. A write in flight
    ends first; one that hangs is given up after ``grace_seconds``.

    Args:
        runner: The runner :func:`start_agent_runner` returned.
        grace_seconds: How long the end may take.
    """
    try:
        await asyncio.wait_for(runner.close(), timeout=grace_seconds)
    except TimeoutError:
        _LOG.warning(
            "Agents: the runner had not ended after %.0f s; the shutdown goes on. The next "
            "start-up ends what is still on record as running.",
            grace_seconds,
        )


__all__ = ["AGENT_RUNNER_CLOSE_SECONDS", "start_agent_runner", "stop_agent_runner"]
