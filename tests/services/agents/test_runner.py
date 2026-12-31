# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (c) 2025-2026 Sönke Pinkernelle

"""The queue against a store in memory and runs the test ends (ADR-0152 §3.3, §4.4, §8.1, §8.6).

``Runner`` is the rule: which filed job starts now, which waits and why,
what the record is told, that a place is free again whenever a run has
ended, and what a stop does to a run and to the queue. No database and no model is touched here; ``test_queue_store.py``
proves the adapter, ``test_runner_gate.py`` the order of the turns.

The person's limits are read from their module. The tenant's and the
machine's are settings; the tests pass small ones of their own.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncIterator, Callable, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest

from services.agents.admission import AdmissionLimits, JobRef, WaitReason
from services.agents.limits import MAX_RUNNING_JOBS_PER_PERSON
from services.agents.runner import QUEUE_RETRY_SECONDS, Runner
from services.agents.start import StartFiled, StartRefused
from services.agents.stop import StopOutcome
from services.agents.wording import ASK_MISSING_TEXT, STEP_FAILED_REASON

_T0 = datetime(2026, 12, 30, 9, 0, tzinfo=UTC)
_ASK = "Prepare the general meeting of fund X"
_MARKER = "FUND-X-HOLDING"

# The tests' own settings: room for every person and tenant unless a test
# narrows one of them.
_ROOMY = MAX_RUNNING_JOBS_PER_PERSON * 4


def _limits(*, tenant: int = _ROOMY, machine: int = _ROOMY) -> AdmissionLimits:
    return AdmissionLimits.for_machine(tenant_running=tenant, machine_running=machine)


def _job(tenant: UUID | None = None, person: UUID | None = None) -> JobRef:
    return JobRef(job_id=uuid4(), tenant_id=tenant or uuid4(), requested_by=person or uuid4())


class _Clock:
    """Each reading is one second after the one before."""

    def __init__(self) -> None:
        self._now = _T0

    def __call__(self) -> datetime:
        self._now += timedelta(seconds=1)
        return self._now


@dataclass
class _Db:
    """The queue's store in memory: it answers as told and remembers what it was asked."""

    log: list[str] = field(default_factory=list)
    not_queued: set[UUID] = field(default_factory=set)
    begin_errors: list[Exception] = field(default_factory=list)
    reason_errors: list[Exception] = field(default_factory=list)
    fail_errors: list[Exception] = field(default_factory=list)
    refusal: StartRefused | None = None
    hold_begin: asyncio.Event | None = None
    hold_file: asyncio.Event | None = None
    on_reasons: Callable[[], None] | None = None
    filed_reason: WaitReason | None = None
    filed: list[dict[str, object]] = field(default_factory=list)
    began: list[tuple[UUID, datetime]] = field(default_factory=list)
    failed: list[tuple[UUID, str]] = field(default_factory=list)
    stop_answer: StopOutcome = "stopped"
    stop_errors: list[Exception] = field(default_factory=list)
    hold_stop: asyncio.Event | None = None
    stops: list[tuple[UUID, UUID, UUID, datetime]] = field(default_factory=list)
    reasons: list[tuple[UUID, tuple[tuple[UUID, WaitReason], ...]]] = field(default_factory=list)

    async def file(
        self,
        *,
        tenant_id: UUID,
        case_id: UUID,
        requested_by: UUID,
        ask: str,
        now: datetime,
        limits: AdmissionLimits,
        machine_running: int,
    ) -> StartFiled | StartRefused:
        self.filed.append(
            {
                "tenant_id": tenant_id,
                "case_id": case_id,
                "requested_by": requested_by,
                "ask": ask,
                "now": now,
                "limits": limits,
                "machine_running": machine_running,
            }
        )
        if self.hold_file is not None:
            await self.hold_file.wait()
        if self.refusal is not None:
            return self.refusal
        return StartFiled(
            job=JobRef(job_id=uuid4(), tenant_id=tenant_id, requested_by=requested_by),
            case_id=case_id,
            proposal_id=uuid4(),
            reason=self.filed_reason,
            reopened=False,
        )

    async def begin(self, job: JobRef, *, now: datetime) -> bool:
        await asyncio.sleep(0)
        if self.hold_begin is not None:
            await self.hold_begin.wait()
        if self.begin_errors:
            raise self.begin_errors.pop(0)
        if job.job_id in self.not_queued:
            return False
        self.began.append((job.job_id, now))
        self.log.append(f"begin:{job.job_id}")
        return True

    async def fail(self, job: JobRef, *, reason: str, now: datetime) -> None:
        await asyncio.sleep(0)
        self.log.append(f"fail:{job.job_id}")
        if self.fail_errors:
            raise self.fail_errors.pop(0)
        self.failed.append((job.job_id, reason))

    async def stop(
        self, *, tenant_id: UUID, job_id: UUID, stopped_by: UUID, now: datetime
    ) -> StopOutcome:
        await asyncio.sleep(0)
        if self.hold_stop is not None:
            await self.hold_stop.wait()
        if self.stop_errors:
            raise self.stop_errors.pop(0)
        self.log.append(f"stop:{job_id}")
        self.stops.append((tenant_id, job_id, stopped_by, now))
        if self.stop_answer == "stopped":
            self.not_queued.add(job_id)
        return self.stop_answer

    async def set_reasons(
        self, tenant_id: UUID, reasons: Sequence[tuple[UUID, WaitReason]]
    ) -> frozenset[UUID]:
        if self.on_reasons is not None:
            self.on_reasons()
        await asyncio.sleep(0)
        if self.reason_errors:
            raise self.reason_errors.pop(0)
        self.reasons.append((tenant_id, tuple(reasons)))
        return frozenset(job_id for job_id, _ in reasons if job_id in self.not_queued)

    def written(self) -> list[tuple[UUID, WaitReason]]:
        """Every reason written so far, in order."""
        return [pair for _, pairs in self.reasons for pair in pairs]


