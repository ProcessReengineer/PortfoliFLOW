# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (c) 2025-2026 Sönke Pinkernelle

"""Starting a job: refused with its text, or filed (ADR-0152 §4.4, §7, §12).

ADR-0152 §7.1: "A job needs a case, open or waiting." §7.3: "The start is
one transaction: the job row, the requested package on ``case_proposals``,
and the ``job_requested`` line, which quotes the ask and lifts a waiting
case by the existing rule (D-CS-B-127)." §7.4: "A tenant can switch agents
off (§12)."

:func:`start_job` is the one way a job comes into being. It judges in this
order and stops at the first refusal:

1. the tenant's switch (ADR-0152 §12), then the machine's zero
   (``AGENT_CONCURRENCY_LIMIT`` of 0, §4.2) — both before admission is
   asked, so a start while agents are off never queues;
2. the ask, which must say something;
3. the case, which must be open or waiting;
4. admission from the counts (§4.4): the person's seventh unfinished job is
   refused.

What passes is filed: the job is created queued — every job runs through
one start by the runner — with the limits it is bound by and, where a count
holds it back, the reason it waits for. A refusal writes nothing.

The reason at filing is admission's answer from the counts of that moment.
It is the runner's pass over the queue that keeps a waiting job's reason
true afterwards.

The function has no route and no gesture yet; who may start (owners and
members, ADR-0152 §7.2) is the caller's to check. It runs inside the
caller's transaction and reads no clock and no setting: the caller passes
the moment, the limits and how many jobs run in this process.

This module is pure. Everything it needs of the database it asks of a
:class:`StartStore`; the adapter over the repositories is
:class:`services.agents.store.DbStartStore`.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Literal, Protocol
from uuid import UUID

from services.agents.admission import (
    AdmissionCounts,
    AdmissionLimits,
    JobRef,
    WaitReason,
    admit,
)
from services.agents.job_limits import JobLimits
from services.agents.wording import (
    AGENTS_OFF_FOR_TENANT_TEXT,
    AGENTS_OFF_ON_MACHINE_TEXT,
    ASK_MISSING_TEXT,
    CASE_NOT_OPEN_TEXT,
    refusal_text,
)

RefusalCause = Literal["tenant_off", "machine_off", "ask", "case", "unfinished"]
"""Why a start was refused, in the order the causes are judged."""


@dataclass(frozen=True)
class StartCounts:
    """What the database knows of the jobs at work, the new job not counted.

    Attributes:
        person_running: The requester's running jobs.
        person_unfinished: The requester's queued and running jobs.
        tenant_running: The tenant's running jobs.
    """

    person_running: int
    person_unfinished: int
    tenant_running: int


@dataclass(frozen=True)
class FiledJob:
    """What the store wrote for one start.

    Attributes:
        job_id: The new job.
        tenant_id: Its tenant.
        proposal_id: The requested package the job will land in.
        reopened: Whether the ``job_requested`` line lifted a waiting case.
    """

    job_id: UUID
    tenant_id: UUID
    proposal_id: UUID
    reopened: bool


class StartStore(Protocol):
    """What a start asks of the database, inside one tenant's transaction."""

    async def agents_enabled(self) -> bool:
        """Answer whether the tenant's switch is on (ADR-0152 §12)."""
        ...

    async def claim_starts(self) -> None:
        """Let this tenant's starts run one after the other until the transaction ends."""
        ...

    async def case_takes_a_job(self, case_id: UUID) -> bool:
        """Answer whether the tenant has this case and it is open or waiting."""
        ...

    async def counts(self, requested_by: UUID) -> StartCounts:
        """Count the jobs at work, for the person and for the tenant."""
        ...

    async def file(
        self,
        *,
        case_id: UUID,
        requested_by: UUID,
        ask: str,
        limits: dict[str, int],
        reason: WaitReason | None,
        now: datetime,
    ) -> FiledJob:
        """Write the requested package, the queued job and the ``job_requested`` line."""
        ...


@dataclass(frozen=True)
class StartRefused:
    """A start that created nothing.

    Attributes:
        cause: Which rule refused it.
        text: The fixed text for the person who asked.
    """

    cause: RefusalCause
    text: str


@dataclass(frozen=True)
class StartFiled:
    """A start that created a job, queued.

    Attributes:
        job: The job as admission and the runner see it.
        case_id: Its case.
        proposal_id: The requested package it will land in.
        reason: Why it waits, or ``None`` when no count holds it back.
        reopened: Whether the start lifted a waiting case.
    """

    job: JobRef
    case_id: UUID
    proposal_id: UUID
    reason: WaitReason | None
    reopened: bool


async def start_job(
    store: StartStore,
    *,
    case_id: UUID,
    requested_by: UUID,
    ask: str,
    now: datetime,
    limits: AdmissionLimits,
    machine_running: int,
) -> StartFiled | StartRefused:
    """Refuse a start with its text, or file the job (ADR-0152 §4.4, §7.3).

    Args:
        store: The database, inside the tenant's context and the caller's
            transaction.
        case_id: The case the job is for.
        requested_by: The person who starts it.
        ask: The ask in the person's words; stored as given.
        now: The moment of asking.
        limits: The limits admission judges by; ``machine_running`` of 0
            means agents are switched off on the machine.
        machine_running: The jobs running in this process, over all tenants
            — the runner's own tally.

    Returns:
        :class:`StartRefused` when a rule refuses the start, and nothing was
        written; otherwise :class:`StartFiled`.

    Raises:
        ValueError: If ``machine_running`` is negative.
    """
    if not await store.agents_enabled():
        return StartRefused("tenant_off", AGENTS_OFF_FOR_TENANT_TEXT)
    if limits.machine_running == 0:
        return StartRefused("machine_off", AGENTS_OFF_ON_MACHINE_TEXT)
    if not ask.strip():
        return StartRefused("ask", ASK_MISSING_TEXT)
    await store.claim_starts()
    if not await store.case_takes_a_job(case_id):
        return StartRefused("case", CASE_NOT_OPEN_TEXT)
    stored = await store.counts(requested_by)
    admission = admit(
        AdmissionCounts(
            person_running=stored.person_running,
            person_unfinished=stored.person_unfinished,
            tenant_running=stored.tenant_running,
            machine_running=machine_running,
        ),
        limits,
    )
    if not admission.accepted:
        return StartRefused("unfinished", refusal_text(limits))
    filed = await store.file(
        case_id=case_id,
        requested_by=requested_by,
        ask=ask,
        limits=JobLimits.current().to_record(),
        reason=admission.reason,
        now=now,
    )
    return StartFiled(
        job=JobRef(job_id=filed.job_id, tenant_id=filed.tenant_id, requested_by=requested_by),
        case_id=case_id,
        proposal_id=filed.proposal_id,
        reason=admission.reason,
        reopened=filed.reopened,
    )


__all__ = [
    "FiledJob",
    "RefusalCause",
    "StartCounts",
    "StartFiled",
    "StartRefused",
    "StartStore",
    "start_job",
]
