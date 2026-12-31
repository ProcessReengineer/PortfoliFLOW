# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (c) 2025-2026 Sönke Pinkernelle

"""The start-up walk against a store in memory (ADR-0152 §8.5).

``walk`` is the rule: every job left as running is ended before a queued one
is put back, over all tenants; a tenant that cannot be read and a write that
is not taken cost nobody else anything. ``test_restart_store.py`` proves the
adapter, ``tests/web/test_agent_runner_lifespan.py`` the start of the process.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest

from services.agents.admission import AdmissionLimits, JobRef, WaitReason
from services.agents.restart import LeftOnRecord, WaitingJob, Walked, walk
from services.agents.runner import Runner
from services.agents.start import StartFiled
from services.agents.stop import StopOutcome
from services.agents.wording import RESTARTED_REASON

_T0 = datetime(2026, 12, 31, 9, 0, tzinfo=UTC)
_NOW = _T0 + timedelta(hours=1)
_MARKER = "FUND-X-HOLDING"


def _job(tenant: UUID) -> JobRef:
    return JobRef(job_id=uuid4(), tenant_id=tenant, requested_by=uuid4())


def _waits(tenant: UUID, minutes: int, reason: WaitReason | None = None) -> WaitingJob:
    """A queued job asked for so many minutes after ``_T0``."""
    return WaitingJob(
        job=_job(tenant), reason=reason, requested_at=_T0 + timedelta(minutes=minutes)
    )


@dataclass
class _Db:
    """The walk's store and the queue it hands jobs to, writing one log."""

    left: dict[UUID, LeftOnRecord] = field(default_factory=dict)
    tenants_error: Exception | None = None
    unreadable: set[UUID] = field(default_factory=set)
    refused: set[UUID] = field(default_factory=set)
    not_running: set[UUID] = field(default_factory=set)
    log: list[tuple[str, UUID]] = field(default_factory=list)
    ends: list[tuple[UUID, str, datetime]] = field(default_factory=list)
    taken: list[tuple[JobRef, WaitReason | None]] = field(default_factory=list)

    async def tenants(self) -> Sequence[UUID]:
        if self.tenants_error is not None:
            raise self.tenants_error
        return list(self.left)

    async def left_on_record(self, tenant_id: UUID) -> LeftOnRecord:
        if tenant_id in self.unreadable:
            raise ConnectionError(_MARKER)
        return self.left[tenant_id]

    async def interrupt(self, job: JobRef, *, reason: str, now: datetime) -> bool:
        if job.job_id in self.refused:
            raise ConnectionError(_MARKER)
        if job.job_id in self.not_running:
            return False
        self.log.append(("interrupt", job.job_id))
        self.ends.append((job.job_id, reason, now))
        return True

    async def take(self, job: JobRef, reason: WaitReason | None) -> None:
        self.log.append(("take", job.job_id))
        self.taken.append((job, reason))


async def _walk(db: _Db) -> Walked:
    return await walk(db, take=db.take, clock=lambda: _NOW)


async def test_every_running_job_is_ended_before_a_queued_one_is_put_back() -> None:
    """Over all tenants: a queued job of the first waits for the walk through the second."""
    first, second = uuid4(), uuid4()
    running = [_job(first), _job(first), _job(second)]
    queued = [_waits(first, 1, "person"), _waits(second, 2)]
    db = _Db(
        left={
            first: LeftOnRecord(running=tuple(running[:2]), queued=(queued[0],)),
            second: LeftOnRecord(running=(running[2],), queued=(queued[1],)),
        }
    )

    assert await _walk(db) == Walked(interrupted=3, requeued=2, complete=True)

    assert db.log == [
        *(("interrupt", job.job_id) for job in running),
        *(("take", waits.job.job_id) for waits in queued),
    ]
    assert db.ends == [(job.job_id, RESTARTED_REASON, _NOW) for job in running]
    assert db.taken == [(waits.job, waits.reason) for waits in queued]


async def test_queued_jobs_come_back_in_the_order_they_were_asked_for_across_tenants() -> None:
    first, second = uuid4(), uuid4()
    early, late = _waits(first, 1), _waits(first, 5)
    between, same_moment = _waits(second, 3), _waits(second, 5)
    db = _Db(
        left={
            first: LeftOnRecord(queued=(early, late)),
            second: LeftOnRecord(queued=(between, same_moment)),
        }
    )

    await _walk(db)

    assert [job for job, _ in db.taken] == [
        waits.job for waits in (early, between, late, same_moment)
    ]


async def test_nothing_on_record_is_nothing_to_do() -> None:
    db = _Db(left={uuid4(): LeftOnRecord(), uuid4(): LeftOnRecord()})

    assert await _walk(db) == Walked(interrupted=0, requeued=0, complete=True)

    assert db.log == []


