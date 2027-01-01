# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (c) 2025-2026 Sönke Pinkernelle

"""AgentJobRepository tests against the live compose Postgres.

``agent_jobs`` and ``agent_job_steps`` (migration b040) are tenant-scoped
and RLS-policed. The repository owns the state machine of ADR-0152 §11 and
refuses every write to a job that has ended.

Coverage
--------
* AJ-01: ``create`` round-trips every field and starts ``queued``; every
  refusal names its field and writes nothing; a package has one job.
* AJ-02: every allowed transition, with what it writes.
* AJ-03: every refused transition of a queued and of a running job.
* AJ-04: an ended job refuses every write, in each of the four final
  states, and its rows stay as they were.
* AJ-05: steps — positions in order, one open step at a time, completion,
  the tool-call shape that keeps a tool's result out.
* AJ-06: a job that is stopped, fails or is interrupted closes its open
  step; a job cannot land over one.
* AJ-07: the counts, per person and per tenant.
* AJ-08: the queue in arrival order; the list and its filters.
* AJ-09: cross-tenant invisibility of every read and every write.
* AJ-10: nothing of a job enters ``audit_log``.
* AJ-11: an open step's record is written while it works; a job that is
  stopped, fails or is interrupted keeps it on the closed row; what the
  write refuses.
* AJ-12: what a list of jobs reads beside the jobs — the steps of several
  jobs as marks, the cases that have a job, how many items each package
  holds; each for the active tenant only.

All moments are fixed; none derives from the day the suite runs.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from core.exceptions import (
    AgentJobEnded,
    AgentJobInvalid,
    AgentJobNotFound,
    AgentJobStateInvalid,
)
from core.repositories import (
    AgentJobCaseMark,
    AgentJobCounts,
    AgentJobDTO,
    AgentJobRepository,
    AgentJobStepDTO,
    AgentJobStepMark,
    CaseProposalRepository,
    CaseRepository,
    UserRepository,
    tenant_context,
)
from core.repositories.agent_job_repository import (
    COMPLETION_OUTCOMES,
    ENDED_STATES,
    JOB_STATES,
    STEP_KINDS,
    STEP_OUTCOMES,
    UNFINISHED_STATES,
    WAIT_REASONS,
)

_T0 = datetime(2026, 12, 29, 9, 0, tzinfo=UTC)
_T1 = _T0 + timedelta(minutes=1)
_T2 = _T0 + timedelta(minutes=2)
_T3 = _T0 + timedelta(minutes=3)

_ASK = "Prepare the general meeting of fund X"
_LIMITS = {"work_steps": 6, "press_queries": 3, "minutes": 20, "tokens": 800_000}
_CALLS = [{"name": "get_case", "arguments": {"case_number": 42}}]

Action = Callable[[AgentJobRepository, UUID, UUID], Awaitable[object]]

#: Every write a job takes, by name: ``(repository, job id, a user) -> awaitable``.
_WRITES: dict[str, Action] = {
    "set_wait_reason": lambda repo, job, user: repo.set_wait_reason(job, "tenant"),
    "start": lambda repo, job, user: repo.start(job, now=_T1),
    "store_plan": lambda repo, job, user: repo.store_plan(job, {"steps": []}),
    "record_usage": lambda repo, job, user: repo.record_usage(
        job, usage={"tokens": 10}, estimated=False
    ),
    "open_step": lambda repo, job, user: repo.open_step(job, kind="work", now=_T2),
    "land": lambda repo, job, user: repo.land(job, now=_T3),
    "stop": lambda repo, job, user: repo.stop(job, stopped_by=user, now=_T3),
    "fail": lambda repo, job, user: repo.fail(job, reason="a step failed", now=_T3),
    "interrupt": lambda repo, job, user: repo.interrupt(
        job, reason="the program restarted", now=_T3
    ),
}

#: The writes each unfinished state allows (ADR-0152 §8.3, §11).
_ALLOWED: dict[str, frozenset[str]] = {
    "queued": frozenset({"set_wait_reason", "start", "stop", "fail"}),
    "running": frozenset(
        {"store_plan", "record_usage", "open_step", "land", "stop", "fail", "interrupt"}
    ),
}

#: The write that moves a running job into each final state.
_ENDINGS: dict[str, str] = {
    "landed": "land",
    "stopped": "stop",
    "failed": "fail",
    "interrupted": "interrupt",
}


def test_the_vocabularies_are_consistent() -> None:
    assert frozenset(JOB_STATES) == UNFINISHED_STATES | ENDED_STATES
    assert UNFINISHED_STATES.isdisjoint(ENDED_STATES)
    assert frozenset(_ENDINGS) == ENDED_STATES
    assert frozenset(_ALLOWED) == UNFINISHED_STATES
    assert frozenset().union(*_ALLOWED.values()) == frozenset(_WRITES)
    assert WAIT_REASONS == ("person", "tenant", "machine")
    assert STEP_KINDS == ("plan", "press", "work", "compose")
    assert COMPLETION_OUTCOMES < STEP_OUTCOMES
    assert {"stopped", "interrupted"} == STEP_OUTCOMES - COMPLETION_OUTCOMES


async def _seed_user(app_engine: AsyncEngine, tenant_id: UUID, email: str) -> UUID:
    async with tenant_context(app_engine, tenant_id) as session:
        user = await UserRepository(session).create(email=email, password_hash="x" * 8)
    return user.id


async def _seed_case(app_engine: AsyncEngine, tenant_id: UUID, user_id: UUID) -> UUID:
    async with tenant_context(app_engine, tenant_id, user_id=user_id) as session:
        case = await CaseRepository(session).create(
            title="Case", opened_by=user_id, opened_actor="pm", now=_T0
        )
    return case.id


async def _seed_proposal(
    app_engine: AsyncEngine, tenant_id: UUID, user_id: UUID, case_id: UUID
) -> UUID:
    async with tenant_context(app_engine, tenant_id, user_id=user_id) as session:
        proposal = await CaseProposalRepository(session).request(
            case_id, requested_by=user_id, request_text=_ASK, now=_T0
        )
    return proposal.id


async def _new_job(
    app_engine: AsyncEngine,
    tenant_id: UUID,
    user_id: UUID,
    case_id: UUID,
    *,
    now: datetime = _T0,
    reason: str | None = None,
) -> AgentJobDTO:
    """A queued job on a package of its own."""
    proposal_id = await _seed_proposal(app_engine, tenant_id, user_id, case_id)
    async with tenant_context(app_engine, tenant_id, user_id=user_id) as session:
        return await AgentJobRepository(session).create(
            case_id=case_id,
            proposal_id=proposal_id,
            requested_by=user_id,
            ask=_ASK,
            limits=_LIMITS,
            now=now,
            reason=reason,
        )


async def _job_in(
    app_engine: AsyncEngine, tenant_id: UUID, user_id: UUID, case_id: UUID, state: str
) -> AgentJobDTO:
    """A job driven into ``state`` by the repository's own writes."""
    job = await _new_job(app_engine, tenant_id, user_id, case_id)
    if state == "queued":
        return job
    async with tenant_context(app_engine, tenant_id, user_id=user_id) as session:
        repo = AgentJobRepository(session)
        job = await repo.start(job.id, now=_T1)
        if state != "running":
            await _WRITES[_ENDINGS[state]](repo, job.id, user_id)
            ended = await repo.get(job.id)
            assert ended is not None
            job = ended
    assert job.state == state
    return job


