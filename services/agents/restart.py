# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (c) 2025-2026 Sönke Pinkernelle

"""The start-up walk: what a restart left on record (ADR-0152 §8.5).

A job runs in the memory of the web process. When that process ends, the
record still says which jobs were running and which waited. ADR-0152 §8.5:
"At start-up the runner walks the tenants and, inside each tenant's context,
ends every job recorded as running as ``interrupted`` and puts the queued
ones back in the queue. There is no automatic resume in v1".

:func:`walk` is that walk. It runs before the process takes its first start:
at that moment nothing in the process can have started a job, so every job
recorded as running was left there by the process before. All of them are
ended first, over every tenant. Only then are the queued ones handed to the
queue, in the order they were asked for across tenants, so that a restart
does not reorder who waits for the machine.

A tenant that cannot be read, and a job whose end the database does not
take, is logged and passed over; the walk goes on with the next one. Such a
job stays on record as running, and the next start-up finds it again. The
walk never raises such an error: a start-up is not refused because of it.

This module is pure. It asks the database through a :class:`RestartStore`;
the adapter is :class:`services.agents.store.DbRestartStore`. A log line
names a tenant or a job and a kind of error, never an ask.
"""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol
from uuid import UUID

from services.agents.admission import JobRef, WaitReason
from services.agents.wording import RESTARTED_REASON

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class WaitingJob:
    """A job on record as queued.

    Attributes:
        job: The job.
        reason: The waiting reason its record holds, or ``None``.
        requested_at: When it was asked for.
    """

    job: JobRef
    reason: WaitReason | None
    requested_at: datetime


@dataclass(frozen=True)
class LeftOnRecord:
    """One tenant's unfinished jobs, as the process before left them.

    Attributes:
        running: The jobs recorded as running, oldest ask first.
        queued: The jobs recorded as queued, in arrival order.
    """

    running: tuple[JobRef, ...] = ()
    queued: tuple[WaitingJob, ...] = ()


@dataclass(frozen=True)
class Walked:
    """What the walk came to.

    Attributes:
        interrupted: Jobs it ended as interrupted.
        requeued: Jobs it put back in the queue.
        complete: Whether every tenant was read and every write was taken.
    """

    interrupted: int = 0
    requeued: int = 0
    complete: bool = True


class RestartStore(Protocol):
    """What the walk asks of the database. Every call is its own transaction."""

    async def tenants(self) -> Sequence[UUID]:
        """Return every tenant of the instance."""
        ...

    async def left_on_record(self, tenant_id: UUID) -> LeftOnRecord:
        """Return one tenant's jobs that are on record as running or queued."""
        ...

    async def interrupt(self, job: JobRef, *, reason: str, now: datetime) -> bool:
        """End a running job as interrupted; ``False`` if it is no longer running."""
        ...


async def walk(
    store: RestartStore,
    *,
    take: Callable[[JobRef, WaitReason | None], Awaitable[None]],
    clock: Callable[[], datetime],
) -> Walked:
    """End what a restart interrupted and put back what waited (ADR-0152 §8.5).

    Args:
        store: The walk's way to the database.
        take: Puts a queued job at the end of the queue
            (:meth:`services.agents.runner.Runner.take`).
        clock: Returns the moment of a write, timezone-aware.

    Returns:
        What it came to. An incomplete walk has logged what it passed over.
    """
    try:
        tenants = await store.tenants()
    except Exception as exc:  # noqa: BLE001 — a start-up is not refused for it
        logger.error(
            "agents' start-up: the tenants could not be read (%s); no job was looked at. "
            "The next start-up looks again.",
            type(exc).__name__,
        )
        return Walked(complete=False)

    interrupted = 0
    complete = True
    waiting: list[WaitingJob] = []
    for tenant_id in tenants:
        try:
            left = await store.left_on_record(tenant_id)
        except Exception as exc:  # noqa: BLE001 — one tenant never ends the walk
            complete = False
            logger.error(
                "agents' start-up: the jobs of tenant %s could not be read (%s); "
                "the next start-up looks again.",
                tenant_id,
                type(exc).__name__,
            )
            continue
        for job in left.running:
            try:
                ended = await store.interrupt(job, reason=RESTARTED_REASON, now=clock())
            except Exception as exc:  # noqa: BLE001 — one job never ends the walk
                complete = False
                logger.error(
                    "agent job %s: it was interrupted by a restart and its end could not be "
                    "recorded (%s); the next start-up tries again.",
                    job.job_id,
                    type(exc).__name__,
                )
            else:
                interrupted += ended
        waiting.extend(left.queued)

    # Stable: two jobs asked for at the same moment keep their tenant's order.
    waiting.sort(key=lambda job: job.requested_at)
    for waits in waiting:
        await take(waits.job, waits.reason)
    return Walked(interrupted=interrupted, requeued=len(waiting), complete=complete)


__all__ = ["LeftOnRecord", "RestartStore", "WaitingJob", "Walked", "walk"]
