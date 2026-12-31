# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (c) 2025-2026 Sönke Pinkernelle

"""The agents' runner in the web process: a start, an end and a start again (ADR-0152 §8.5).

The walk's rule is proven in ``tests/services/agents/test_restart.py`` and its
store in ``test_restart_store.py``; what is pinned here is the lifespan around
them (``web/agent_runner.py``, ``web/main.py``).

* AL-01 — a start-up over a record another process left: the running jobs of
  two tenants end as interrupted, a queued one waits, and with the machine at
  0 it says so (the owner's answer to Q-3, 2026-12-29).
* AL-02 — a queued job starts at a start-up with a place for it. When the
  process ends its run is cancelled and the record stays as it is; the next
  start-up ends the job as interrupted.
* AL-03 — without both engines there is no runner, and a WARNING says so.
* AL-04 — a database that does not answer costs the walk, not the start-up.
* AL-05 — a runner that cannot be built costs the runner, not the start-up.
* AL-06 — the runner ends before either engine is disposed, and an end that
  raises does not keep the engines from it.
* AL-07 — an end that hangs is given up after the grace.

AL-01 and AL-02 run on the test database, the privileged engine on the
platform role. The others connect to nothing that answers.
"""

from __future__ import annotations

import asyncio
import logging
import os
from typing import Any

import pytest
from sqlalchemy.ext.asyncio import AsyncEngine

import services.agents.store as agents_store
import web.main
from services.agents.admission import JobRef
from services.agents.allowlist import work_step_tools
from services.agents.wording import RESTARTED_REASON
from services.tool_registry import get_tool_registry
from tests.services.agents._job_seed import (
    STARTED_AT,
    assert_interrupted_and_told,
    file_job,
    on_record,
    seed_case,
)
from web.agent_runner import stop_agent_runner
from web.main import create_app
from web.settings import WebSettings

_ABSENT_APP_URL = "postgresql+asyncpg://nobody:app-secret-pw@127.0.0.1:1/absent"
_ABSENT_PLATFORM_URL = "postgresql+asyncpg://nobody:plat-secret-pw@127.0.0.1:1/absent"


def _settings(**overrides: Any) -> WebSettings:
    """Web settings with no scheduler; every value a developer's ``.env`` could set is given."""
    values: dict[str, Any] = {
        "web_host": "127.0.0.1",
        "web_port": 8000,
        "database_url": _ABSENT_APP_URL,
        "database_url_platform": _ABSENT_PLATFORM_URL,
        "database_url_superuser": "",
        "tick_scheduler_enabled": False,
        "ai_turn_concurrency_limit": 4,
        "agent_concurrency_limit": 1,
        "agent_jobs_per_tenant": 3,
    }
    values.update(overrides)
    return WebSettings(**values)


def _on_the_database(platform_engine: AsyncEngine, **overrides: Any) -> WebSettings:
    return _settings(
        database_url=os.environ["DATABASE_URL"],
        database_url_platform=platform_engine.url.render_as_string(hide_password=False),
        **overrides,
    )


# ---------------------------------------------------------------------------
# AL-01, AL-02: on the database
# ---------------------------------------------------------------------------


async def test_al01_a_start_up_ends_what_was_running_and_puts_back_what_waited(
    app_engine: AsyncEngine, platform_engine: AsyncEngine, seed_tenant
) -> None:
    first, second = await seed_tenant("AL01 A"), await seed_tenant("AL01 B")
    user_id, case_id = await seed_case(app_engine, first, "pm@al01a.example")
    other_user, other_case = await seed_case(app_engine, second, "pm@al01b.example")
    running = await file_job(app_engine, first, user_id, case_id, running=True)
    elsewhere = await file_job(app_engine, second, other_user, other_case, running=True)
    waits = await file_job(app_engine, first, user_id, case_id, asked_at=STARTED_AT)

    app = create_app(_on_the_database(platform_engine, agent_concurrency_limit=0))
    async with app.router.lifespan_context(app):
        for filed in (running, elsewhere):
            record = await on_record(app_engine, filed)
            assert_interrupted_and_told(record, reason=RESTARTED_REASON)
        assert app.state.agent_runner.running == ()
        assert app.state.agent_runner.waiting == ((waits.job, "machine"),)

    record = await on_record(app_engine, waits)
    assert (record.job.state, record.job.reason) == ("queued", "machine")
    assert record.package.resolved_at is None


