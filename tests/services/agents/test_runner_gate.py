# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (c) 2025-2026 Sönke Pinkernelle

"""Jobs' steps and live turns at a real turn gate (ADR-0152 §3.1, §4.5, §8.1, §14 "the order").

The runner drives :func:`services.agents.job.run_job` here, with a record in
memory and a core whose turns pass a :class:`services.turn_gate.TurnGate` of
the test's own the way ``AIServiceCore.stream_response`` passes the
process's: queued under the turn's key, admitted, released when it ends.
A turn lasts until the test ends it, so what overlaps is observed, not
timed. A stopped job's turn is closed: it gives its place back at once, and
one that still waits for a place leaves the gate.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Callable, Sequence
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any
from uuid import UUID, uuid4

from services.agents.admission import AdmissionLimits, JobRef, WaitReason
from services.agents.job import CaseFile, JobFacts, Standing, run_job
from services.agents.job_limits import JobLimits
from services.agents.limits import MAX_RUNNING_JOBS_PER_PERSON
from services.agents.plan import PLAN_TOOL_NAME
from services.agents.press import PressFound
from services.agents.runner import Runner
from services.agents.stop import StopOutcome
from services.ai_models import Conversation
from services.ai_usage import CallUsage
from services.cases.proposals import PROPOSAL_TOOL_NAME
from services.turn_gate import (
    DEFAULT_TURN_CONCURRENCY_LIMIT,
    MIN_TURN_CONCURRENCY_LIMIT,
    SHARED_KEY,
    TurnGate,
    TurnKey,
)

_T0 = datetime(2026, 12, 30, 9, 0, tzinfo=UTC)
_LIMITS = AdmissionLimits.for_machine(
    tenant_running=MAX_RUNNING_JOBS_PER_PERSON, machine_running=MAX_RUNNING_JOBS_PER_PERSON
)
_USAGE = CallUsage(prompt_tokens=10, completion_tokens=1, estimated=False)


def _steps(count: int) -> list[dict[str, str]]:
    return [{"title": f"Step {n}", "instruction": f"Do part {n}."} for n in range(1, count + 1)]


class _Clock:
    def __init__(self) -> None:
        self._now = _T0

    def __call__(self) -> datetime:
        self._now += timedelta(seconds=1)
        return self._now


class _Record:
    """A job's record that takes every write and keeps nothing."""

    async def facts(self) -> JobFacts:
        return JobFacts(
            ask="Prepare the general meeting of fund X",
            case_number=31,
            case_title="General meeting of fund X",
            limits=JobLimits.current().to_record(),
            started_at=_T0,
        )

    async def standing(self) -> Standing:
        return Standing(case_open=True, requester_active=True)

    async def case_file(self, *, now: datetime) -> CaseFile:
        return CaseFile(
            text="The question\n  CASE-0031 — General meeting of fund X", live_threads={}
        )

    async def resolve_llm(self) -> Any:
        return SimpleNamespace(model="model/asked")

    def tool_context(self) -> Any:
        return object()

    async def open_step(self, **_: Any) -> UUID:
        return uuid4()

    async def complete_step(self, step_id: UUID, **_: Any) -> None:
        return None

    async def record_step(self, step_id: UUID, **_: Any) -> None:
        return None

    async def store_plan(self, plan: dict[str, Any]) -> None:
        return None

    async def record_usage(self, **_: Any) -> None:
        return None

    async def land(self, **_: Any) -> None:
        return None

    async def fail(self, **_: Any) -> None:
        return None


class _Started:
    """The queue's store: every job is still queued when its place comes."""

    async def file(self, **_: Any) -> Any:
        raise AssertionError("no start is filed here")

    async def begin(self, job: JobRef, *, now: datetime) -> bool:
        return True

    async def fail(self, job: JobRef, *, reason: str, now: datetime) -> None:
        raise AssertionError("no run raises here")

    async def set_reasons(
        self, tenant_id: UUID, reasons: Sequence[tuple[UUID, WaitReason]]
    ) -> frozenset[UUID]:
        return frozenset()


class _Stoppable(_Started):
    """The queue's store of a job that is stopped: its end is on record before its run's."""

    def __init__(self) -> None:
        self.stopped: list[UUID] = []

    async def stop(
        self, *, tenant_id: UUID, job_id: UUID, stopped_by: UUID, now: datetime
    ) -> StopOutcome:
        self.stopped.append(job_id)
        return "stopped"

    async def fail(self, job: JobRef, *, reason: str, now: datetime) -> None:
        assert job.job_id in self.stopped


