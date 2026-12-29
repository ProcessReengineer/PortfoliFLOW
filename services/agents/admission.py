# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (c) 2025-2026 Sönke Pinkernelle

"""Admission of agents' jobs: may it run, does it wait and why, is it refused.

ADR-0152 §4.4: "A job that may not run yet is queued, in arrival order, and
says why: the person's three, the tenant's limit or the machine's. A person
holds at most six unfinished jobs; the seventh start is refused with a fixed
text."

Pure by construction: no database, no clock, no settings. The caller passes
every count and every limit. Two questions are answered here:

* :func:`admit` — for one start, from four counts: refused, or accepted and
  free to run, or accepted and waiting for a named reason.
* :func:`plan_queue` and :func:`next_to_start` — for the queue as a whole,
  from the jobs that wait and the jobs that run: which start now, in arrival
  order, and why each of the others still waits.

A job is created queued and runs through one start (D-AG-1-5), so an
accepted start never bypasses the queue: the caller files the job and then
asks :func:`next_to_start`. ``admit`` saying ``run`` means that nothing
holds the job back by the counts, not that it may overtake a job that
arrived before it.

When several reasons apply, the one reported is the first of person, tenant,
machine (D-AG-1-3): the nearest one, and the only one the person can act on.

The machine's count is the caller's own tally of what runs in this process
(ADR-0152 §8.6: the runner lives in the web process). It is never read
across tenants from the database; a tenant's and a person's counts come from
:meth:`core.repositories.agent_job_repository.AgentJobRepository.counts`
inside that tenant's context.

The three reason names mirror ``WAIT_REASONS`` of the repository module,
which this package does not import (it would bring SQLAlchemy into pure
code); a test pins the two together.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Final, Literal
from uuid import UUID

from services.agents.limits import (
    MAX_RUNNING_JOBS_PER_PERSON,
    MAX_UNFINISHED_JOBS_PER_PERSON,
)

WaitReason = Literal["person", "tenant", "machine"]
"""Why an accepted job does not run yet, as stored in ``agent_jobs.reason``."""

WAIT_REASONS: Final[tuple[WaitReason, ...]] = ("person", "tenant", "machine")
"""The waiting reasons in the order they are reported (ADR-0152 §4.4)."""

Outcome = Literal["run", "queued", "refused"]
"""What :func:`admit` answers for one start."""


@dataclass(frozen=True)
class AdmissionLimits:
    """The four numbers admission judges by; none is a default of this module.

    Attributes:
        person_running: Jobs one person may have running (ADR-0152 §3.3).
        person_unfinished: Jobs one person may hold queued or running
            (ADR-0152 §4.4).
        tenant_running: Jobs that may run for one tenant
            (``AGENT_JOBS_PER_TENANT``, ADR-0152 §4.3).
        machine_running: Jobs that may run on the machine
            (``AGENT_CONCURRENCY_LIMIT``, resolved; ADR-0152 §4.2). 0 means
            agents are switched off on the machine: every accepted job waits.

    Raises:
        ValueError: If a limit is negative.
    """

    person_running: int
    person_unfinished: int
    tenant_running: int
    machine_running: int

    def __post_init__(self) -> None:
        """Refuse a negative limit; it would read as "never" without saying so."""
        for name in ("person_running", "person_unfinished", "tenant_running", "machine_running"):
            if getattr(self, name) < 0:
                raise ValueError(f"An admission limit cannot be negative ({name}).")

    @classmethod
    def for_machine(cls, *, tenant_running: int, machine_running: int) -> AdmissionLimits:
        """Return the limits with the person's two taken from the limits module.

        Args:
            tenant_running: The setting ``AGENT_JOBS_PER_TENANT``.
            machine_running: The resolved setting ``AGENT_CONCURRENCY_LIMIT``.

        Returns:
            The limits a runner judges by.
        """
        return cls(
            person_running=MAX_RUNNING_JOBS_PER_PERSON,
            person_unfinished=MAX_UNFINISHED_JOBS_PER_PERSON,
            tenant_running=tenant_running,
            machine_running=machine_running,
        )


@dataclass(frozen=True)
class AdmissionCounts:
    """What is at work when a start is judged, the new job not counted.

    Attributes:
        person_running: The requester's running jobs.
        person_unfinished: The requester's queued and running jobs.
        tenant_running: The tenant's running jobs.
        machine_running: The jobs running in this process, over all tenants.

    Raises:
        ValueError: If a count is negative.
    """

    person_running: int
    person_unfinished: int
    tenant_running: int
    machine_running: int

    def __post_init__(self) -> None:
        """Refuse a negative count."""
        for name in ("person_running", "person_unfinished", "tenant_running", "machine_running"):
            if getattr(self, name) < 0:
                raise ValueError(f"An admission count cannot be negative ({name}).")


@dataclass(frozen=True)
class Admission:
    """The answer to one start.

    Attributes:
        outcome: ``refused`` — the person holds too many unfinished jobs and
            no job is created; ``queued`` — accepted, and it waits for
            ``reason``; ``run`` — accepted, and no count holds it back.
        reason: Why it waits; set exactly when ``outcome`` is ``queued``.
    """

    outcome: Outcome
    reason: WaitReason | None = None

    def __post_init__(self) -> None:
        """Keep outcome and reason in step."""
        if (self.outcome == "queued") != (self.reason is not None):
            raise ValueError("An admission carries a reason exactly when it is queued.")

    @property
    def accepted(self) -> bool:
        """Whether a job is created for this start."""
        return self.outcome != "refused"


@dataclass(frozen=True)
class JobRef:
    """A job as admission sees it: who asked, in which tenant.

    Attributes:
        job_id: The job (``agent_jobs.id``).
        tenant_id: Its tenant.
        requested_by: The person who started it.
    """

    job_id: UUID
    tenant_id: UUID
    requested_by: UUID


@dataclass(frozen=True)
class QueuePlan:
    """What one pass over the queue decides.

    Attributes:
        start: The queued jobs that start now, in arrival order.
        waiting: Every other queued job with the reason it waits for, in
            arrival order.
    """

    start: tuple[JobRef, ...]
    waiting: tuple[tuple[JobRef, WaitReason], ...]


def wait_reason(
    *,
    person_running: int,
    tenant_running: int,
    machine_running: int,
    limits: AdmissionLimits,
) -> WaitReason | None:
    """Return why a job cannot run at these counts, or ``None`` if it can.

    Args:
        person_running: The requester's running jobs.
        tenant_running: The tenant's running jobs.
        machine_running: The jobs running in this process.
        limits: The limits to judge by.

    Returns:
        The first reason that applies, in the order of :data:`WAIT_REASONS`.
    """
    if person_running >= limits.person_running:
        return "person"
    if tenant_running >= limits.tenant_running:
        return "tenant"
    if machine_running >= limits.machine_running:
        return "machine"
    return None


def admit(counts: AdmissionCounts, limits: AdmissionLimits) -> Admission:
    """Judge one start from the counts alone (ADR-0152 §4.4).

    Args:
        counts: What is at work, without the job being started.
        limits: The limits to judge by.

    Returns:
        ``refused`` when the person already holds ``limits.person_unfinished``
        jobs; otherwise ``queued`` with the first reason that applies, or
        ``run``.
    """
    if counts.person_unfinished >= limits.person_unfinished:
        return Admission("refused")
    reason = wait_reason(
        person_running=counts.person_running,
        tenant_running=counts.tenant_running,
        machine_running=counts.machine_running,
        limits=limits,
    )
    if reason is None:
        return Admission("run")
    return Admission("queued", reason)


def plan_queue(
    queued: Sequence[JobRef],
    running: Sequence[JobRef],
    limits: AdmissionLimits,
) -> QueuePlan:
    """Walk the queue once, in arrival order, and say what starts and what waits.

    A job starts when no limit holds it back, counting the jobs that run and
    the jobs this pass has already let start. A job that waits for its
    person's or its tenant's limit does not hold up a later job of someone
    else: the place it cannot take is free for the next in line.

    Args:
        queued: The jobs that wait, oldest first. The caller owns the order
            (the repository's arrival order inside a tenant; across tenants,
            the order in which the runner learned of them).
        running: The jobs running in this process.
        limits: The limits to judge by.

    Returns:
        The jobs to start now and, for every other queued job, its reason.
    """
    per_person: dict[tuple[UUID, UUID], int] = {}
    per_tenant: dict[UUID, int] = {}
    on_machine = 0
    for job in running:
        person = (job.tenant_id, job.requested_by)
        per_person[person] = per_person.get(person, 0) + 1
        per_tenant[job.tenant_id] = per_tenant.get(job.tenant_id, 0) + 1
        on_machine += 1

    start: list[JobRef] = []
    waiting: list[tuple[JobRef, WaitReason]] = []
    for job in queued:
        person = (job.tenant_id, job.requested_by)
        reason = wait_reason(
            person_running=per_person.get(person, 0),
            tenant_running=per_tenant.get(job.tenant_id, 0),
            machine_running=on_machine,
            limits=limits,
        )
        if reason is not None:
            waiting.append((job, reason))
            continue
        start.append(job)
        per_person[person] = per_person.get(person, 0) + 1
        per_tenant[job.tenant_id] = per_tenant.get(job.tenant_id, 0) + 1
        on_machine += 1
    return QueuePlan(start=tuple(start), waiting=tuple(waiting))


def next_to_start(
    queued: Sequence[JobRef],
    running: Sequence[JobRef],
    limits: AdmissionLimits,
) -> JobRef | None:
    """Return the queued job that takes a freed place, or ``None``.

    Args:
        queued: The jobs that wait, oldest first.
        running: The jobs running in this process.
        limits: The limits to judge by.

    Returns:
        The oldest queued job that no limit holds back.
    """
    plan = plan_queue(queued, running, limits)
    return plan.start[0] if plan.start else None


__all__ = [
    "WAIT_REASONS",
    "Admission",
    "AdmissionCounts",
    "AdmissionLimits",
    "JobRef",
    "Outcome",
    "QueuePlan",
    "WaitReason",
    "admit",
    "next_to_start",
    "plan_queue",
    "wait_reason",
]