async def _get(app_engine: AsyncEngine, tenant_id: UUID, job_id: UUID) -> AgentJobDTO:
    async with tenant_context(app_engine, tenant_id) as session:
        job = await AgentJobRepository(session).get(job_id)
    assert job is not None
    return job


async def _steps(app_engine: AsyncEngine, tenant_id: UUID, job_id: UUID) -> list[AgentJobStepDTO]:
    async with tenant_context(app_engine, tenant_id) as session:
        return await AgentJobRepository(session).list_steps(job_id)


async def _setting(app_engine: AsyncEngine, seed_tenant, label: str) -> tuple[UUID, UUID, UUID]:
    """A tenant, a user in it and a case of that user."""
    tenant_id = await seed_tenant(f"{label} A")
    user_id = await _seed_user(app_engine, tenant_id, f"pm@{label.lower()}.example")
    case_id = await _seed_case(app_engine, tenant_id, user_id)
    return tenant_id, user_id, case_id


# ---------------------------------------------------------------------------
# AJ-01: create
# ---------------------------------------------------------------------------


async def test_aj01_create_round_trips_and_starts_queued(
    app_engine: AsyncEngine, seed_tenant
) -> None:
    tenant_id, user_id, case_id = await _setting(app_engine, seed_tenant, "AJ-01")
    proposal_id = await _seed_proposal(app_engine, tenant_id, user_id, case_id)

    async with tenant_context(app_engine, tenant_id, user_id=user_id) as session:
        repo = AgentJobRepository(session)
        job = await repo.create(
            case_id=case_id,
            proposal_id=proposal_id,
            requested_by=user_id,
            ask=_ASK,
            limits=_LIMITS,
            now=_T0,
            reason="person",
        )

    assert job.tenant_id == tenant_id
    assert (job.case_id, job.proposal_id, job.requested_by) == (case_id, proposal_id, user_id)
    assert (job.ask, job.state, job.reason) == (_ASK, "queued", "person")
    assert (job.plan, job.limits, job.usage, job.usage_estimated) == (None, _LIMITS, {}, False)
    assert (job.requested_at, job.started_at, job.ended_at) == (_T0, None, None)
    assert (job.stopped_by, job.stopped_at) == (None, None)
    assert job.is_ended is False
    assert await _get(app_engine, tenant_id, job.id) == job

    async with tenant_context(app_engine, tenant_id) as session:
        repo = AgentJobRepository(session)
        assert await repo.get_by_proposal(proposal_id) == job
        assert await repo.get_by_proposal(uuid4()) is None
        assert await repo.get(uuid4()) is None


async def test_aj01_create_refuses_and_writes_nothing(app_engine: AsyncEngine, seed_tenant) -> None:
    tenant_id, user_id, case_id = await _setting(app_engine, seed_tenant, "AJ-01R")
    other_case = await _seed_case(app_engine, tenant_id, user_id)
    proposal_id = await _seed_proposal(app_engine, tenant_id, user_id, case_id)

    def _kwargs(**overrides: object) -> dict[str, object]:
        kwargs: dict[str, object] = {
            "case_id": case_id,
            "proposal_id": proposal_id,
            "requested_by": user_id,
            "ask": _ASK,
            "limits": _LIMITS,
            "now": _T0,
        }
        kwargs.update(overrides)
        return kwargs

    refusals: list[tuple[dict[str, object], str]] = [
        (_kwargs(ask="   "), "ask"),
        (_kwargs(limits=[1, 2]), "limits"),
        (_kwargs(reason="because"), "reason"),
        (_kwargs(proposal_id=uuid4()), "proposal_id"),
        (_kwargs(case_id=other_case), "proposal_id"),
    ]
    for kwargs, field in refusals:
        async with tenant_context(app_engine, tenant_id, user_id=user_id) as session:
            with pytest.raises(AgentJobInvalid) as excinfo:
                await AgentJobRepository(session).create(**kwargs)
        assert excinfo.value.field == field, field
        # No message repeats the ask (it names holdings).
        assert _ASK not in str(excinfo.value)

    async with tenant_context(app_engine, tenant_id, user_id=user_id) as session:
        repo = AgentJobRepository(session)
        assert await repo.list_jobs() == []
        await repo.create(**_kwargs())
        # A package has one job.
        with pytest.raises(AgentJobInvalid) as excinfo:
            await repo.create(**_kwargs())
        assert excinfo.value.field == "proposal_id"
        assert len(await repo.list_jobs()) == 1