class _Runs:
    """Runs that last until the test ends them."""

    def __init__(self, db: _Db) -> None:
        self._db = db
        self._ends: dict[UUID, asyncio.Event] = {}
        self.started: list[UUID] = []
        self.cancelled: list[UUID] = []
        self.errors: dict[UUID, Exception] = {}

    def _end(self, job_id: UUID) -> asyncio.Event:
        return self._ends.setdefault(job_id, asyncio.Event())

    async def __call__(self, job: JobRef) -> None:
        self.started.append(job.job_id)
        self._db.log.append(f"run:{job.job_id}")
        try:
            await self._end(job.job_id).wait()
        except asyncio.CancelledError:
            self._db.log.append(f"cancelled:{job.job_id}")
            self.cancelled.append(job.job_id)
            raise
        if job.job_id in self.errors:
            raise self.errors[job.job_id]

    def end(self, job: JobRef) -> None:
        self._end(job.job_id).set()


async def _until(condition: Callable[[], bool]) -> None:
    """Let the loop turn until ``condition`` holds; the fakes need no more than a few turns."""
    for _ in range(200):
        if condition():
            return
        await asyncio.sleep(0)
    raise AssertionError("the queue did not get there")


async def _settled() -> None:
    """Let the loop turn long enough for anything that could still happen."""
    for _ in range(50):
        await asyncio.sleep(0)


@asynccontextmanager
async def _queue(
    limits: AdmissionLimits | None = None, db: _Db | None = None
) -> AsyncIterator[tuple[Runner, _Db, _Runs]]:
    store = _Db() if db is None else db
    runs = _Runs(store)
    runner = Runner(store=store, run=runs, limits=limits or _limits(), clock=_Clock())
    try:
        yield runner, store, runs
    finally:
        # A test that failed may have left a write waiting; the close lets it end.
        for hold in (store.hold_begin, store.hold_file, store.hold_stop):
            if hold is not None:
                hold.set()
        await runner.close()


def _ids(jobs: Sequence[JobRef]) -> list[UUID]:
    return [job.job_id for job in jobs]


# ---------------------------------------------------------------------------
# A job that may run
# ---------------------------------------------------------------------------


async def test_a_job_that_may_run_starts_at_once() -> None:
    async with _queue() as (runner, db, runs):
        job = _job()
        await runner.take(job, None)
        await _until(lambda: runs.started == [job.job_id])
        assert runner.running == (job,)
        assert runner.waiting == ()
        assert [job_id for job_id, _ in db.began] == [job.job_id]
        assert db.reasons == []


async def test_a_job_is_recorded_as_running_before_its_run_begins() -> None:
    async with _queue() as (runner, db, runs):
        job = _job()
        await runner.take(job, None)
        await _until(lambda: bool(runs.started))
        assert db.log == [f"begin:{job.job_id}", f"run:{job.job_id}"]
        assert db.began[0][1] > _T0


async def test_a_job_is_taken_once() -> None:
    async with _queue() as (runner, db, runs):
        job = _job()
        await runner.take(job, None)
        await runner.take(job, None)
        await _settled()
        assert runs.started == [job.job_id]
        assert len(db.began) == 1


# ---------------------------------------------------------------------------
# The start hands the job over
# ---------------------------------------------------------------------------


async def test_a_filed_start_is_taken_and_runs() -> None:
    async with _queue() as (runner, db, runs):
        tenant, case, person = uuid4(), uuid4(), uuid4()
        outcome = await runner.start(tenant_id=tenant, case_id=case, requested_by=person, ask=_ASK)
        assert isinstance(outcome, StartFiled)
        await _until(lambda: runs.started == [outcome.job.job_id])
        assert runner.running == (outcome.job,)
        asked = db.filed[0]
        assert (asked["tenant_id"], asked["case_id"], asked["requested_by"]) == (
            tenant,
            case,
            person,
        )
        assert asked["ask"] == _ASK
        assert asked["now"] > _T0


async def test_a_start_is_judged_with_the_runners_limits_and_its_tally() -> None:
    limits = _limits(machine=2)
    async with _queue(limits) as (runner, db, _):
        for _ in range(3):
            await runner.start(tenant_id=uuid4(), case_id=uuid4(), requested_by=uuid4(), ask=_ASK)
        assert [asked["limits"] for asked in db.filed] == [limits] * 3
        assert [asked["machine_running"] for asked in db.filed] == [0, 1, 2]