async def _no_press(query: str) -> PressFound:
    return PressFound()


class _GatedCore:
    """A core whose turns pass a real gate, as ``stream_response`` does, and last until told."""

    def __init__(self, gate: TurnGate, *, steps: int = 1) -> None:
        self._gate = gate
        self._steps = steps
        self._ends: list[tuple[Any, asyncio.Event]] = []
        self.entered: list[Any] = []
        self.inside: list[Any] = []

    def get_system_prompt(self) -> str:
        return "SOUL"

    async def run_synthesis(self, **kwargs: Any) -> Any:
        if kwargs["tool"]["function"]["name"] == PLAN_TOOL_NAME:
            name = PLAN_TOOL_NAME
            arguments: dict[str, Any] = {"steps": _steps(self._steps), "press_queries": []}
        else:
            name, arguments = PROPOSAL_TOOL_NAME, {"items": []}
        return SimpleNamespace(
            tool_calls=[{"name": name, "arguments": arguments, "id": "call_1"}],
            raw_text="",
            model="model/one-shot",
            usage=_USAGE,
        )

    async def stream_response(
        self,
        conversation: Conversation,
        system_prompt: str = "",
        *,
        turn_key: TurnKey | None = None,
        **_: Any,
    ) -> AsyncIterator[Any]:
        key = turn_key or SHARED_KEY
        ticket = self._gate.enqueue(key)
        try:
            while not ticket.admitted:
                await ticket.wait_for_change()
            end = asyncio.Event()
            self._ends.append((key, end))
            self.entered.append(key)
            self.inside.append(key)
            try:
                await end.wait()
            finally:
                self.inside.remove(key)
            yield SimpleNamespace(event_type="call_usage", payload={"usage": _USAGE, "model": "m"})
            yield SimpleNamespace(
                event_type="stream_finished",
                payload={"message": SimpleNamespace(content="Done."), "iterations": 1},
            )
        finally:
            ticket.release()

    def end(self, key: Any) -> None:
        """End the oldest turn of ``key`` that is still inside."""
        for position, (held, end) in enumerate(self._ends):
            if held == key and not end.is_set():
                end.set()
                del self._ends[position]
                return
        raise AssertionError("no turn of this key is inside")


async def _until(condition: Callable[[], bool]) -> None:
    for _ in range(500):
        if condition():
            return
        await asyncio.sleep(0)
    raise AssertionError("the turns did not get there")


async def _settled() -> None:
    for _ in range(100):
        await asyncio.sleep(0)


async def _live_turn(core: _GatedCore, key: TurnKey) -> None:
    """A person's own turn: it passes the gate under the key without a job."""
    async for _ in core.stream_response(Conversation(), "SOUL", turn_key=key):
        pass


def _job(tenant: UUID, person: UUID) -> JobRef:
    return JobRef(job_id=uuid4(), tenant_id=tenant, requested_by=person)


def _key(job: JobRef) -> TurnKey:
    return TurnKey(tenant_id=job.tenant_id, user_id=job.requested_by, job_id=job.job_id)


def _person(job: JobRef) -> TurnKey:
    return TurnKey(tenant_id=job.tenant_id, user_id=job.requested_by)


@asynccontextmanager
async def _runner(core: _GatedCore, store: _Started | None = None) -> AsyncIterator[Runner]:
    clock = _Clock()

    async def run(job: JobRef) -> object:
        return await run_job(
            job, store=_Record(), core=core, press=_no_press, tools=frozenset(), clock=clock
        )

    runner = Runner(store=store or _Started(), run=run, limits=_LIMITS, clock=clock)
    try:
        yield runner
    finally:
        await runner.close()


async def test_a_jobs_step_and_its_owners_live_turn_overlap() -> None:
    core = _GatedCore(TurnGate(DEFAULT_TURN_CONCURRENCY_LIMIT))
    async with _runner(core) as runner:
        job = _job(uuid4(), uuid4())
        await runner.take(job, None)
        await _until(lambda: core.inside == [_key(job)])

        live = asyncio.create_task(_live_turn(core, _person(job)))
        await _until(lambda: len(core.inside) == 2)
        assert core.inside == [_key(job), _person(job)]

        core.end(_person(job))
        await live
        core.end(_key(job))
        await runner.idle()
        assert core.inside == []