# ---------------------------------------------------------------------------
# AJ-02: the allowed transitions
# ---------------------------------------------------------------------------


async def test_aj02_queued_to_running_to_landed(app_engine: AsyncEngine, seed_tenant) -> None:
    tenant_id, user_id, case_id = await _setting(app_engine, seed_tenant, "AJ-02")
    job = await _new_job(app_engine, tenant_id, user_id, case_id, reason="machine")

    async with tenant_context(app_engine, tenant_id, user_id=user_id) as session:
        repo = AgentJobRepository(session)
        waiting = await repo.set_wait_reason(job.id, "person")
        assert (waiting.state, waiting.reason) == ("queued", "person")
        assert (await repo.set_wait_reason(job.id, None)).reason is None
        await repo.set_wait_reason(job.id, "tenant")

        running = await repo.start(job.id, now=_T1)
        assert (running.state, running.reason, running.started_at) == ("running", None, _T1)

        plan = {"steps": [{"title": "Fees", "instruction": "Read the fee terms."}], "press": []}
        assert (await repo.store_plan(job.id, plan)).plan == plan
        used = await repo.record_usage(job.id, usage={"tokens": 1200}, estimated=True)
        assert (used.usage, used.usage_estimated) == ({"tokens": 1200}, True)

        landed = await repo.land(job.id, now=_T3, reason="its time limit was reached")
        assert (landed.state, landed.ended_at) == ("landed", _T3)
        assert landed.reason == "its time limit was reached"
        assert (landed.stopped_by, landed.stopped_at) == (None, None)
        assert landed.is_ended is True
        # What the job held when it ended is still there.
        assert (landed.plan, landed.usage, landed.started_at) == (plan, {"tokens": 1200}, _T1)


async def test_aj02_the_other_endings(app_engine: AsyncEngine, seed_tenant) -> None:
    tenant_id, user_id, case_id = await _setting(app_engine, seed_tenant, "AJ-02E")

    queued = await _job_in(app_engine, tenant_id, user_id, case_id, "queued")
    async with tenant_context(app_engine, tenant_id, user_id=user_id) as session:
        stopped = await AgentJobRepository(session).stop(queued.id, stopped_by=user_id, now=_T3)
    assert (stopped.state, stopped.started_at, stopped.ended_at) == ("stopped", None, _T3)
    assert (stopped.stopped_by, stopped.stopped_at, stopped.reason) == (user_id, _T3, None)

    running = await _job_in(app_engine, tenant_id, user_id, case_id, "running")
    async with tenant_context(app_engine, tenant_id, user_id=user_id) as session:
        stopped = await AgentJobRepository(session).stop(running.id, stopped_by=user_id, now=_T3)
    assert (stopped.state, stopped.started_at, stopped.stopped_by) == ("stopped", _T1, user_id)

    failed = await _job_in(app_engine, tenant_id, user_id, case_id, "failed")
    assert (failed.state, failed.reason, failed.ended_at) == ("failed", "a step failed", _T3)
    assert failed.stopped_by is None

    # A queued job that can no longer start: it has no start, and the reason
    # it waited with gives way to the one it ended with.
    waiting = await _new_job(app_engine, tenant_id, user_id, case_id, reason="person")
    async with tenant_context(app_engine, tenant_id, user_id=user_id) as session:
        failed = await AgentJobRepository(session).fail(
            waiting.id, reason="its case was closed", now=_T3
        )
    assert (failed.state, failed.reason) == ("failed", "its case was closed")
    assert (failed.started_at, failed.ended_at) == (None, _T3)

    interrupted = await _job_in(app_engine, tenant_id, user_id, case_id, "interrupted")
    assert (interrupted.state, interrupted.reason) == ("interrupted", "the program restarted")
    assert interrupted.ended_at == _T3

    fresh = await _job_in(app_engine, tenant_id, user_id, case_id, "running")
    async with tenant_context(app_engine, tenant_id, user_id=user_id) as session:
        repo = AgentJobRepository(session)
        for call in (
            repo.fail(fresh.id, reason=" ", now=_T3),
            repo.interrupt(fresh.id, reason="", now=_T3),
            repo.land(fresh.id, now=_T3, reason=" "),
            repo.store_plan(fresh.id, ["not", "an", "object"]),
            repo.record_usage(fresh.id, usage=7, estimated=False),
        ):
            with pytest.raises(AgentJobInvalid):
                await call
        assert (await repo.get(fresh.id)) == fresh


# ---------------------------------------------------------------------------
# AJ-03: the refused transitions
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("state", sorted(UNFINISHED_STATES))
async def test_aj03_every_other_write_is_refused(
    app_engine: AsyncEngine, seed_tenant, state: str
) -> None:
    tenant_id, user_id, case_id = await _setting(app_engine, seed_tenant, f"AJ-03-{state}")
    job = await _job_in(app_engine, tenant_id, user_id, case_id, state)
    refused = sorted(frozenset(_WRITES) - _ALLOWED[state])
    assert refused, state

    for name in refused:
        async with tenant_context(app_engine, tenant_id, user_id=user_id) as session:
            with pytest.raises(AgentJobStateInvalid) as excinfo:
                await _WRITES[name](AgentJobRepository(session), job.id, user_id)
        assert excinfo.value.field == "state", name

    assert await _get(app_engine, tenant_id, job.id) == job
    assert await _steps(app_engine, tenant_id, job.id) == []