async def test_a_refused_start_takes_nothing() -> None:
    refusal = StartRefused("ask", ASK_MISSING_TEXT)
    async with _queue(db=_Db(refusal=refusal)) as (runner, db, runs):
        outcome = await runner.start(
            tenant_id=uuid4(), case_id=uuid4(), requested_by=uuid4(), ask=" "
        )
        await _settled()
        assert outcome is refusal
        assert runner.running == ()
        assert runner.waiting == ()
        assert db.began == []
        assert runs.started == []


async def test_a_job_filed_with_the_reason_the_queue_finds_is_not_written_again() -> None:
    async with _queue(_limits(machine=1), _Db(filed_reason="machine")) as (runner, db, _):
        await runner.take(_job(), None)
        outcome = await runner.start(
            tenant_id=uuid4(), case_id=uuid4(), requested_by=uuid4(), ask=_ASK
        )
        assert isinstance(outcome, StartFiled)
        assert runner.waiting == ((outcome.job, "machine"),)
        assert db.reasons == []


# ---------------------------------------------------------------------------
# The three reasons (ADR-0152 §14, the order)
# ---------------------------------------------------------------------------


async def test_a_persons_job_past_the_persons_limit_waits_with_the_persons_reason() -> None:
    """With three running, the fourth is queued with the person's reason (ADR-0152 §3.3)."""
    async with _queue() as (runner, db, runs):
        tenant, person = uuid4(), uuid4()
        first = [_job(tenant, person) for _ in range(MAX_RUNNING_JOBS_PER_PERSON)]
        for job in first:
            await runner.take(job, None)
        one_more = _job(tenant, person)
        await runner.take(one_more, None)
        await _settled()
        assert runner.running == tuple(first)
        assert runner.waiting == ((one_more, "person"),)
        assert db.reasons == [(tenant, ((one_more.job_id, "person"),))]
        assert runs.started == _ids(first)


async def test_a_tenants_job_past_its_limit_waits_with_the_tenants_reason() -> None:
    async with _queue(_limits(tenant=2)) as (runner, db, _):
        tenant = uuid4()
        first = [_job(tenant) for _ in range(2)]
        for job in first:
            await runner.take(job, None)
        one_more = _job(tenant)
        await runner.take(one_more, None)
        assert runner.running == tuple(first)
        assert runner.waiting == ((one_more, "tenant"),)
        assert db.reasons == [(tenant, ((one_more.job_id, "tenant"),))]


async def test_a_job_past_the_machines_limit_waits_with_the_machines_reason() -> None:
    async with _queue(_limits(machine=2)) as (runner, db, _):
        first = [_job() for _ in range(2)]
        for job in first:
            await runner.take(job, None)
        one_more = _job()
        await runner.take(one_more, None)
        assert runner.running == tuple(first)
        assert runner.waiting == ((one_more, "machine"),)
        assert db.reasons == [(one_more.tenant_id, ((one_more.job_id, "machine"),))]


async def test_with_the_machine_at_zero_every_job_waits_with_the_machines_reason() -> None:
    """After a restart with agents off on the machine, queued jobs wait (ADR-0152 §4.2)."""
    async with _queue(_limits(machine=0)) as (runner, db, runs):
        jobs = [_job(), _job()]
        for job in jobs:
            await runner.take(job, None)
        await _settled()
        assert runner.running == ()
        assert runner.waiting == tuple((job, "machine") for job in jobs)
        assert runs.started == []
        assert db.began == []


async def test_a_job_that_waits_for_its_persons_limit_does_not_hold_up_the_next_in_line() -> None:
    async with _queue() as (runner, _, runs):
        tenant, person = uuid4(), uuid4()
        for _ in range(MAX_RUNNING_JOBS_PER_PERSON):
            await runner.take(_job(tenant, person), None)
        held = _job(tenant, person)
        await runner.take(held, None)
        other = _job(tenant)
        await runner.take(other, None)
        await _until(lambda: other.job_id in runs.started)
        assert runner.waiting == ((held, "person"),)


# ---------------------------------------------------------------------------
# A place frees
# ---------------------------------------------------------------------------


async def test_when_a_place_frees_the_waiting_jobs_start_in_arrival_order() -> None:
    async with _queue(_limits(machine=1)) as (runner, _, runs):
        first, second, third = _job(), _job(), _job()
        for job in (first, second, third):
            await runner.take(job, None)
        await _until(lambda: runs.started == [first.job_id])
        assert _ids([job for job, _ in runner.waiting]) == _ids([second, third])

        runs.end(first)
        await _until(lambda: runs.started == _ids([first, second]))
        assert runner.running == (second,)
        assert runner.waiting == ((third, "machine"),)

        runs.end(second)
        await _until(lambda: runs.started == _ids([first, second, third]))
        assert runner.running == (third,)
        assert runner.waiting == ()


