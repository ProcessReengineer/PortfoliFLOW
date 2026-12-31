# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (c) 2025-2026 Sönke Pinkernelle

"""The queue's store against the live compose Postgres (ADR-0152 §4.4, §7.3, §8.6).

:class:`services.agents.store.DbQueueStore`: a start is filed in a
transaction of its own, a queued job is recorded as running, waiting
reasons are written per tenant — and a job that is no longer queued is an
answer, not an error. :func:`services.agents.store.db_runner` is proven
once, from the start to the landing, with a core that answers from a
script and the press stage's way out patched.

Coverage
--------
* QS-01: a filed start is committed when the call returns.
* QS-02: a refused start writes nothing.
* QS-03: a queued job is recorded as running at the moment given.
* QS-04: a job that was stopped while it waited, one that runs already and
  one the tenant does not have are answered with ``False``, and nothing is
  changed.
* QS-05: waiting reasons are written for the jobs of one tenant.
* QS-06: a job that is no longer queued is named and the others are written.
* QS-07: a job started through the runner is taken from the queue, plans,
  reads the press, works its steps, composes and lands; its record holds
  each stage, with the model and the usage of every call.
* QS-08: a queued job whose case was closed ends as failed when its place
  comes, and nothing is written to the case.
* QS-09: a queued job whose requester was deactivated ends as failed; its
  requested package is closed without items and its case gets one
  ``job_ended`` line.
* QS-10: a job its run left recorded as running is ended as failed, once.

All moments a test passes are fixed; the limits are read from their module.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy.ext.asyncio import AsyncEngine

from core.repositories import (
    AgentJobRepository,
    CaseProposalRepository,
    CaseRepository,
    UserRepository,
    tenant_context,
)
from services.agents.admission import AdmissionLimits, JobRef
from services.agents.limits import MAX_UNFINISHED_JOBS_PER_PERSON
from services.agents.plan import PLAN_TOOL_NAME
from services.agents.press import PressFound
from services.agents.start import StartFiled, StartRefused
from services.agents.store import DbQueueStore, db_runner
from services.agents.wording import (
    CASE_CLOSED_REASON,
    REQUESTER_LEFT_REASON,
    STEP_FAILED_REASON,
)
from services.ai_models import Conversation
from services.ai_usage import CallUsage, add_usage
from services.cases.proposals import PROPOSAL_TOOL_NAME
from services.cases.system_lines import EVENT_JOB_ENDED, JOB_ENDED_TEXTS
from services.investments.credential_resolver import ProviderCredential

_T0 = datetime(2026, 12, 30, 9, 0, tzinfo=UTC)
_T1 = _T0 + timedelta(minutes=1)
_T2 = _T0 + timedelta(minutes=2)
_T3 = _T0 + timedelta(minutes=3)
_T4 = _T0 + timedelta(minutes=4)
_ASK = "Prepare the general meeting of fund X"
_TITLE = "General meeting of fund X"
_DEFAULT_BASE_URL = "https://default.example/api/v1"
_DATABASE_URL = "postgresql+asyncpg://tools.example/portfoliflow"

_LIMITS = AdmissionLimits.for_machine(
    tenant_running=MAX_UNFINISHED_JOBS_PER_PERSON + 1,
    machine_running=MAX_UNFINISHED_JOBS_PER_PERSON + 1,
)


async def _seed_user(app_engine: AsyncEngine, tenant_id: UUID, email: str) -> UUID:
    async with tenant_context(app_engine, tenant_id) as session:
        user = await UserRepository(session).create(email=email, password_hash="x" * 8)
    return user.id


async def _seed_case(app_engine: AsyncEngine, tenant_id: UUID, user_id: UUID) -> UUID:
    async with tenant_context(app_engine, tenant_id, user_id=user_id) as session:
        case = await CaseRepository(session).create(
            title=_TITLE, opened_by=user_id, opened_actor="pm", now=_T0
        )
    return case.id


async def _tenant(app_engine: AsyncEngine, seed_tenant, label: str) -> tuple[UUID, UUID, UUID]:
    """A tenant, a user of it and an open case."""
    tenant_id = await seed_tenant(f"{label} A")
    user_id = await _seed_user(app_engine, tenant_id, f"pm@{label.lower()}.example")
    case_id = await _seed_case(app_engine, tenant_id, user_id)
    return tenant_id, user_id, case_id


async def _file(
    app_engine: AsyncEngine, tenant_id: UUID, user_id: UUID, case_id: UUID, *, ask: str = _ASK
) -> StartFiled | StartRefused:
    return await DbQueueStore(app_engine).file(
        tenant_id=tenant_id,
        case_id=case_id,
        requested_by=user_id,
        ask=ask,
        now=_T1,
        limits=_LIMITS,
        machine_running=0,
    )


async def _queued(app_engine: AsyncEngine, tenant_id: UUID, user_id: UUID, case_id: UUID) -> JobRef:
    filed = await _file(app_engine, tenant_id, user_id, case_id)
    assert isinstance(filed, StartFiled)
    return filed.job


async def _state(app_engine: AsyncEngine, job: JobRef) -> tuple[str, str | None]:
    async with tenant_context(app_engine, job.tenant_id) as session:
        row = await AgentJobRepository(session).get(job.job_id)
    assert row is not None
    return row.state, row.reason


# ---------------------------------------------------------------------------
# QS-01, QS-02: the start
# ---------------------------------------------------------------------------


async def test_qs01_a_filed_start_is_committed_when_the_call_returns(
    app_engine: AsyncEngine, seed_tenant
) -> None:
    tenant_id, user_id, case_id = await _tenant(app_engine, seed_tenant, "QS01")

    filed = await _file(app_engine, tenant_id, user_id, case_id)

    assert isinstance(filed, StartFiled)
    assert filed.job.tenant_id == tenant_id
    assert filed.job.requested_by == user_id
    assert filed.reason is None
    async with tenant_context(app_engine, tenant_id) as session:
        row = await AgentJobRepository(session).get(filed.job.job_id)
        package = await CaseProposalRepository(session).get(filed.proposal_id)
    assert row is not None
    assert row.state == "queued"
    assert row.ask == _ASK
    assert row.requested_at == _T1
    assert package is not None


async def test_qs02_a_refused_start_writes_nothing(app_engine: AsyncEngine, seed_tenant) -> None:
    tenant_id, user_id, case_id = await _tenant(app_engine, seed_tenant, "QS02")

    refused = await _file(app_engine, tenant_id, user_id, case_id, ask="   ")

    assert isinstance(refused, StartRefused)
    assert refused.cause == "ask"
    async with tenant_context(app_engine, tenant_id) as session:
        assert await AgentJobRepository(session).list_queued() == []


# ---------------------------------------------------------------------------
# QS-03, QS-04: a place came
# ---------------------------------------------------------------------------


async def test_qs03_a_queued_job_is_recorded_as_running(
    app_engine: AsyncEngine, seed_tenant
) -> None:
    tenant_id, user_id, case_id = await _tenant(app_engine, seed_tenant, "QS03")
    job = await _queued(app_engine, tenant_id, user_id, case_id)

    assert await DbQueueStore(app_engine).begin(job, now=_T2) is True

    async with tenant_context(app_engine, tenant_id) as session:
        row = await AgentJobRepository(session).get(job.job_id)
    assert row is not None
    assert row.state == "running"
    assert row.started_at == _T2
    assert row.reason is None


async def test_qs04_a_job_that_was_stopped_while_it_waited_is_not_begun(
    app_engine: AsyncEngine, seed_tenant
) -> None:
    tenant_id, user_id, case_id = await _tenant(app_engine, seed_tenant, "QS04")
    job = await _queued(app_engine, tenant_id, user_id, case_id)
    async with tenant_context(app_engine, tenant_id, user_id=user_id) as session:
        await AgentJobRepository(session).stop(job.job_id, stopped_by=user_id, now=_T2)

    assert await DbQueueStore(app_engine).begin(job, now=_T3) is False

    assert await _state(app_engine, job) == ("stopped", None)


async def test_qs04_a_job_that_runs_already_is_not_begun_again(
    app_engine: AsyncEngine, seed_tenant
) -> None:
    tenant_id, user_id, case_id = await _tenant(app_engine, seed_tenant, "QS04B")
    job = await _queued(app_engine, tenant_id, user_id, case_id)
    store = DbQueueStore(app_engine)
    assert await store.begin(job, now=_T2) is True

    assert await store.begin(job, now=_T3) is False

    async with tenant_context(app_engine, tenant_id) as session:
        row = await AgentJobRepository(session).get(job.job_id)
    assert row is not None
    assert row.state == "running"
    assert row.started_at == _T2


async def test_qs04_a_job_the_tenant_does_not_have_is_not_begun(
    app_engine: AsyncEngine, seed_tenant
) -> None:
    tenant_id, user_id, _ = await _tenant(app_engine, seed_tenant, "QS04C")
    unknown = JobRef(job_id=uuid4(), tenant_id=tenant_id, requested_by=user_id)

    assert await DbQueueStore(app_engine).begin(unknown, now=_T2) is False


# ---------------------------------------------------------------------------
# QS-08, QS-09, QS-10: a job the queue ends as failed
# ---------------------------------------------------------------------------


async def test_qs08_a_queued_job_whose_case_was_closed_fails_when_its_place_comes(
    app_engine: AsyncEngine, seed_tenant
) -> None:
    tenant_id, user_id, case_id = await _tenant(app_engine, seed_tenant, "QS08")
    filed = await _file(app_engine, tenant_id, user_id, case_id)
    assert isinstance(filed, StartFiled)
    async with tenant_context(app_engine, tenant_id, user_id=user_id) as session:
        await CaseRepository(session).close(
            case_id, closed_by=user_id, closing_note="done", now=_T2
        )
    async with tenant_context(app_engine, tenant_id) as session:
        case_before = await CaseRepository(session).get(case_id)
        entries_before = await CaseRepository(session).list_entries(case_id)
        package_before = await CaseProposalRepository(session).get(filed.proposal_id)

    assert await DbQueueStore(app_engine).begin(filed.job, now=_T3) is False

    async with tenant_context(app_engine, tenant_id) as session:
        row = await AgentJobRepository(session).get(filed.job.job_id)
        case_after = await CaseRepository(session).get(case_id)
        entries_after = await CaseRepository(session).list_entries(case_id)
        package_after = await CaseProposalRepository(session).get(filed.proposal_id)
    assert row is not None
    assert row.state == "failed"
    assert row.reason == CASE_CLOSED_REASON
    assert row.started_at is None
    assert row.ended_at == _T3
    assert case_after == case_before
    assert entries_after == entries_before
    assert package_after == package_before
    assert [e for e in entries_after if e.payload.get("event") == EVENT_JOB_ENDED] == []


async def test_qs09_a_queued_job_whose_requester_left_fails_and_tells_its_case(
    app_engine: AsyncEngine, seed_tenant
) -> None:
    tenant_id, user_id, case_id = await _tenant(app_engine, seed_tenant, "QS09")
    filed = await _file(app_engine, tenant_id, user_id, case_id)
    assert isinstance(filed, StartFiled)
    async with tenant_context(app_engine, tenant_id) as session:
        await UserRepository(session).set_active(user_id, False)

    assert await DbQueueStore(app_engine).begin(filed.job, now=_T3) is False

    async with tenant_context(app_engine, tenant_id) as session:
        row = await AgentJobRepository(session).get(filed.job.job_id)
        package = await CaseProposalRepository(session).get(filed.proposal_id)
        entries = await CaseRepository(session).list_entries(case_id)
    assert row is not None
    assert row.state == "failed"
    assert row.reason == REQUESTER_LEFT_REASON
    assert row.started_at is None
    assert row.ended_at == _T3
    assert package is not None
    assert package.landed_at is None
    assert package.resolved_at == _T3
    lines = [entry for entry in entries if entry.payload.get("event") == EVENT_JOB_ENDED]
    assert len(lines) == 1
    assert lines[0].payload["proposal_id"] == str(filed.proposal_id)
    assert lines[0].payload["text"] == JOB_ENDED_TEXTS["failed"]


async def test_qs10_a_job_its_run_left_running_is_ended_as_failed_once(
    app_engine: AsyncEngine, seed_tenant
) -> None:
    tenant_id, user_id, case_id = await _tenant(app_engine, seed_tenant, "QS10")
    filed = await _file(app_engine, tenant_id, user_id, case_id)
    assert isinstance(filed, StartFiled)
    store = DbQueueStore(app_engine)
    assert await store.begin(filed.job, now=_T2) is True

    await store.fail(filed.job, reason=STEP_FAILED_REASON, now=_T3)
    await store.fail(filed.job, reason=STEP_FAILED_REASON, now=_T4)
    unknown = JobRef(job_id=uuid4(), tenant_id=tenant_id, requested_by=user_id)
    await store.fail(unknown, reason=STEP_FAILED_REASON, now=_T4)

    async with tenant_context(app_engine, tenant_id) as session:
        row = await AgentJobRepository(session).get(filed.job.job_id)
        package = await CaseProposalRepository(session).get(filed.proposal_id)
        entries = await CaseRepository(session).list_entries(case_id)
    assert row is not None
    assert row.state == "failed"
    assert row.reason == STEP_FAILED_REASON
    assert row.ended_at == _T3
    assert package is not None
    assert package.resolved_at == _T3
    lines = [entry for entry in entries if entry.payload.get("event") == EVENT_JOB_ENDED]
    assert len(lines) == 1


# ---------------------------------------------------------------------------
# QS-05, QS-06: the reasons
# ---------------------------------------------------------------------------


async def test_qs05_waiting_reasons_are_written_for_the_jobs_of_one_tenant(
    app_engine: AsyncEngine, seed_tenant
) -> None:
    tenant_id, user_id, case_id = await _tenant(app_engine, seed_tenant, "QS05")
    first = await _queued(app_engine, tenant_id, user_id, case_id)
    second = await _queued(app_engine, tenant_id, user_id, case_id)

    gone = await DbQueueStore(app_engine).set_reasons(
        tenant_id, [(first.job_id, "machine"), (second.job_id, "person")]
    )

    assert gone == frozenset()
    assert await _state(app_engine, first) == ("queued", "machine")
    assert await _state(app_engine, second) == ("queued", "person")


async def test_qs06_a_job_that_is_no_longer_queued_is_named_and_the_others_are_written(
    app_engine: AsyncEngine, seed_tenant
) -> None:
    tenant_id, user_id, case_id = await _tenant(app_engine, seed_tenant, "QS06")
    stopped = await _queued(app_engine, tenant_id, user_id, case_id)
    waiting = await _queued(app_engine, tenant_id, user_id, case_id)
    unknown = uuid4()
    async with tenant_context(app_engine, tenant_id, user_id=user_id) as session:
        await AgentJobRepository(session).stop(stopped.job_id, stopped_by=user_id, now=_T2)

    gone = await DbQueueStore(app_engine).set_reasons(
        tenant_id,
        [(stopped.job_id, "tenant"), (unknown, "tenant"), (waiting.job_id, "tenant")],
    )

    assert gone == frozenset({stopped.job_id, unknown})
    assert await _state(app_engine, stopped) == ("stopped", None)
    assert await _state(app_engine, waiting) == ("queued", "tenant")


# ---------------------------------------------------------------------------
# QS-07: from the start to the landing
# ---------------------------------------------------------------------------

_STEPS = [
    {"title": "Gather the figures", "instruction": "Read NAV and commitments of fund X."},
    {"title": "Draft the memo", "instruction": "Draft the preparation memo."},
]
_QUERY = "Fund X general meeting"
_PLAN_USAGE = CallUsage(prompt_tokens=100, completion_tokens=10, estimated=False)
_WORK_USAGE = CallUsage(prompt_tokens=200, completion_tokens=20, estimated=False)
_COMPOSE_USAGE = CallUsage(prompt_tokens=300, completion_tokens=30, estimated=False)


class _Core:
    """Answers the plan call, each work step's turn and the compose call from a script."""

    def get_system_prompt(self) -> str:
        return "SOUL"

    async def run_synthesis(self, **kwargs: Any) -> Any:
        if kwargs["tool"]["function"]["name"] == PLAN_TOOL_NAME:
            arguments: dict[str, Any] = {"steps": _STEPS, "press_queries": [_QUERY]}
            return SimpleNamespace(
                tool_calls=[{"name": PLAN_TOOL_NAME, "arguments": arguments, "id": "call_1"}],
                raw_text="",
                model="model/plan",
                usage=_PLAN_USAGE,
            )
        arguments = {
            "items": [{"kind": "point", "text": "Ask the GP for the agenda", "why": "step 2"}]
        }
        return SimpleNamespace(
            tool_calls=[{"name": PROPOSAL_TOOL_NAME, "arguments": arguments, "id": "call_2"}],
            raw_text="",
            model="model/compose",
            usage=_COMPOSE_USAGE,
        )

    async def stream_response(
        self, conversation: Conversation, system_prompt: str = "", **_: Any
    ) -> AsyncIterator[Any]:
        yield SimpleNamespace(
            event_type="call_usage", payload={"usage": _WORK_USAGE, "model": "model/work"}
        )
        yield SimpleNamespace(
            event_type="stream_finished",
            payload={"message": SimpleNamespace(content="Done."), "iterations": 1},
        )