async def test_aj03_a_bad_wait_reason_is_refused(app_engine: AsyncEngine, seed_tenant) -> None:
    tenant_id, user_id, case_id = await _setting(app_engine, seed_tenant, "AJ-03W")
    job = await _new_job(app_engine, tenant_id, user_id, case_id)
    async with tenant_context(app_engine, tenant_id, user_id=user_id) as session:
        with pytest.raises(AgentJobInvalid) as excinfo:
            await AgentJobRepository(session).set_wait_reason(job.id, "busy")
    assert excinfo.value.field == "reason"


# ---------------------------------------------------------------------------
# AJ-04: an ended job refuses every write
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("state", sorted(ENDED_STATES))
async def test_aj04_an_ended_job_refuses_every_write(
    app_engine: AsyncEngine, seed_tenant, state: str
) -> None:
    tenant_id, user_id, case_id = await _setting(app_engine, seed_tenant, f"AJ-04-{state}")
    job = await _job_in(app_engine, tenant_id, user_id, case_id, state)

    for name in sorted(_WRITES):
        async with tenant_context(app_engine, tenant_id, user_id=user_id) as session:
            with pytest.raises(AgentJobEnded):
                await _WRITES[name](AgentJobRepository(session), job.id, user_id)

    assert await _get(app_engine, tenant_id, job.id) == job
    assert await _steps(app_engine, tenant_id, job.id) == []


async def test_aj04_a_step_of_an_ended_job_cannot_be_completed(
    app_engine: AsyncEngine, seed_tenant
) -> None:
    tenant_id, user_id, case_id = await _setting(app_engine, seed_tenant, "AJ-04S")
    job = await _job_in(app_engine, tenant_id, user_id, case_id, "running")
    async with tenant_context(app_engine, tenant_id, user_id=user_id) as session:
        repo = AgentJobRepository(session)
        step = await repo.open_step(job.id, kind="plan", now=_T1)
        await repo.stop(job.id, stopped_by=user_id, now=_T2)
    [closed] = await _steps(app_engine, tenant_id, job.id)

    async with tenant_context(app_engine, tenant_id, user_id=user_id) as session:
        with pytest.raises(AgentJobEnded):
            await AgentJobRepository(session).complete_step(
                step.id, outcome="ended", now=_T3, note="too late"
            )
    assert await _steps(app_engine, tenant_id, job.id) == [closed]
    assert (closed.outcome, closed.ended_at, closed.note) == ("stopped", _T2, None)


async def test_aj04_a_step_of_an_ended_job_takes_no_record(
    app_engine: AsyncEngine, seed_tenant
) -> None:
    tenant_id, user_id, case_id = await _setting(app_engine, seed_tenant, "AJ-04R")
    job = await _job_in(app_engine, tenant_id, user_id, case_id, "running")
    async with tenant_context(app_engine, tenant_id, user_id=user_id) as session:
        repo = AgentJobRepository(session)
        step = await repo.open_step(job.id, kind="work", now=_T1)
        await repo.stop(job.id, stopped_by=user_id, now=_T2)
    [closed] = await _steps(app_engine, tenant_id, job.id)

    async with tenant_context(app_engine, tenant_id, user_id=user_id) as session:
        with pytest.raises(AgentJobEnded):
            await AgentJobRepository(session).record_step(
                step.id, tool_calls=_CALLS, usage={"total_tokens": 9}
            )
    assert await _steps(app_engine, tenant_id, job.id) == [closed]
    assert (closed.tool_calls, closed.usage) == ([], {})


# ---------------------------------------------------------------------------
# AJ-05: steps
# ---------------------------------------------------------------------------


async def test_aj05_steps_in_order_and_completed(app_engine: AsyncEngine, seed_tenant) -> None:
    tenant_id, user_id, case_id = await _setting(app_engine, seed_tenant, "AJ-05")
    job = await _job_in(app_engine, tenant_id, user_id, case_id, "running")
    calls = [{"name": "get_case", "arguments": {"case_number": 42}}]

    async with tenant_context(app_engine, tenant_id, user_id=user_id) as session:
        repo = AgentJobRepository(session)
        plan = await repo.open_step(job.id, kind="plan", now=_T1, model="vendor/model-a")
        assert (plan.position, plan.kind, plan.is_open) == (1, "plan", True)
        assert (plan.tool_calls, plan.usage, plan.usage_estimated) == ([], {}, False)
        assert (plan.title, plan.instruction, plan.note, plan.outcome) == (None, None, None, None)

        # One open step at a time.
        with pytest.raises(AgentJobStateInvalid) as excinfo:
            await repo.open_step(job.id, kind="press", now=_T1)
        assert excinfo.value.field == "steps"

        done = await repo.complete_step(plan.id, outcome="ended", now=_T2, note="Six steps.")
        assert (done.outcome, done.ended_at, done.note) == ("ended", _T2, "Six steps.")
        assert (done.model, done.is_open) == ("vendor/model-a", False)

        # A step is completed once.
        with pytest.raises(AgentJobStateInvalid):
            await repo.complete_step(plan.id, outcome="ended", now=_T3)

        work = await repo.open_step(
            job.id, kind="work", now=_T2, title="Fees", instruction="Read the fee terms."
        )
        assert (work.position, work.title, work.instruction) == (2, "Fees", "Read the fee terms.")
        worked = await repo.complete_step(
            work.id,
            outcome="round_limit",
            now=_T3,
            note="Ended with what it had.",
            tool_calls=calls,
            model="vendor/model-b",
            usage={"tokens": 900},
            usage_estimated=True,
        )
        assert (worked.outcome, worked.tool_calls, worked.model) == (
            "round_limit",
            calls,
            "vendor/model-b",
        )
        assert (worked.usage, worked.usage_estimated) == ({"tokens": 900}, True)
        assert await repo.list_steps(job.id) == [done, worked]
        assert await repo.list_steps(uuid4()) == []