async def test_a_reason_that_changes_is_rewritten_and_one_that_does_not_is_not() -> None:
    async with _queue(_limits(tenant=1, machine=1)) as (runner, db, runs):
        tenant = uuid4()
        running = _job()
        next_of_tenant, later_of_tenant = _job(tenant), _job(tenant)
        elsewhere = _job()
        for job in (running, next_of_tenant, later_of_tenant, elsewhere):
            await runner.take(job, None)
        assert db.written() == [
            (next_of_tenant.job_id, "machine"),
            (later_of_tenant.job_id, "machine"),
            (elsewhere.job_id, "machine"),
        ]

        runs.end(running)
        await _until(lambda: next_of_tenant.job_id in runs.started)
        await _settled()
        assert db.written()[3:] == [(later_of_tenant.job_id, "tenant")]
        assert runner.waiting == ((later_of_tenant, "tenant"), (elsewhere, "machine"))


async def test_the_reasons_of_one_pass_are_written_in_one_call_per_tenant() -> None:
    async with _queue(_limits(tenant=1, machine=2)) as (runner, db, runs):
        tenant_a, tenant_c = uuid4(), uuid4()
        of_c, other = _job(tenant_c), _job()
        a1, a2, c1, a3 = _job(tenant_a), _job(tenant_a), _job(tenant_c), _job(tenant_a)
        for job in (of_c, other, a1, a2, c1, a3):
            await runner.take(job, None)
        assert runner.waiting == ((a1, "machine"), (a2, "machine"), (c1, "tenant"), (a3, "machine"))
        del db.reasons[:]

        # The place of tenant C's job goes to tenant A: two of A's jobs now
        # wait for their tenant, and C's waits for the machine.
        runs.end(of_c)
        await _until(lambda: a1.job_id in runs.started)
        await _settled()
        assert db.reasons == [
            (tenant_a, ((a2.job_id, "tenant"), (a3.job_id, "tenant"))),
            (tenant_c, ((c1.job_id, "machine"),)),
        ]


# ---------------------------------------------------------------------------
# The tally
# ---------------------------------------------------------------------------


async def test_the_tally_never_counts_a_run_that_has_ended() -> None:
    async with _queue(_limits(machine=2)) as (runner, _, runs):
        first, second = _job(), _job()
        await runner.take(first, None)
        await runner.take(second, None)
        await _until(lambda: len(runs.started) == 2)
        assert runner.running == (first, second)

        runs.end(first)
        await _until(lambda: runner.running == (second,))
        runs.end(second)
        await runner.idle()
        assert runner.running == ()

        third = _job()
        await runner.take(third, None)
        assert runner.running == (third,)


async def test_a_run_that_raises_is_logged_by_kind_and_its_place_goes_to_the_next(
    caplog: pytest.LogCaptureFixture,
) -> None:
    async with _queue(_limits(machine=1)) as (runner, _, runs):
        broken, waiting = _job(), _job()
        runs.errors[broken.job_id] = RuntimeError(f"could not read {_MARKER}")
        await runner.take(broken, None)
        await runner.take(waiting, None)
        with caplog.at_level(logging.INFO, logger="services.agents.runner"):
            runs.end(broken)
            await _until(lambda: runs.started == _ids([broken, waiting]))
        assert runner.running == (waiting,)
        assert "RuntimeError" in caplog.text
        assert str(broken.job_id) in caplog.text
        assert _MARKER not in caplog.text


# ---------------------------------------------------------------------------
# A run that did not end its job (ADR-0152 §8.3)
# ---------------------------------------------------------------------------


async def test_a_job_whose_run_raised_is_ended_as_failed_before_the_next_one_starts() -> None:
    async with _queue(_limits(machine=1)) as (runner, db, runs):
        broken, waiting = _job(), _job()
        runs.errors[broken.job_id] = RuntimeError("lost")
        await runner.take(broken, None)
        await runner.take(waiting, None)
        runs.end(broken)
        await _until(lambda: runs.started == _ids([broken, waiting]))
        assert db.failed == [(broken.job_id, STEP_FAILED_REASON)]
        assert db.log.index(f"fail:{broken.job_id}") < db.log.index(f"begin:{waiting.job_id}")

        runs.end(waiting)
        await runner.idle()
        assert db.failed == [(broken.job_id, STEP_FAILED_REASON)]


async def test_a_job_whose_end_is_not_taken_holds_up_nobody_and_is_ended_by_the_next_pass(
    caplog: pytest.LogCaptureFixture,
) -> None:
    db = _Db(fail_errors=[ConnectionError(f"lost while writing {_MARKER}")])
    async with _queue(_limits(machine=1), db) as (runner, _, runs):
        broken, waiting = _job(), _job()
        runs.errors[broken.job_id] = RuntimeError("lost")
        await runner.take(broken, None)
        await runner.take(waiting, None)
        with caplog.at_level(logging.INFO, logger="services.agents.runner"):
            runs.end(broken)
            await _until(lambda: runs.started == _ids([broken, waiting]))
        assert db.failed == []
        assert "ConnectionError" in caplog.text
        assert _MARKER not in caplog.text

        await runner.take(_job(), None)
        assert db.failed == [(broken.job_id, STEP_FAILED_REASON)]