async def test_the_steps_of_two_jobs_of_one_person_overlap() -> None:
    core = _GatedCore(TurnGate(DEFAULT_TURN_CONCURRENCY_LIMIT))
    async with _runner(core) as runner:
        tenant, person = uuid4(), uuid4()
        first, second = _job(tenant, person), _job(tenant, person)
        await runner.take(first, None)
        await runner.take(second, None)
        await _until(lambda: len(core.inside) == 2)
        assert set(core.inside) == {_key(first), _key(second)}

        core.end(_key(first))
        core.end(_key(second))
        await runner.idle()


async def test_the_steps_of_one_job_do_not_overlap() -> None:
    core = _GatedCore(TurnGate(DEFAULT_TURN_CONCURRENCY_LIMIT), steps=2)
    async with _runner(core) as runner:
        job = _job(uuid4(), uuid4())
        await runner.take(job, None)
        await _until(lambda: core.inside == [_key(job)])
        await _settled()
        assert core.entered == [_key(job)]

        core.end(_key(job))
        await _until(lambda: core.entered == [_key(job), _key(job)])
        assert core.inside == [_key(job)]

        core.end(_key(job))
        await runner.idle()
        assert core.entered == [_key(job), _key(job)]


async def test_a_job_gives_its_place_in_the_gate_back_after_every_step() -> None:
    """A live turn that finds the ceiling reached waits for one step, not for the job (§4.5)."""
    core = _GatedCore(TurnGate(MIN_TURN_CONCURRENCY_LIMIT), steps=2)
    async with _runner(core) as runner:
        job = _job(uuid4(), uuid4())
        someone = TurnKey(tenant_id=uuid4(), user_id=uuid4())
        await runner.take(job, None)
        await _until(lambda: core.inside == [_key(job)])

        live = asyncio.create_task(_live_turn(core, someone))
        await _settled()
        assert core.entered == [_key(job)]

        core.end(_key(job))
        await _until(lambda: len(core.entered) == 2)
        assert core.entered == [_key(job), someone]
        assert core.inside == [someone]

        core.end(someone)
        await live
        await _until(lambda: core.inside == [_key(job)])
        core.end(_key(job))
        await runner.idle()
        assert core.entered == [_key(job), someone, _key(job)]


# ---------------------------------------------------------------------------
# The stop closes the turn (ADR-0152 §8.1)
# ---------------------------------------------------------------------------


async def _stop(runner: Runner, job: JobRef) -> StopOutcome:
    return await runner.stop(
        tenant_id=job.tenant_id, job_id=job.job_id, stopped_by=job.requested_by
    )


async def test_a_job_stopped_while_its_step_streams_gives_its_place_in_the_gate_back() -> None:
    gate = TurnGate(MIN_TURN_CONCURRENCY_LIMIT)
    core = _GatedCore(gate, steps=2)
    async with _runner(core, _Stoppable()) as runner:
        job = _job(uuid4(), uuid4())
        someone = TurnKey(tenant_id=uuid4(), user_id=uuid4())
        await runner.take(job, None)
        await _until(lambda: core.inside == [_key(job)])
        live = asyncio.create_task(_live_turn(core, someone))
        await _settled()
        assert core.entered == [_key(job)]

        assert await _stop(runner, job) == "stopped"
        await _until(lambda: core.inside == [someone])
        core.end(someone)
        await asyncio.wait_for(live, timeout=5)
        await asyncio.wait_for(runner.idle(), timeout=5)
        assert core.entered == [_key(job), someone]
        assert gate.stats().keys == 0


async def test_a_job_stopped_while_its_step_waits_for_a_place_leaves_the_gate() -> None:
    gate = TurnGate(MIN_TURN_CONCURRENCY_LIMIT)
    core = _GatedCore(gate)
    async with _runner(core, _Stoppable()) as runner:
        job = _job(uuid4(), uuid4())
        someone = TurnKey(tenant_id=uuid4(), user_id=uuid4())
        live = asyncio.create_task(_live_turn(core, someone))
        await _until(lambda: core.inside == [someone])
        await runner.take(job, None)
        await _until(lambda: gate.stats().waiting == 1)

        assert await _stop(runner, job) == "stopped"
        await asyncio.wait_for(runner.idle(), timeout=5)
        assert gate.stats().waiting == 0
        assert core.entered == [someone]
        core.end(someone)
        await asyncio.wait_for(live, timeout=5)
        assert gate.stats().keys == 0