class _Resolver:
    """A stand-in for ``CredentialResolver``: the switch is not set, one credential."""

    def __init__(self, session: Any = None) -> None:
        self._session = session

    async def resolve(self, provider: str, **_: Any) -> Any:
        return ProviderCredential(provider=provider, payload={"api_key": "key-of-the-job"})

    async def resolve_config(self, provider: str, key: str, **_: Any) -> str | None:
        return None


async def test_qs07_a_job_started_through_the_runner_lands_with_each_stage_on_record(
    app_engine: AsyncEngine, seed_tenant, monkeypatch: pytest.MonkeyPatch
) -> None:
    tenant_id, user_id, case_id = await _tenant(app_engine, seed_tenant, "QS07")
    queries: list[str] = []

    async def _research_llm(resolver: Any, **_: Any) -> Any:
        return SimpleNamespace(model="model/research")

    def _read_press(query: str, llm: Any) -> PressFound:
        queries.append(query)
        return PressFound()

    monkeypatch.setattr("services.agents.store.CredentialResolver", _Resolver)
    monkeypatch.setattr("services.agents.store.resolve_research_llm", _research_llm)
    monkeypatch.setattr("services.agents.store._read_press_as_shipped", _read_press)
    runner = db_runner(
        app_engine,
        core=_Core(),
        tools=frozenset({"get_case"}),
        limits=_LIMITS,
        default_base_url=_DEFAULT_BASE_URL,
        database_url=_DATABASE_URL,
    )

    try:
        filed = await runner.start(
            tenant_id=tenant_id, case_id=case_id, requested_by=user_id, ask=_ASK
        )
        assert isinstance(filed, StartFiled)
        await asyncio.wait_for(runner.idle(), timeout=60)
    finally:
        await runner.close()

    async with tenant_context(app_engine, tenant_id) as session:
        jobs = AgentJobRepository(session)
        row = await jobs.get(filed.job.job_id)
        steps = await jobs.list_steps(filed.job.job_id)
        package = await CaseProposalRepository(session).get(filed.proposal_id)
    assert row is not None
    assert row.state == "landed"
    assert row.started_at is not None
    assert row.ended_at is not None
    assert runner.running == ()
    assert queries == [_QUERY]
    assert [step.kind for step in steps] == ["plan", "press", "work", "work", "compose"]
    assert all(step.outcome == "ended" for step in steps)
    assert all(step.ended_at is not None for step in steps)
    called = [step for step in steps if step.kind != "press"]
    assert [step.model for step in called] == [
        "model/plan",
        "model/work",
        "model/work",
        "model/compose",
    ]
    assert [step.usage for step in called] == [
        _PLAN_USAGE.to_record(),
        _WORK_USAGE.to_record(),
        _WORK_USAGE.to_record(),
        _COMPOSE_USAGE.to_record(),
    ]
    total = add_usage([_PLAN_USAGE, _WORK_USAGE, _WORK_USAGE, _COMPOSE_USAGE])
    assert row.usage == total.to_record()
    assert row.usage_estimated is False
    assert package is not None
    assert package.landed_at is not None
    assert [item["kind"] for item in package.items] == ["point"]