# ---------------------------------------------------------------------------
# The timer: a write the database did not take is tried again
# ---------------------------------------------------------------------------


@pytest.fixture
def at_once(monkeypatch: pytest.MonkeyPatch) -> None:
    """The timer rings at a next turn of the loop, so no test waits for a time."""
    monkeypatch.setattr("services.agents.runner.QUEUE_RETRY_SECONDS", 0)


async def test_a_start_the_database_does_not_take_is_tried_again_without_an_event(
    at_once: None,
) -> None:
    db = _Db(begin_errors=[ConnectionError("lost"), ConnectionError("still lost")])
    async with _queue(db=db) as (runner, _, runs):
        job = _job()
        await runner.take(job, None)
        await _until(lambda: runs.started == [job.job_id])
        assert db.begin_errors == []
        assert runner.running == (job,)
        assert runner.waiting == ()


async def test_an_end_the_database_does_not_take_is_tried_again_without_an_event(
    at_once: None,
) -> None:
    db = _Db(fail_errors=[ConnectionError("lost"), ConnectionError("still lost")])
    async with _queue(db=db) as (runner, _, runs):
        broken = _job()
        runs.errors[broken.job_id] = RuntimeError("lost")
        await runner.take(broken, None)
        runs.end(broken)
        await _until(lambda: db.failed == [(broken.job_id, STEP_FAILED_REASON)])
        await _settled()
        assert db.log.count(f"fail:{broken.job_id}") == 3