async def test_aj05_step_refusals(app_engine: AsyncEngine, seed_tenant) -> None:
    tenant_id, user_id, case_id = await _setting(app_engine, seed_tenant, "AJ-05R")
    job = await _job_in(app_engine, tenant_id, user_id, case_id, "running")

    async with tenant_context(app_engine, tenant_id, user_id=user_id) as session:
        repo = AgentJobRepository(session)
        with pytest.raises(AgentJobInvalid) as excinfo:
            await repo.open_step(job.id, kind="think", now=_T1)
        assert excinfo.value.field == "kind"
        with pytest.raises(AgentJobNotFound):
            await repo.open_step(uuid4(), kind="plan", now=_T1)
        with pytest.raises(AgentJobNotFound):
            await repo.complete_step(uuid4(), outcome="ended", now=_T1)

        step = await repo.open_step(job.id, kind="work", now=_T1)
        # ``stopped`` and ``interrupted`` are the job's to write, not a caller's.
        for outcome in ("stopped", "interrupted", "done"):
            with pytest.raises(AgentJobInvalid) as excinfo:
                await repo.complete_step(step.id, outcome=outcome, now=_T2)
            assert excinfo.value.field == "outcome"
        # No raw tool result: an entry carries a name and arguments, nothing else.
        for bad in (
            "get_case",
            [{"name": "get_case"}],
            [{"name": "get_case", "arguments": {}, "result": "CASE-0042 ..."}],
            [{"name": "", "arguments": {}}],
            [{"name": "get_case", "arguments": "42"}],
        ):
            with pytest.raises(AgentJobInvalid) as excinfo:
                await repo.complete_step(
                    step.id,
                    outcome="ended",
                    now=_T2,
                    tool_calls=bad,
                )
            assert excinfo.value.field == "tool_calls"
        with pytest.raises(AgentJobInvalid) as excinfo:
            await repo.complete_step(step.id, outcome="ended", now=_T2, usage=[1])
        assert excinfo.value.field == "usage"
        assert "A step's usage must be an object." in str(excinfo.value)
        [still_open] = await repo.list_steps(job.id)
        assert still_open == step


# ---------------------------------------------------------------------------
# AJ-06: a job's end and its open step
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("state", ["stopped", "failed", "interrupted"])
async def test_aj06_an_end_closes_the_open_step(
    app_engine: AsyncEngine, seed_tenant, state: str
) -> None:
    tenant_id, user_id, case_id = await _setting(app_engine, seed_tenant, f"AJ-06-{state}")
    job = await _job_in(app_engine, tenant_id, user_id, case_id, "running")

    async with tenant_context(app_engine, tenant_id, user_id=user_id) as session:
        repo = AgentJobRepository(session)
        first = await repo.open_step(job.id, kind="plan", now=_T1)
        first = await repo.complete_step(first.id, outcome="ended", now=_T2, note="Planned.")
        second = await repo.open_step(job.id, kind="work", now=_T2, title="Fees")
        await _WRITES[_ENDINGS[state]](repo, job.id, user_id)

    earlier, closed = await _steps(app_engine, tenant_id, job.id)
    assert earlier == first
    assert closed.id == second.id
    assert (closed.outcome, closed.ended_at, closed.note) == (state, _T3, None)
    assert (await _get(app_engine, tenant_id, job.id)).state == state


async def test_aj06_a_job_cannot_land_over_an_open_step(
    app_engine: AsyncEngine, seed_tenant
) -> None:
    tenant_id, user_id, case_id = await _setting(app_engine, seed_tenant, "AJ-06L")
    job = await _job_in(app_engine, tenant_id, user_id, case_id, "running")

    async with tenant_context(app_engine, tenant_id, user_id=user_id) as session:
        repo = AgentJobRepository(session)
        step = await repo.open_step(job.id, kind="compose", now=_T1)
        with pytest.raises(AgentJobStateInvalid) as excinfo:
            await repo.land(job.id, now=_T2)
        assert excinfo.value.field == "steps"
        await repo.complete_step(step.id, outcome="ended", now=_T2)
        assert (await repo.land(job.id, now=_T3)).state == "landed"


# ---------------------------------------------------------------------------
# AJ-11: an open step's record is written while it works (ADR-0152 §11)
# ---------------------------------------------------------------------------