async def test_a_job_whose_end_is_not_taken_does_not_end_the_walk(
    caplog: pytest.LogCaptureFixture,
) -> None:
    first, second = uuid4(), uuid4()
    stuck, after, elsewhere = _job(first), _job(first), _job(second)
    waits = _waits(first, 1)
    db = _Db(
        left={
            first: LeftOnRecord(running=(stuck, after), queued=(waits,)),
            second: LeftOnRecord(running=(elsewhere,)),
        },
        refused={stuck.job_id},
    )

    with caplog.at_level(logging.INFO):
        walked = await _walk(db)

    assert walked == Walked(interrupted=2, requeued=1, complete=False)
    assert [job_id for job_id, _, _ in db.ends] == [after.job_id, elsewhere.job_id]
    assert [job for job, _ in db.taken] == [waits.job]
    errors = [r.getMessage() for r in caplog.records if r.levelno == logging.ERROR]
    assert len(errors) == 1
    assert str(stuck.job_id) in errors[0] and "ConnectionError" in errors[0]
    assert _MARKER not in caplog.text


async def test_a_tenant_that_cannot_be_read_does_not_end_the_walk(
    caplog: pytest.LogCaptureFixture,
) -> None:
    first, second = uuid4(), uuid4()
    running, waits = _job(second), _waits(second, 1)
    db = _Db(
        left={
            first: LeftOnRecord(running=(_job(first),)),
            second: LeftOnRecord(running=(running,), queued=(waits,)),
        },
        unreadable={first},
    )

    with caplog.at_level(logging.INFO):
        walked = await _walk(db)

    assert walked == Walked(interrupted=1, requeued=1, complete=False)
    assert db.log == [("interrupt", running.job_id), ("take", waits.job.job_id)]
    errors = [r.getMessage() for r in caplog.records if r.levelno == logging.ERROR]
    assert len(errors) == 1
    assert str(first) in errors[0]
    assert _MARKER not in caplog.text


async def test_a_database_that_does_not_answer_is_logged_and_not_raised(
    caplog: pytest.LogCaptureFixture,
) -> None:
    db = _Db(left={uuid4(): LeftOnRecord()}, tenants_error=ConnectionError(_MARKER))

    with caplog.at_level(logging.INFO):
        walked = await _walk(db)

    assert walked == Walked(interrupted=0, requeued=0, complete=False)
    assert [r.levelno for r in caplog.records] == [logging.ERROR]
    assert _MARKER not in caplog.text


async def test_a_job_that_is_no_longer_running_is_not_counted() -> None:
    tenant = uuid4()
    job = _job(tenant)
    db = _Db(left={tenant: LeftOnRecord(running=(job,))}, not_running={job.job_id})

    assert await _walk(db) == Walked(interrupted=0, requeued=0, complete=True)


# ---------------------------------------------------------------------------
# The walk and the queue together
# ---------------------------------------------------------------------------


class _QueueDb:
    """The queue's store: every write is taken, and the reasons are remembered."""

    def __init__(self) -> None:
        self.began: list[UUID] = []
        self.reasons: list[tuple[UUID, WaitReason]] = []

    async def file(self, **_: object) -> StartFiled:
        raise AssertionError("the walk files nothing")

    async def begin(self, job: JobRef, *, now: datetime) -> bool:
        self.began.append(job.job_id)
        return True

    async def fail(self, job: JobRef, *, reason: str, now: datetime) -> None:
        raise AssertionError("the walk fails nothing")

    async def stop(self, **_: object) -> StopOutcome:
        raise AssertionError("the walk stops nothing")

    async def set_reasons(
        self, tenant_id: UUID, reasons: Sequence[tuple[UUID, WaitReason]]
    ) -> frozenset[UUID]:
        self.reasons.extend(reasons)
        return frozenset()


async def _done(job: JobRef) -> None:
    """A run that ends at once."""


@pytest.mark.parametrize(("machine", "began"), [(0, 0), (1, 2)], ids=["switched-off", "one-place"])
async def test_the_queue_takes_what_the_walk_puts_back(machine: int, began: int) -> None:
    """With the machine at 0 every job waits and says so; with a place, the oldest starts first."""
    first, second = uuid4(), uuid4()
    late, early = _waits(first, 2, "tenant"), _waits(second, 1)
    db = _Db(left={first: LeftOnRecord(queued=(late,)), second: LeftOnRecord(queued=(early,))})
    queue = _QueueDb()
    runner = Runner(
        store=queue,
        run=_done,
        limits=AdmissionLimits.for_machine(tenant_running=1, machine_running=machine),
        clock=lambda: _NOW,
    )
    try:
        await walk(db, take=runner.take, clock=lambda: _NOW)
        await asyncio.wait_for(runner.idle(), timeout=30)

        assert queue.began == [early.job.job_id, late.job.job_id][:began]
        if machine == 0:
            assert [job for job, _ in runner.waiting] == [early.job, late.job]
            assert {reason for _, reason in runner.waiting} == {"machine"}
            assert sorted(queue.reasons) == sorted(
                [(early.job.job_id, "machine"), (late.job.job_id, "machine")]
            )
        else:
            assert runner.waiting == ()
    finally:
        await runner.close()
