# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (c) 2025-2026 Sönke Pinkernelle

"""The queue: which filed job runs now, which waits and why (ADR-0152 §3.3, §4, §8.1, §8.6).

ADR-0152 §4.4: "A job that may not run yet is queued, in arrival order, and
says why: the person's three, the tenant's limit or the machine's." §8.6:
"The runner lives in the web process, as tasks on its loop."

:class:`Runner` is the one object of the web process that knows what runs
on the machine. It holds two things in memory and nothing else:

* **the tally** — the jobs that run in this process, over all tenants. It is
  the machine's count admission judges by; it is never read from the
  database across tenants.
* **the queue** — the filed jobs that wait, across tenants, in the order the
  runner learned of them, each with the reason its record holds.

Every event of the queue — a job is taken, a run ends — is followed by one
pass: :func:`services.agents.admission.plan_queue` says which jobs start
and why each other one waits. A job that starts takes its place in the
tally first, is then recorded as running, and is then driven by
:func:`services.agents.job.run_job` as a task on the loop. A waiting job's
reason is written only where it differs from the one its record holds, one
call per tenant. Passes run one after the other, and each runs in a task of
the runner's own: a caller that is cancelled — a request whose client went
away — ends neither a pass nor a start that is being filed, nor a stop.

A job comes to the queue in one of two ways: through :meth:`Runner.start`,
which files a start and takes the job once the start's transaction has
ended, or through :meth:`Runner.take`, which is handed a job that is on
record as queued — the way of the start-up walk (ADR-0152 §8.5).

:meth:`Runner.stop` ends a job for good (ADR-0152 §8.1), queued or running.
The stop is written first; only then is the job's run cancelled, or the job
dropped from the queue. The write decides whether there was anything to
stop: a job that landed a moment before stays landed and its run is left
alone. Nothing of a job is touched here before the write was taken.

What the queue does when the record disagrees with it:

* A job that is no longer queued when its place comes, or when its reason
  is to be written, was ended elsewhere — or ended as failed right there,
  because its case was closed or its requester left (ADR-0152 §8.3). It is
  dropped from the queue and the place goes to the next in line.
* A write the database does not take ends the pass. The job stays where it
  was, queued and at its place; the next event of the queue runs the pass
  again, and so does a timer after :data:`QUEUE_RETRY_SECONDS`.
* Whatever leaves a run is logged by its kind and the job, and the place is
  freed. So it is with a run that is cancelled while the runner is open. The
  job is still on record as running then, and the counts of the database go
  on counting it: the next pass ends it as failed before it starts anything,
  and a pass that cannot leaves it to the next one and to the timer. If the
  program ends first, the next start-up's walk ends the job (§8.5). A job
  that was stopped has ended by then; that write finds it so and leaves it.

The runner never reads the tenant's switch: the switch governs starts, and
an accepted job runs to its end.

This module is pure. What it needs of the database it asks of a
:class:`QueueStore`, and a run is a callable it is handed; the adapter and
the runner of the web process are built in :mod:`services.agents.store`.
Everything here runs on one event loop, the loop that takes the jobs.

A job's ask names holdings. No log line written here carries one, nor the
text of an error: a line names the job and a kind of error.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable, Coroutine, Sequence
from datetime import datetime
from functools import partial
from typing import Any, Final, Protocol, TypeVar
from uuid import UUID

from services.agents.admission import AdmissionLimits, JobRef, WaitReason, plan_queue
from services.agents.start import StartFiled, StartRefused
from services.agents.stop import StopOutcome
from services.agents.wording import STEP_FAILED_REASON

logger = logging.getLogger(__name__)

T = TypeVar("T")

QUEUE_RETRY_SECONDS: Final = 30
"""Seconds after which the queue is read again when the database did not take
one of its writes and no other event has read it since."""

RunJob = Callable[[JobRef], Awaitable[object]]
"""Works one job, recorded as running, to its end. What it returns is not read."""


class QueueStore(Protocol):
    """What the queue asks of the database. Every call is its own transaction."""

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
        """Judge one start and file it; the transaction has ended when this returns."""
        ...

    async def begin(self, job: JobRef, *, now: datetime) -> bool:
        """Record a queued job as running; ``False`` if it is no longer queued.

        A job that can no longer start — its case was closed, its requester
        left — is ended as failed instead, and is no longer queued.
        """
        ...

    async def fail(self, job: JobRef, *, reason: str, now: datetime) -> None:
        """End a job as failed that its run left on record as running.

        A job that has ended meanwhile is left as it is.
        """
        ...

    async def stop(
        self, *, tenant_id: UUID, job_id: UUID, stopped_by: UUID, now: datetime
    ) -> StopOutcome:
        """End a queued or running job as stopped, if the person may stop it.

        The transaction has ended when this returns; only ``stopped`` has
        written anything.
        """
        ...

    async def set_reasons(
        self, tenant_id: UUID, reasons: Sequence[tuple[UUID, WaitReason]]
    ) -> frozenset[UUID]:
        """Write why jobs of one tenant wait; return those that are no longer queued."""
        ...


class Runner:
    """The tally of running jobs, the queue of waiting ones, and the next start."""

    def __init__(
        self,
        *,
        store: QueueStore,
        run: RunJob,
        limits: AdmissionLimits,
        clock: Callable[[], datetime],
    ) -> None:
        """Create an empty runner.

        Args:
            store: The queue's way to the database.
            run: Works one running job to its end
                (:func:`services.agents.job.run_job`, bound to its ports).
            limits: The limits admission judges by; ``machine_running`` of 0
                means agents are switched off on the machine, and every job
                waits with the machine's reason.
            clock: Returns the moment of a write, timezone-aware.
        """
        self._store = store
        self._run = run
        self._limits = limits
        self._clock = clock
        self._queue: list[JobRef] = []
        self._stored: dict[UUID, WaitReason | None] = {}
        self._running: dict[UUID, JobRef] = {}
        self._tasks: dict[UUID, asyncio.Task[None]] = {}
        self._own: set[asyncio.Task[Any]] = set()
        self._unended: dict[UUID, JobRef] = {}
        self._retry: asyncio.TimerHandle | None = None
        self._pass_lock = asyncio.Lock()
        self._closed = False

    @property
    def limits(self) -> AdmissionLimits:
        """The limits admission judges by."""
        return self._limits

    @property
    def running(self) -> tuple[JobRef, ...]:
        """The tally: the jobs that run in this process, in the order they started."""
        return tuple(self._running.values())

    @property
    def waiting(self) -> tuple[tuple[JobRef, WaitReason | None], ...]:
        """The queue, oldest first, each job with the reason its record holds."""
        return tuple((job, self._stored.get(job.job_id)) for job in self._queue)

    async def start(
        self,
        *,
        tenant_id: UUID,
        case_id: UUID,
        requested_by: UUID,
        ask: str,
    ) -> StartFiled | StartRefused:
        """Start a job: refuse it with its text, or file it and take it (ADR-0152 §7.3).

        The start is judged with this runner's limits and tally. A filed job
        is in the queue when this returns, and runs already if no limit
        holds it back. Who may start is the caller's check (ADR-0152 §7.2).
        A start runs to its end even when its caller is cancelled: a job
        that was filed is taken.

        Args:
            tenant_id: The tenant the start belongs to.
            case_id: The case the job is for.
            requested_by: The person who starts it.
            ask: The ask in the person's words.

        Returns:
            What :func:`services.agents.start.start_job` answered.
        """
        return await asyncio.shield(
            self._spawn(
                self._file_and_take(
                    tenant_id=tenant_id, case_id=case_id, requested_by=requested_by, ask=ask
                )
            )
        )

    async def _file_and_take(
        self,
        *,
        tenant_id: UUID,
        case_id: UUID,
        requested_by: UUID,
        ask: str,
    ) -> StartFiled | StartRefused:
        """File one start and take its job: one piece of the runner's own work."""
        outcome = await self._store.file(
            tenant_id=tenant_id,
            case_id=case_id,
            requested_by=requested_by,
            ask=ask,
            now=self._clock(),
            limits=self._limits,
            machine_running=len(self._running),
        )
        if isinstance(outcome, StartFiled):
            await self._take(outcome.job, outcome.reason)
        return outcome

    async def take(self, job: JobRef, reason: WaitReason | None) -> None:
        """Put a job that is on record as queued at the end of the queue.

        The queue is then read: the job starts if no limit holds it back,
        and otherwise its reason is kept true. A job is taken once; a
        runner that was closed takes none.

        Args:
            job: The job, queued.
            reason: The waiting reason its record holds
                (``agent_jobs.reason``), or ``None``.
        """
        await asyncio.shield(self._spawn(self._take(job, reason)))

    async def _take(self, job: JobRef, reason: WaitReason | None) -> None:
        """Queue a job once and read the queue."""
        if self._closed or job.job_id in self._stored or job.job_id in self._running:
            return
        self._queue.append(job)
        self._stored[job.job_id] = reason
        await self._settle()

    async def stop(self, *, tenant_id: UUID, job_id: UUID, stopped_by: UUID) -> StopOutcome:
        """Stop a job, queued or running (ADR-0152 §8.1).

        When this returns ``stopped`` the stop is on record, with who asked
        for it and when, and the job's package is closed without items. A
        running job's turn is being closed then, and its place goes to the
        next in line; a queued job is out of the queue. Who may stop is
        judged by the store with :func:`services.agents.stop.may_stop`. A
        stop runs to its end even when its caller is cancelled.

        A press query under way is not called back: its requests end in
        their thread and what they bring is dropped.

        Args:
            tenant_id: The tenant of the person who asks.
            job_id: The job.
            stopped_by: The person who asks for the stop.

        Returns:
            What came of it. A write the database does not take is raised
            to the caller, and the job goes on.
        """
        return await asyncio.shield(
            self._spawn(self._stop(tenant_id=tenant_id, job_id=job_id, stopped_by=stopped_by))
        )

    async def _stop(self, *, tenant_id: UUID, job_id: UUID, stopped_by: UUID) -> StopOutcome:
        """Write one stop, then end what still works on the job."""
        outcome = await self._store.stop(
            tenant_id=tenant_id, job_id=job_id, stopped_by=stopped_by, now=self._clock()
        )
        if outcome != "stopped":
            return outcome
        logger.info("agent job %s: it was stopped.", job_id)
        if not self._cancel_run(job_id):
            # Queued, or a pass is giving it its place just now: the queue is
            # changed only between two passes.
            async with self._pass_lock:
                if not self._cancel_run(job_id) and job_id in self._stored:
                    self._drop(job_id)
        return outcome

    def _cancel_run(self, job_id: UUID) -> bool:
        """Cancel the run of a job; ``False`` if none is under way."""
        task = self._tasks.get(job_id)
        if task is None:
            return False
        task.cancel()
        return True

    async def idle(self) -> None:
        """Return when no job runs and no pass or start is under way.

        A pass the timer will run later is not under way.
        """
        while self._tasks or self._own:
            await asyncio.wait([*self._tasks.values(), *self._own])

    async def close(self) -> None:
        """End the runner: cancel every run and forget the queue.

        A pass or a start in flight ends first and starts nothing more. The
        record is left as it is. A job recorded as running is ended as
        interrupted, and a queued one is taken again, by the next
        start-up's walk (ADR-0152 §8.5).
        """
        self._closed = True
        while self._own:
            await asyncio.wait(list(self._own))
        self._forget_retry()
        tasks = list(self._tasks.values())
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.wait(tasks)
        self._queue.clear()
        self._stored.clear()
        self._running.clear()
        self._tasks.clear()
        self._unended.clear()

    async def _settle(self) -> None:
        """Read the queue once more; passes run one after the other."""
        async with self._pass_lock:
            if self._closed:
                return
            self._forget_retry()
            taken = await self._end_unended()
            try:
                await self._pass()
            except Exception as exc:  # noqa: BLE001 — a failed pass ends itself, never the caller
                taken = False
                logger.error(
                    "agents' queue: a pass ended on %s; the next event of the queue runs it "
                    "again, or the timer in %d seconds.",
                    type(exc).__name__,
                    QUEUE_RETRY_SECONDS,
                )
            if not taken and not self._closed:
                self._retry = asyncio.get_running_loop().call_later(
                    QUEUE_RETRY_SECONDS, self._read_again
                )

    def _read_again(self) -> None:
        """Read the queue because a write was not taken; the timer's callback."""
        self._retry = None
        self._spawn(self._settle())

    def _forget_retry(self) -> None:
        """Take the timer back: a pass runs now, or the runner is closed."""
        if self._retry is not None:
            self._retry.cancel()
            self._retry = None

    async def _end_unended(self) -> bool:
        """End the jobs as failed that their runs left on record as running.

        Each write stands for itself: one the database does not take keeps
        neither the other jobs nor the pass.

        Returns:
            Whether every write was taken.
        """
        for job in list(self._unended.values()):
            if self._closed:
                break
            try:
                await self._store.fail(job, reason=STEP_FAILED_REASON, now=self._clock())
            except Exception as exc:  # noqa: BLE001 — the job is kept for the next pass
                logger.error(
                    "agent job %s: its end could not be recorded (%s); it is tried again.",
                    job.job_id,
                    type(exc).__name__,
                )
            else:
                del self._unended[job.job_id]
        return not self._unended

    async def _pass(self) -> None:
        """Start what may run, in arrival order, and keep the others' reasons true."""
        while True:
            plan = plan_queue(tuple(self._queue), tuple(self._running.values()), self._limits)
            dropped = False
            for job in plan.start:
                if self._closed:
                    return
                if not await self._begin(job):
                    dropped = True
            if not dropped:
                break
        if not self._closed:
            await self._keep_reasons(plan.waiting)

    async def _begin(self, job: JobRef) -> bool:
        """Give a job its place, record it as running and drive it.

        The place is taken in the tally before the write, so no second job
        is let in beside it; a write the database does not take gives the
        place back and leaves the job where it was in the queue.

        Returns:
            ``False`` when the job was no longer queued, or could not start
            and was ended: it is dropped. A runner that was closed during
            the write drives nothing.
        """
        place = self._queue.index(job)
        del self._queue[place]
        self._running[job.job_id] = job
        try:
            started = await self._store.begin(job, now=self._clock())
        except BaseException:
            del self._running[job.job_id]
            self._queue.insert(place, job)
            raise
        self._stored.pop(job.job_id, None)
        if not started:
            del self._running[job.job_id]
            logger.info(
                "agent job %s: it was no longer queued when its place came; "
                "it is dropped from the queue.",
                job.job_id,
            )
            return False
        if self._closed:
            del self._running[job.job_id]
            return True
        task = asyncio.get_running_loop().create_task(
            self._drive(job), name=f"agent-job-{job.job_id}"
        )
        self._tasks[job.job_id] = task
        task.add_done_callback(partial(self._ended, job))
        return True

    async def _drive(self, job: JobRef) -> None:
        """Run one job to its end; whatever it raises is logged by its kind.

        A run that raises has not ended its job; the next pass does.
        """
        try:
            await self._run(job)
        except Exception as exc:  # noqa: BLE001 — a run never dies silently
            self._unended[job.job_id] = job
            logger.error(
                "agent job %s: its run ended on %s; its place is freed.",
                job.job_id,
                type(exc).__name__,
            )

    def _ended(self, job: JobRef, task: asyncio.Task[None]) -> None:
        """Free the place of a run that has ended, however, and read the queue again.

        A callback of the task, not the end of :meth:`_drive`: a task that
        is cancelled before its first step never enters its coroutine.
        """
        self._running.pop(job.job_id, None)
        self._tasks.pop(job.job_id, None)
        if task.cancelled():
            logger.info("agent job %s: its run was cancelled.", job.job_id)
            self._unended[job.job_id] = job
        if not self._closed:
            self._spawn(self._settle())

    def _spawn(self, work: Coroutine[Any, Any, T]) -> asyncio.Task[T]:
        """Run a piece of the runner's own work as a task it holds until it has ended."""
        task = asyncio.get_running_loop().create_task(work)
        self._own.add(task)
        task.add_done_callback(self._let_go)
        return task

    def _let_go(self, task: asyncio.Task[Any]) -> None:
        """Let go of a task of the runner's own; what it raised is its caller's to read."""
        self._own.discard(task)
        if not task.cancelled():
            task.exception()

    async def _keep_reasons(self, waiting: Sequence[tuple[JobRef, WaitReason]]) -> None:
        """Write each waiting reason that differs from the record's, one call per tenant."""
        changed: dict[UUID, list[tuple[UUID, WaitReason]]] = {}
        for job, reason in waiting:
            if job.job_id in self._stored and self._stored[job.job_id] != reason:
                changed.setdefault(job.tenant_id, []).append((job.job_id, reason))
        for tenant_id, reasons in changed.items():
            gone = await self._store.set_reasons(tenant_id, reasons)
            for job_id, reason in reasons:
                if job_id in gone:
                    self._drop(job_id)
                elif job_id in self._stored:
                    self._stored[job_id] = reason

    def _drop(self, job_id: UUID) -> None:
        """Forget a waiting job that is no longer queued."""
        self._queue = [job for job in self._queue if job.job_id != job_id]
        self._stored.pop(job_id, None)
        logger.info("agent job %s: it was no longer queued; it is dropped from the queue.", job_id)


__all__ = [
    "QUEUE_RETRY_SECONDS",
    "QueueStore",
    "RunJob",
    "Runner",
]