async def test_aj11_an_open_steps_record_is_written_while_it_works(
    app_engine: AsyncEngine, seed_tenant
) -> None:
    tenant_id, user_id, case_id = await _setting(app_engine, seed_tenant, "AJ-11")
    job = await _job_in(app_engine, tenant_id, user_id, case_id, "running")

    async with tenant_context(app_engine, tenant_id, user_id=user_id) as session:
        repo = AgentJobRepository(session)
        step = await repo.open_step(job.id, kind="work", now=_T1, title="Fees")

        first = await repo.record_step(
            step.id, tool_calls=[], model="vendor/model-a", usage={"total_tokens": 220}
        )
        assert first.is_open
        assert (first.tool_calls, first.model) == ([], "vendor/model-a")
        assert (first.usage, first.usage_estimated) == ({"total_tokens": 220}, False)

        # A tool was called: no model is named, and the row keeps the one it holds.
        second = await repo.record_step(
            step.id, tool_calls=_CALLS, usage={"total_tokens": 550}, usage_estimated=True
        )
        assert second.is_open
        assert (second.tool_calls, second.model) == (_CALLS, "vendor/model-a")
        assert (second.usage, second.usage_estimated) == ({"total_tokens": 550}, True)
        assert (second.title, second.started_at, second.note) == ("Fees", _T1, None)
        assert await repo.list_steps(job.id) == [second]

        # Before any call has reported the row holds the tools and no usage.
        third = await repo.record_step(step.id, tool_calls=_CALLS)
        assert (third.usage, third.usage_estimated, third.model) == ({}, False, "vendor/model-a")

        done = await repo.complete_step(
            step.id,
            outcome="ended",
            now=_T2,
            note="Read.",
            tool_calls=_CALLS,
            model="vendor/model-b",
            usage={"total_tokens": 990},
        )
        assert (done.tool_calls, done.model, done.usage) == (
            _CALLS,
            "vendor/model-b",
            {"total_tokens": 990},
        )


@pytest.mark.parametrize("state", ["stopped", "failed", "interrupted"])
async def test_aj11_an_end_keeps_what_the_open_step_had_on_record(
    app_engine: AsyncEngine, seed_tenant, state: str
) -> None:
    tenant_id, user_id, case_id = await _setting(app_engine, seed_tenant, f"AJ-11-{state}")
    job = await _job_in(app_engine, tenant_id, user_id, case_id, "running")

    async with tenant_context(app_engine, tenant_id, user_id=user_id) as session:
        repo = AgentJobRepository(session)
        step = await repo.open_step(job.id, kind="work", now=_T1, title="Fees")
        await repo.record_step(
            step.id,
            tool_calls=_CALLS,
            model="vendor/model-a",
            usage={"total_tokens": 550},
            usage_estimated=True,
        )
        await _WRITES[_ENDINGS[state]](repo, job.id, user_id)

    [closed] = await _steps(app_engine, tenant_id, job.id)
    assert (closed.outcome, closed.ended_at, closed.note) == (state, _T3, None)
    assert (closed.tool_calls, closed.model) == (_CALLS, "vendor/model-a")
    assert (closed.usage, closed.usage_estimated) == ({"total_tokens": 550}, True)


async def test_aj11_record_refusals(app_engine: AsyncEngine, seed_tenant) -> None:
    tenant_id, user_id, case_id = await _setting(app_engine, seed_tenant, "AJ-11R")
    job = await _job_in(app_engine, tenant_id, user_id, case_id, "running")

    async with tenant_context(app_engine, tenant_id, user_id=user_id) as session:
        repo = AgentJobRepository(session)
        with pytest.raises(AgentJobNotFound):
            await repo.record_step(uuid4(), tool_calls=[])

        step = await repo.open_step(job.id, kind="work", now=_T1)
        # No raw tool result, while the step works as when it ends.
        for bad in (
            "get_case",
            [{"name": "get_case"}],
            [{"name": "get_case", "arguments": {}, "result": "CASE-0042 ..."}],
            [{"name": "", "arguments": {}}],
            [{"name": "get_case", "arguments": "42"}],
        ):
            with pytest.raises(AgentJobInvalid) as excinfo:
                await repo.record_step(step.id, tool_calls=bad)
            assert excinfo.value.field == "tool_calls"
        with pytest.raises(AgentJobInvalid) as excinfo:
            await repo.record_step(step.id, tool_calls=[], usage=[1])
        assert excinfo.value.field == "usage"
        [still_open] = await repo.list_steps(job.id)
        assert still_open == step

        # A step that has ended takes no record.
        done = await repo.complete_step(step.id, outcome="ended", now=_T2, tool_calls=_CALLS)
        with pytest.raises(AgentJobStateInvalid) as excinfo:
            await repo.record_step(step.id, tool_calls=[])
        assert excinfo.value.field == "steps"
        assert await repo.list_steps(job.id) == [done]


# ---------------------------------------------------------------------------
# AJ-07: the counts
# ---------------------------------------------------------------------------


async def test_aj07_counts_per_person_and_per_tenant(app_engine: AsyncEngine, seed_tenant) -> None:
    tenant_id, anna, case_id = await _setting(app_engine, seed_tenant, "AJ-07")
    ben = await _seed_user(app_engine, tenant_id, "ben@aj-07.example")
    stranger = uuid4()

    async with tenant_context(app_engine, tenant_id) as session:
        assert await AgentJobRepository(session).counts(anna) == AgentJobCounts(0, 0, 0, 0)

    for state in ("running", "running", "queued", "landed", "stopped"):
        await _job_in(app_engine, tenant_id, anna, case_id, state)
    for state in ("running", "queued", "queued", "failed", "interrupted"):
        await _job_in(app_engine, tenant_id, ben, case_id, state)

    async with tenant_context(app_engine, tenant_id) as session:
        repo = AgentJobRepository(session)
        assert await repo.counts(anna) == AgentJobCounts(
            person_running=2, person_unfinished=3, tenant_running=3, tenant_unfinished=6
        )
        assert await repo.counts(ben) == AgentJobCounts(
            person_running=1, person_unfinished=3, tenant_running=3, tenant_unfinished=6
        )
        assert await repo.counts(stranger) == AgentJobCounts(0, 0, 3, 6)


# ---------------------------------------------------------------------------
# AJ-08: the queue and the list
# ---------------------------------------------------------------------------