async def test_al02_a_job_starts_at_a_start_up_and_ends_with_the_restart(
    app_engine: AsyncEngine,
    platform_engine: AsyncEngine,
    seed_tenant,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tenant_id = await seed_tenant("AL02")
    user_id, case_id = await seed_case(app_engine, tenant_id, "pm@al02.example")
    filed = await file_job(app_engine, tenant_id, user_id, case_id)
    started = asyncio.Event()
    runs: list[tuple[JobRef, dict[str, Any]]] = []
    cancelled: list[JobRef] = []

    async def _run_until_cancelled(job: JobRef, **ports: Any) -> None:
        runs.append((job, ports))
        started.set()
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            cancelled.append(job)
            raise

    monkeypatch.setattr(agents_store, "run_job", _run_until_cancelled)

    app = create_app(_on_the_database(platform_engine))
    async with app.router.lifespan_context(app):
        await asyncio.wait_for(started.wait(), timeout=30)
        assert app.state.agent_runner.running == (filed.job,)
        assert (await on_record(app_engine, filed)).job.state == "running"
        ((job, ports),) = runs
        assert job == filed.job
        assert ports["core"] is app.state.ai_core
        assert ports["tools"] == work_step_tools(get_tool_registry())

    assert cancelled == [filed.job]
    assert app.state.agent_runner is None
    left = await on_record(app_engine, filed)
    assert (left.job.state, left.job.ended_at) == ("running", None)
    assert left.package.resolved_at is None

    app = create_app(_on_the_database(platform_engine))
    async with app.router.lifespan_context(app):
        record = await on_record(app_engine, filed)
        assert_interrupted_and_told(record, reason=RESTARTED_REASON)
        assert app.state.agent_runner.running == ()
        assert app.state.agent_runner.waiting == ()
    assert len(runs) == 1


# ---------------------------------------------------------------------------
# AL-03, AL-04, AL-05: a start-up that cannot do its work
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "missing",
    [{"database_url": None}, {"database_url_platform": "", "database_url_superuser": ""}],
    ids=["no-application-url", "no-privileged-url"],
)
async def test_al03_without_both_engines_there_is_no_runner(
    missing: dict[str, Any], caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.WARNING, logger="portfoliflow.web"):
        app = create_app(_settings(**missing))
        async with app.router.lifespan_context(app):
            assert app.state.agent_runner is None

    assert any("no agent can be started" in r.getMessage() for r in caplog.records)


async def test_al04_a_database_that_does_not_answer_costs_the_walk_only(
    caplog: pytest.LogCaptureFixture,
) -> None:
    with caplog.at_level(logging.INFO):
        app = create_app(_settings())
        async with app.router.lifespan_context(app):
            assert app.state.agent_runner is not None
            assert app.state.agent_runner.limits.machine_running == 1
            assert app.state.agent_runner.limits.tenant_running == 3

    errors = [r for r in caplog.records if r.name == "services.agents.restart"]
    assert [r.levelno for r in errors] == [logging.ERROR]
    for record in caplog.records:
        assert "secret-pw" not in record.getMessage()


async def test_al05_a_runner_that_cannot_be_built_does_not_stop_the_start_up(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def _broken(*_: Any, **__: Any) -> None:
        raise RuntimeError("cannot be built (test)")

    monkeypatch.setattr(web.main, "start_agent_runner", _broken)

    app = create_app(_settings())
    async with app.router.lifespan_context(app):
        assert app.state.agent_runner is None


# ---------------------------------------------------------------------------
# AL-06, AL-07: the end
# ---------------------------------------------------------------------------


class _RunnerDouble:
    """A runner whose end is noted, raises or hangs."""

    def __init__(
        self, events: list[str], *, error: Exception | None = None, hangs: bool = False
    ) -> None:
        self._events = events
        self._error = error
        self._hangs = hangs

    async def close(self) -> None:
        self._events.append("runner")
        if self._error is not None:
            raise self._error
        if self._hangs:
            await asyncio.Event().wait()


class _EngineDouble:
    """An engine that notes when it is disposed."""

    def __init__(self, events: list[str], label: str) -> None:
        self._events = events
        self._label = label

    async def dispose(self) -> None:
        self._events.append(self._label)


@pytest.mark.parametrize("error", [None, RuntimeError("cannot end (test)")], ids=["ends", "raises"])
async def test_al06_the_runner_ends_before_the_engines_are_disposed(
    monkeypatch: pytest.MonkeyPatch, error: Exception | None
) -> None:
    events: list[str] = []

    async def _start(*_: Any, **__: Any) -> _RunnerDouble:
        return _RunnerDouble(events, error=error)

    monkeypatch.setattr(web.main, "start_agent_runner", _start)

    app = create_app(_settings())
    async with app.router.lifespan_context(app):
        app.state.engine = _EngineDouble(events, "app")
        app.state.audit_engine = _EngineDouble(events, "audit")

    assert events == ["runner", "app", "audit"]


async def test_al07_an_end_that_hangs_is_given_up_after_the_grace(
    caplog: pytest.LogCaptureFixture,
) -> None:
    events: list[str] = []
    runner: Any = _RunnerDouble(events, hangs=True)

    with caplog.at_level(logging.WARNING, logger="portfoliflow.web"):
        await asyncio.wait_for(stop_agent_runner(runner, grace_seconds=0.01), timeout=30)

    assert events == ["runner"]
    assert any("had not ended" in r.getMessage() for r in caplog.records)