async def test_the_timer_is_set_when_a_write_was_not_taken_and_taken_back_by_the_next_pass(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    timers: list[tuple[float, asyncio.TimerHandle]] = []
    loop = asyncio.get_running_loop()
    call_later = loop.call_later

    def _noted(delay: float, callback: Callable[..., object], *args: object) -> asyncio.TimerHandle:
        handle = call_later(delay, callback, *args)
        timers.append((delay, handle))
        return handle

    monkeypatch.setattr(loop, "call_later", _noted)
    db = _Db()
    async with _queue(db=db) as (runner, _, _):
        await runner.take(_job(), None)
        assert timers == []

        db.begin_errors.append(ConnectionError("lost"))
        await runner.take(_job(), None)
        assert [delay for delay, _ in timers] == [QUEUE_RETRY_SECONDS]
        assert not timers[0][1].cancelled()

        await runner.take(_job(), None)
        assert len(timers) == 1
        assert timers[0][1].cancelled()

        db.begin_errors.append(ConnectionError("lost"))
        await runner.take(_job(), None)
        assert len(timers) == 2
        await runner.close()
        assert timers[1][1].cancelled()


async def test_a_pass_that_fails_while_the_runner_is_closed_is_not_tried_again(
    at_once: None,
) -> None:
    db = _Db(begin_errors=[ConnectionError("lost")], hold_begin=asyncio.Event())
    async with _queue(db=db) as (runner, _, runs):
        taking = asyncio.create_task(runner.take(_job(), None))
        await _settled()
        closing = asyncio.create_task(runner.close())
        await _settled()
        assert db.hold_begin is not None
        db.hold_begin.set()
        await taking
        await closing
        await _settled()
        assert db.begin_errors == []
        assert db.began == []
        assert runs.started == []


async def test_idle_returns_when_every_run_has_ended_and_so_has_what_it_started() -> None:
    async with _queue(_limits(machine=1)) as (runner, _, runs):
        first, second = _job(), _job()
        await runner.take(first, None)
        await runner.take(second, None)
        runs.end(first)
        runs.end(second)
        await runner.idle()
        assert runs.started == _ids([first, second])
        assert runner.running == ()
        assert runner.waiting == ()


# ---------------------------------------------------------------------------
# The record disagrees
# ---------------------------------------------------------------------------


async def test_a_job_that_is_no_longer_queued_when_its_place_comes_is_dropped() -> None:
    """A queued job that was ended elsewhere: its place goes to the next in line."""
    async with _queue(_limits(machine=1)) as (runner, db, runs):
        first, ended_elsewhere, third = _job(), _job(), _job()
        for job in (first, ended_elsewhere, third):
            await runner.take(job, None)
        db.not_queued.add(ended_elsewhere.job_id)

        runs.end(first)
        await _until(lambda: runs.started == _ids([first, third]))
        assert runner.running == (third,)
        assert runner.waiting == ()


async def test_a_waiting_job_that_is_no_longer_queued_is_dropped_when_its_reason_is_written() -> (
    None
):
    async with _queue(_limits(machine=1)) as (runner, db, _):
        running, ended_elsewhere, waiting = _job(), _job(), _job()
        db.not_queued.add(ended_elsewhere.job_id)
        for job in (running, ended_elsewhere, waiting):
            await runner.take(job, None)
        assert runner.waiting == ((waiting, "machine"),)


async def test_a_start_the_database_does_not_take_leaves_the_job_queued_at_its_place(
    caplog: pytest.LogCaptureFixture,
) -> None:
    db = _Db(begin_errors=[ConnectionError(f"lost while writing {_MARKER}")])
    async with _queue(db=db) as (runner, _, runs):
        first, second = _job(), _job()
        with caplog.at_level(logging.INFO, logger="services.agents.runner"):
            await runner.take(first, None)
        assert runner.running == ()
        assert runner.waiting == ((first, None),)
        assert runs.started == []
        assert "ConnectionError" in caplog.text
        assert _MARKER not in caplog.text

        await runner.take(second, None)
        await _until(lambda: len(runs.started) == 2)
        assert runs.started == _ids([first, second])
        assert runner.running == (first, second)


async def test_a_reason_the_database_does_not_take_is_written_by_the_next_pass() -> None:
    db = _Db(reason_errors=[ConnectionError("lost")])
    async with _queue(_limits(machine=1), db) as (runner, _, _):
        running, waiting, later = _job(), _job(), _job()
        await runner.take(running, None)
        await runner.take(waiting, None)
        assert runner.waiting == ((waiting, None),)
        assert db.reasons == []

        await runner.take(later, None)
        assert runner.waiting == ((waiting, "machine"), (later, "machine"))


# ---------------------------------------------------------------------------
# The stop (ADR-0152 §8.1)
# ---------------------------------------------------------------------------


async def _stop(runner: Runner, job: JobRef, by: UUID | None = None) -> StopOutcome:
    return await runner.stop(
        tenant_id=job.tenant_id, job_id=job.job_id, stopped_by=by or job.requested_by
    )


async def test_a_running_job_that_is_stopped_is_written_first_and_its_place_goes_to_the_next(
    caplog: pytest.LogCaptureFixture,
) -> None:
    async with _queue(_limits(machine=1)) as (runner, db, runs):
        running, waiting = _job(), _job()
        owner = uuid4()
        await runner.take(running, None)
        await runner.take(waiting, None)
        await _until(lambda: runs.started == [running.job_id])

        with caplog.at_level(logging.INFO, logger="services.agents.runner"):
            assert await _stop(runner, running, owner) == "stopped"
            await _until(lambda: runs.started == _ids([running, waiting]))
        assert [(tenant, job_id, by) for tenant, job_id, by, _ in db.stops] == [
            (running.tenant_id, running.job_id, owner)
        ]
        assert db.stops[0][3] > _T0
        assert runs.cancelled == [running.job_id]
        assert db.log.index(f"stop:{running.job_id}") < db.log.index(f"cancelled:{running.job_id}")
        assert runner.running == (waiting,)
        assert runner.waiting == ()
        assert str(running.job_id) in caplog.text


async def test_a_waiting_job_that_is_stopped_is_out_of_the_queue_at_once() -> None:
    async with _queue(_limits(machine=1)) as (runner, db, runs):
        running, stopped, waiting = _job(), _job(), _job()
        for job in (running, stopped, waiting):
            await runner.take(job, None)
        assert await _stop(runner, stopped) == "stopped"
        assert runner.running == (running,)
        assert runner.waiting == ((waiting, "machine"),)
        assert runs.cancelled == []

        runs.end(running)
        await _until(lambda: runs.started == _ids([running, waiting]))
        assert [job_id for job_id, _ in db.began] == _ids([running, waiting])


@pytest.mark.parametrize("answer", ["ended", "unknown", "not_allowed"])
async def test_a_stop_that_stopped_nothing_touches_neither_a_run_nor_the_queue(
    answer: StopOutcome,
) -> None:
    async with _queue(_limits(machine=1), _Db(stop_answer=answer)) as (runner, _, runs):
        running, waiting = _job(), _job()
        await runner.take(running, None)
        await runner.take(waiting, None)
        await _until(lambda: runs.started == [running.job_id])
        assert await _stop(runner, running) == answer
        assert await _stop(runner, waiting) == answer
        await _settled()
        assert runs.cancelled == []
        assert runner.running == (running,)
        assert runner.waiting == ((waiting, "machine"),)


async def test_a_stop_the_database_does_not_take_is_raised_and_the_job_goes_on() -> None:
    async with _queue(db=_Db(stop_errors=[ConnectionError("lost")])) as (runner, _, runs):
        job = _job()
        await runner.take(job, None)
        await _until(lambda: runs.started == [job.job_id])
        with pytest.raises(ConnectionError):
            await _stop(runner, job)
        await _settled()
        assert runs.cancelled == []
        assert runner.running == (job,)

        assert await _stop(runner, job) == "stopped"
        await _until(lambda: runs.cancelled == [job.job_id])


async def test_a_job_the_runner_does_not_hold_can_be_stopped(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """The record is what is stopped; the queue may not know the job yet, or no longer."""
    async with _queue() as (runner, db, _):
        with caplog.at_level(logging.INFO, logger="services.agents.runner"):
            assert await _stop(runner, _job()) == "stopped"
        assert "dropped from the queue" not in caplog.text
        assert len(db.stops) == 1
        assert runner.running == ()
        assert runner.waiting == ()


async def test_a_job_stopped_while_it_is_being_started_has_its_run_cancelled() -> None:
    """The start was committed first, then the stop: the run that follows is cancelled."""
    db = _Db(hold_begin=asyncio.Event())
    async with _queue(db=db) as (runner, _, runs):
        job = _job()
        taking = asyncio.create_task(runner.take(job, None))
        await _settled()
        stopping = asyncio.create_task(_stop(runner, job))
        await _until(lambda: len(db.stops) == 1)
        # The record took the start before the stop.
        db.not_queued.clear()
        assert db.hold_begin is not None
        db.hold_begin.set()
        await asyncio.wait_for(taking, timeout=5)
        assert await asyncio.wait_for(stopping, timeout=5) == "stopped"
        await asyncio.wait_for(runner.idle(), timeout=5)
        assert [job_id for job_id, _ in db.began] == [job.job_id]
        assert runs.started == [job.job_id]
        assert runs.cancelled == [job.job_id]
        assert runner.running == ()


async def test_a_job_stopped_before_its_start_is_written_does_not_run() -> None:
    db = _Db(hold_begin=asyncio.Event())
    async with _queue(db=db) as (runner, _, runs):
        job = _job()
        taking = asyncio.create_task(runner.take(job, None))
        await _settled()
        stopping = asyncio.create_task(_stop(runner, job))
        await _until(lambda: len(db.stops) == 1)
        assert db.hold_begin is not None
        db.hold_begin.set()
        await asyncio.wait_for(taking, timeout=5)
        assert await asyncio.wait_for(stopping, timeout=5) == "stopped"
        await _settled()
        assert db.began == []
        assert runs.started == []
        assert runner.running == ()
        assert runner.waiting == ()


async def test_a_job_stopped_while_a_pass_starts_others_does_not_disturb_the_pass(
    caplog: pytest.LogCaptureFixture,
) -> None:
    db = _Db(begin_errors=[ConnectionError("lost")])
    async with _queue(db=db) as (runner, _, runs):
        first, stopped, third = _job(), _job(), _job()
        await runner.take(first, None)
        db.begin_errors.append(ConnectionError("lost"))
        await runner.take(stopped, None)
        assert _ids([job for job, _ in runner.waiting]) == _ids([first, stopped])

        # The next pass starts all three; the stop comes while the first one's
        # write is under way.
        db.hold_begin = asyncio.Event()
        caplog.clear()
        with caplog.at_level(logging.ERROR, logger="services.agents.runner"):
            taking = asyncio.create_task(runner.take(third, None))
            await _settled()
            stopping = asyncio.create_task(_stop(runner, stopped))
            await _until(lambda: len(db.stops) == 1)
            db.hold_begin.set()
            await asyncio.wait_for(taking, timeout=5)
            assert await asyncio.wait_for(stopping, timeout=5) == "stopped"
            await _until(lambda: runs.started == _ids([first, third]))
        assert runner.running == (first, third)
        assert runner.waiting == ()
        assert caplog.text == ""


async def test_a_caller_cancelled_while_its_stop_is_written_has_stopped_the_job() -> None:
    db = _Db(hold_stop=asyncio.Event())
    async with _queue(db=db) as (runner, _, runs):
        job = _job()
        await runner.take(job, None)
        await _until(lambda: runs.started == [job.job_id])
        caller = asyncio.create_task(_stop(runner, job))
        await _settled()
        caller.cancel()
        with pytest.raises(asyncio.CancelledError):
            await caller
        assert runs.cancelled == []

        assert db.hold_stop is not None
        db.hold_stop.set()
        await _until(lambda: runs.cancelled == [job.job_id])
        await asyncio.wait_for(runner.idle(), timeout=5)
        assert len(db.stops) == 1
        assert runner.running == ()


async def test_a_run_stopped_before_its_first_step_frees_its_place() -> None:
    db = _Db(hold_begin=asyncio.Event(), hold_stop=asyncio.Event())
    async with _queue(_limits(machine=1), db) as (runner, _, runs):
        job = _job()
        taking = asyncio.create_task(runner.take(job, None))
        stopping = asyncio.create_task(_stop(runner, job))
        await _settled()
        # The pass creates the run's task and the stop is next on the loop, so
        # the task is cancelled before it enters its coroutine.
        assert db.hold_begin is not None
        assert db.hold_stop is not None
        db.hold_begin.set()
        db.hold_stop.set()
        await asyncio.wait_for(taking, timeout=5)
        assert await asyncio.wait_for(stopping, timeout=5) == "stopped"
        await asyncio.wait_for(runner.idle(), timeout=5)
        assert [job_id for job_id, _ in db.began] == [job.job_id]
        assert runs.started == []
        assert runner.running == ()

        later = _job()
        await runner.take(later, None)
        await _until(lambda: runs.started == [later.job_id])


async def test_closing_lets_a_stop_under_way_end_first() -> None:
    db = _Db(hold_stop=asyncio.Event())
    async with _queue(db=db) as (runner, _, runs):
        job = _job()
        await runner.take(job, None)
        await _until(lambda: runs.started == [job.job_id])
        stopping = asyncio.create_task(_stop(runner, job))
        await _settled()
        closing = asyncio.create_task(runner.close())
        await _settled()
        assert not closing.done()

        assert db.hold_stop is not None
        db.hold_stop.set()
        assert await asyncio.wait_for(stopping, timeout=5) == "stopped"
        await asyncio.wait_for(closing, timeout=5)
        assert len(db.stops) == 1
        assert runner.running == ()


# ---------------------------------------------------------------------------
# The end of the runner
# ---------------------------------------------------------------------------


async def test_closing_cancels_every_run_and_forgets_the_queue(
    caplog: pytest.LogCaptureFixture,
) -> None:
    async with _queue(_limits(machine=1)) as (runner, db, runs):
        running, waiting = _job(), _job()
        await runner.take(running, None)
        await runner.take(waiting, None)
        await _until(lambda: runs.started == [running.job_id])
        began = list(db.began)
        with caplog.at_level(logging.INFO, logger="services.agents.runner"):
            await runner.close()
        assert runner.running == ()
        assert runner.waiting == ()
        assert db.began == began
        assert runs.started == [running.job_id]
        assert "cancelled" in caplog.text
        assert db.failed == []


async def test_idle_returns_after_the_runner_was_closed() -> None:
    async with _queue() as (runner, _, _):
        await runner.take(_job(), None)
        await runner.close()
        await asyncio.wait_for(runner.idle(), timeout=5)
        assert runner.running == ()


async def test_a_closed_runner_takes_no_job() -> None:
    async with _queue() as (runner, db, runs):
        await runner.close()
        await runner.take(_job(), None)
        await _settled()
        assert runner.waiting == ()
        assert db.began == []
        assert runs.started == []


async def test_closing_while_jobs_are_being_started_lets_the_write_end_and_drives_nothing() -> None:
    db = _Db(begin_errors=[ConnectionError("lost")])
    async with _queue(db=db) as (runner, _, runs):
        first, second = _job(), _job()
        await runner.take(first, None)
        assert runner.waiting == ((first, None),)

        # The next pass starts both; the first write is still under way when
        # the runner is closed.
        db.hold_begin = asyncio.Event()
        taking = asyncio.create_task(runner.take(second, None))
        await _settled()
        closing = asyncio.create_task(runner.close())
        await _settled()
        assert not closing.done()

        db.hold_begin.set()
        await taking
        await closing
        await _settled()
        assert [job_id for job_id, _ in db.began] == [first.job_id]
        assert runs.started == []
        assert runner.running == ()
        assert runner.waiting == ()


# ---------------------------------------------------------------------------
# A caller that goes away, and a run that never began
# ---------------------------------------------------------------------------


async def test_a_caller_cancelled_during_the_start_write_does_not_strand_the_job() -> None:
    """The write ends in the runner's own task: the job it recorded as running runs."""
    db = _Db(hold_begin=asyncio.Event())
    async with _queue(db=db) as (runner, _, runs):
        job = _job()
        caller = asyncio.create_task(runner.take(job, None))
        await _settled()
        caller.cancel()
        with pytest.raises(asyncio.CancelledError):
            await caller
        assert db.began == []

        assert db.hold_begin is not None
        db.hold_begin.set()
        await _until(lambda: runs.started == [job.job_id])
        assert [job_id for job_id, _ in db.began] == [job.job_id]
        assert runner.running == (job,)
        assert runner.waiting == ()


async def test_a_caller_cancelled_while_its_start_is_filed_leaves_a_job_that_is_taken() -> None:
    db = _Db(hold_file=asyncio.Event())
    async with _queue(db=db) as (runner, _, runs):
        caller = asyncio.create_task(
            runner.start(tenant_id=uuid4(), case_id=uuid4(), requested_by=uuid4(), ask=_ASK)
        )
        await _settled()
        caller.cancel()
        with pytest.raises(asyncio.CancelledError):
            await caller
        assert runner.running == ()

        assert db.hold_file is not None
        db.hold_file.set()
        await _until(lambda: len(runs.started) == 1)
        assert len(db.filed) == 1
        assert [job.job_id for job in runner.running] == runs.started


async def test_a_run_cancelled_before_its_first_step_frees_its_place() -> None:
    """Such a task never enters its coroutine; its place is freed and its job ended all the same."""
    db = _Db(begin_errors=[ConnectionError("lost")])
    async with _queue(_limits(machine=1), db) as (runner, _, runs):
        first, second = _job(), _job()
        await runner.take(first, None)
        assert runner.waiting == ((first, None),)

        def cancel_the_run_of_the_first() -> None:
            # Called in the pass that has just created the task, before the loop turns.
            for task in asyncio.all_tasks():
                if task.get_name() == f"agent-job-{first.job_id}":
                    task.cancel()

        db.on_reasons = cancel_the_run_of_the_first
        await runner.take(second, None)
        await _until(lambda: runs.started == [second.job_id])
        assert runner.running == (second,)
        assert runner.waiting == ()
        assert db.failed == [(first.job_id, STEP_FAILED_REASON)]

        runs.end(second)
        await asyncio.wait_for(runner.idle(), timeout=5)
        assert runner.running == ()