async def test_aj08_the_queue_is_in_arrival_order(app_engine: AsyncEngine, seed_tenant) -> None:
    tenant_id, anna, case_id = await _setting(app_engine, seed_tenant, "AJ-08")
    ben = await _seed_user(app_engine, tenant_id, "ben@aj-08.example")
    other_case = await _seed_case(app_engine, tenant_id, ben)

    # Created out of order on purpose: arrival is the moment of asking.
    third = await _new_job(app_engine, tenant_id, anna, case_id, now=_T3)
    first = await _new_job(app_engine, tenant_id, ben, other_case, now=_T1)
    second = await _new_job(app_engine, tenant_id, anna, case_id, now=_T2)
    running = await _job_in(app_engine, tenant_id, ben, other_case, "running")
    landed = await _job_in(app_engine, tenant_id, anna, case_id, "landed")

    async with tenant_context(app_engine, tenant_id) as session:
        repo = AgentJobRepository(session)
        assert [job.id for job in await repo.list_queued()] == [first.id, second.id, third.id]
        assert [job.id for job in await repo.list_running()] == [running.id]

        newest_first = [job.id for job in await repo.list_jobs()]
        assert newest_first[:3] == [third.id, second.id, first.id]
        assert set(newest_first) == {third.id, second.id, first.id, running.id, landed.id}
        assert [job.id for job in await repo.list_jobs(limit=2)] == newest_first[:2]
        assert [job.id for job in await repo.list_jobs(limit=2, offset=2)] == newest_first[2:4]

        assert {job.id for job in await repo.list_jobs(states=ENDED_STATES)} == {landed.id}
        assert {job.id for job in await repo.list_jobs(case_id=other_case)} == {
            first.id,
            running.id,
        }
        assert {job.id for job in await repo.list_jobs(requested_by=anna)} == {
            third.id,
            second.id,
            landed.id,
        }
        assert [
            job.id for job in await repo.list_jobs(states=frozenset({"queued"}), requested_by=anna)
        ] == [third.id, second.id]
        with pytest.raises(AgentJobInvalid) as excinfo:
            await repo.list_jobs(states=frozenset({"paused"}))
        assert excinfo.value.field == "states"


# ---------------------------------------------------------------------------
# AJ-09: tenant isolation
# ---------------------------------------------------------------------------


async def test_aj09_another_tenant_sees_and_writes_nothing(
    app_engine: AsyncEngine, seed_tenant
) -> None:
    tenant_a, user_a, case_a = await _setting(app_engine, seed_tenant, "AJ-09")
    tenant_b = await seed_tenant("AJ-09 B")
    user_b = await _seed_user(app_engine, tenant_b, "pm@aj-09b.example")
    case_b = await _seed_case(app_engine, tenant_b, user_b)

    queued = await _job_in(app_engine, tenant_a, user_a, case_a, "queued")
    running = await _job_in(app_engine, tenant_a, user_a, case_a, "running")
    async with tenant_context(app_engine, tenant_a, user_id=user_a) as session:
        step = await AgentJobRepository(session).open_step(running.id, kind="plan", now=_T1)
    foreign_proposal = await _seed_proposal(app_engine, tenant_a, user_a, case_a)

    async with tenant_context(app_engine, tenant_b, user_id=user_b) as session:
        repo = AgentJobRepository(session)
        # Every read.
        assert await repo.get(queued.id) is None
        assert await repo.get(running.id) is None
        assert await repo.get_by_proposal(running.proposal_id) is None
        assert await repo.list_jobs() == []
        assert await repo.list_jobs(case_id=case_a) == []
        assert await repo.list_jobs(requested_by=user_a) == []
        assert await repo.list_queued() == []
        assert await repo.list_running() == []
        assert await repo.list_steps(running.id) == []
        assert await repo.counts(user_a) == AgentJobCounts(0, 0, 0, 0)
        # Every write.
        for name in sorted(_WRITES):
            for job in (queued, running):
                with pytest.raises(AgentJobNotFound):
                    await _WRITES[name](repo, job.id, user_b)
        with pytest.raises(AgentJobNotFound):
            await repo.complete_step(step.id, outcome="ended", now=_T2)
        with pytest.raises(AgentJobNotFound):
            await repo.record_step(step.id, tool_calls=_CALLS)
        # A package of another tenant is no package here.
        with pytest.raises(AgentJobInvalid) as excinfo:
            await repo.create(
                case_id=case_b,
                proposal_id=foreign_proposal,
                requested_by=user_b,
                ask=_ASK,
                limits=_LIMITS,
                now=_T0,
            )
        assert excinfo.value.field == "proposal_id"

    assert await _get(app_engine, tenant_a, queued.id) == queued
    assert await _get(app_engine, tenant_a, running.id) == running
    assert await _steps(app_engine, tenant_a, running.id) == [step]


# ---------------------------------------------------------------------------
# AJ-10: nothing of a job enters audit_log
# ---------------------------------------------------------------------------


async def test_aj10_no_audit_image_of_a_job(
    app_engine: AsyncEngine, superuser_engine: AsyncEngine, seed_tenant
) -> None:
    tenant_id, user_id, case_id = await _setting(app_engine, seed_tenant, "AJ-10")
    job = await _job_in(app_engine, tenant_id, user_id, case_id, "running")
    async with tenant_context(app_engine, tenant_id, user_id=user_id) as session:
        repo = AgentJobRepository(session)
        step = await repo.open_step(job.id, kind="plan", now=_T1)
        await repo.complete_step(step.id, outcome="ended", now=_T2, note="Planned.")
        await repo.land(job.id, now=_T3)

    async with superuser_engine.connect() as conn:
        count = (
            await conn.execute(
                text(
                    "SELECT COUNT(*) FROM audit_log "
                    "WHERE table_name IN ('agent_jobs', 'agent_job_steps')"
                )
            )
        ).scalar_one()
    assert count == 0


# ---------------------------------------------------------------------------
# AJ-12: what a list of jobs reads beside the jobs
# ---------------------------------------------------------------------------


async def test_aj12_the_steps_of_several_jobs_as_marks(
    app_engine: AsyncEngine, seed_tenant
) -> None:
    tenant_id, user_id, case_id = await _setting(app_engine, seed_tenant, "AJ-12")
    first = await _job_in(app_engine, tenant_id, user_id, case_id, "running")
    second = await _job_in(app_engine, tenant_id, user_id, case_id, "running")
    idle = await _job_in(app_engine, tenant_id, user_id, case_id, "running")
    async with tenant_context(app_engine, tenant_id, user_id=user_id) as session:
        repo = AgentJobRepository(session)
        plan = await repo.open_step(first.id, kind="plan", now=_T1)
        await repo.complete_step(
            plan.id, outcome="ended", now=_T2, note="Planned.", tool_calls=_CALLS
        )
        await repo.open_step(
            first.id, kind="work", now=_T2, title="Read the reports", instruction="Read."
        )
        await repo.open_step(second.id, kind="plan", now=_T1)

    async with tenant_context(app_engine, tenant_id) as session:
        repo = AgentJobRepository(session)
        marks = await repo.list_step_marks([second.id, first.id, idle.id, first.id, uuid4()])
        assert await repo.list_step_marks([]) == []

    assert [mark for mark in marks if mark.job_id == first.id] == [
        AgentJobStepMark(
            job_id=first.id, position=1, kind="plan", title=None, outcome="ended", ended_at=_T2
        ),
        AgentJobStepMark(
            job_id=first.id,
            position=2,
            kind="work",
            title="Read the reports",
            outcome=None,
            ended_at=None,
        ),
    ]
    assert [
        (mark.position, mark.kind, mark.is_open) for mark in marks if mark.job_id == second.id
    ] == [(1, "plan", True)]
    assert len(marks) == 3
    # A job's marks stand together: the read is ordered by job, then by position.
    assert [mark.job_id for mark in marks] == sorted(mark.job_id for mark in marks)


async def test_aj12_the_cases_that_have_a_job(app_engine: AsyncEngine, seed_tenant) -> None:
    tenant_id, user_id, case_id = await _setting(app_engine, seed_tenant, "AJ-12b")
    second_case = await _seed_case(app_engine, tenant_id, user_id)
    without_a_job = await _seed_case(app_engine, tenant_id, user_id)
    async with tenant_context(app_engine, tenant_id) as session:
        assert await AgentJobRepository(session).list_job_cases() == []

    await _new_job(app_engine, tenant_id, user_id, case_id)
    await _new_job(app_engine, tenant_id, user_id, second_case)
    await _job_in(app_engine, tenant_id, user_id, second_case, "landed")

    async with tenant_context(app_engine, tenant_id) as session:
        cases = await AgentJobRepository(session).list_job_cases()
        numbers = {case.id: case.case_number for case in await CaseRepository(session).list_cases()}
    # The highest number first; a case is named once however many jobs it has.
    assert cases == [
        AgentJobCaseMark(case_id=second_case, case_number=numbers[second_case], title="Case"),
        AgentJobCaseMark(case_id=case_id, case_number=numbers[case_id], title="Case"),
    ]
    assert numbers[second_case] > numbers[case_id]
    assert without_a_job not in {case.case_id for case in cases}


async def test_aj12_how_many_items_each_package_holds(app_engine: AsyncEngine, seed_tenant) -> None:
    tenant_id, user_id, case_id = await _setting(app_engine, seed_tenant, "AJ-12c")
    landed = await _new_job(app_engine, tenant_id, user_id, case_id)
    requested = await _new_job(app_engine, tenant_id, user_id, case_id)
    items = [
        {"kind": "point", "status": "pending", "fields": {"text": "Ask the GP"}},
        {"kind": "point", "status": "pending", "fields": {"text": "Check the fee"}},
    ]
    async with tenant_context(app_engine, tenant_id, user_id=user_id) as session:
        proposals = CaseProposalRepository(session)
        await proposals.land(landed.proposal_id, items=items, now=_T2)
        # A resolved item stays in its package: the count is the one it landed with.
        await proposals.resolve_item(landed.proposal_id, index=0, status="discarded", now=_T3)

    async with tenant_context(app_engine, tenant_id) as session:
        repo = AgentJobRepository(session)
        held = await repo.package_item_counts([landed.id, requested.id, landed.id, uuid4()])
        assert await repo.package_item_counts([]) == {}
    assert held == {landed.id: 2, requested.id: 0}


async def test_aj12_another_tenant_reads_none_of_it(app_engine: AsyncEngine, seed_tenant) -> None:
    tenant_a, user_a, case_a = await _setting(app_engine, seed_tenant, "AJ-12d")
    tenant_b = await seed_tenant("AJ-12d B")
    job = await _job_in(app_engine, tenant_a, user_a, case_a, "running")
    async with tenant_context(app_engine, tenant_a, user_id=user_a) as session:
        await AgentJobRepository(session).open_step(job.id, kind="plan", now=_T1)

    async with tenant_context(app_engine, tenant_b) as session:
        repo = AgentJobRepository(session)
        assert await repo.list_step_marks([job.id]) == []
        assert await repo.list_job_cases() == []
        assert await repo.package_item_counts([job.id]) == {}
    async with tenant_context(app_engine, tenant_a) as session:
        repo = AgentJobRepository(session)
        assert len(await repo.list_step_marks([job.id])) == 1
        assert [case.case_id for case in await repo.list_job_cases()] == [case_a]
        assert await repo.package_item_counts([job.id]) == {job.id: 0}
