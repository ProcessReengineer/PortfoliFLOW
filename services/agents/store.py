# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (c) 2025-2026 Sönke Pinkernelle

"""The agents' way to the database: the adapter behind a start (ADR-0152 §7.3).

:class:`DbStartStore` is the :class:`services.agents.start.StartStore` over
the repositories. It is bound to one session inside a tenant's context
(``tenant_context``) and commits nothing: the three writes of a start — the
requested package, the queued job, the ``job_requested`` line — stand or
fall with the caller's transaction, which is what makes the start one
transaction.

It decides nothing. Whether a start is refused and why a job waits is
:func:`services.agents.start.start_job`'s to say; this module only reads
and writes what it is asked for, so that the rules can be tested without a
database.
"""

from __future__ import annotations

from datetime import datetime
from typing import Final
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from core.exceptions import CaseStateInvalid
from core.repositories import AgentJobRepository, CaseProposalRepository, CaseRepository
from core.repositories._case_common import _MUTABLE_STATES
from services.agents.admission import WaitReason
from services.agents.start import FiledJob, StartCounts
from services.agents.switch import agents_enabled_for_tenant
from services.cases.system_lines import job_requested
from services.investments.credential_resolver import CredentialResolver
from services.irene.scheduling import advisory_lock_key

START_LOCK_DOMAIN: Final = "agent_start"
"""The advisory-lock domain of a tenant's starts, apart from every tick's."""


class DbStartStore:
    """What a start reads and writes, in the active tenant context."""

    def __init__(self, db: AsyncSession) -> None:
        """Bind the store to a session inside ``tenant_context``.

        Args:
            db: The tenant-scoped session of the caller's transaction.
        """
        self._db = db

    async def _active_tenant(self) -> UUID:
        """Return the tenant bound to the session (``app.tenant_id``)."""
        row = await self._db.execute(text("SELECT current_setting('app.tenant_id')::uuid AS tid"))
        return row.scalar_one()

    async def agents_enabled(self) -> bool:
        """Answer whether the tenant's switch is on (ADR-0152 §12)."""
        return await agents_enabled_for_tenant(CredentialResolver(session=self._db))

    async def claim_starts(self) -> None:
        """Wait for the tenant's start lock and hold it until the transaction ends.

        Two starts of one tenant would otherwise count the same jobs and
        both be filed, one of them past a limit (ADR-0152 §4.4). The lock
        is a transaction-scoped advisory lock: commit and rollback release
        it.
        """
        key = advisory_lock_key(await self._active_tenant(), domain=START_LOCK_DOMAIN)
        await self._db.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": key})

    async def case_takes_a_job(self, case_id: UUID) -> bool:
        """Answer whether the tenant has this case and it is open or waiting."""
        case = await CaseRepository(self._db).get(case_id)
        return case is not None and case.state in _MUTABLE_STATES

    async def counts(self, requested_by: UUID) -> StartCounts:
        """Count the jobs at work, for the person and for the tenant."""
        counts = await AgentJobRepository(self._db).counts(requested_by)
        return StartCounts(
            person_running=counts.person_running,
            person_unfinished=counts.person_unfinished,
            tenant_running=counts.tenant_running,
        )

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
        """Write the requested package, the queued job and the ``job_requested`` line.

        The line quotes the ask and lifts a waiting case by the existing
        rule (ADR-0152 §7.3).

        Raises:
            CaseStateInvalid: If the tenant has no such case.
            CaseClosedError: If the case is closed.
            AgentJobInvalid: If the job's record is refused.
        """
        cases = CaseRepository(self._db)
        case = await cases.get(case_id)
        if case is None:
            raise CaseStateInvalid(
                "Cannot start a job: no such case in this tenant.", field="state"
            )
        proposal = await CaseProposalRepository(self._db).request(
            case.id, requested_by=requested_by, request_text=ask, now=now
        )
        job = await AgentJobRepository(self._db).create(
            case_id=case.id,
            proposal_id=proposal.id,
            requested_by=requested_by,
            ask=ask,
            limits=limits,
            now=now,
            reason=reason,
        )
        await job_requested(cases, case=case, proposal_id=proposal.id, request_text=ask, now=now)
        after = await cases.get(case.id) or case
        return FiledJob(
            job_id=job.id,
            tenant_id=job.tenant_id,
            proposal_id=proposal.id,
            reopened=case.state == "waiting" and after.state == "open",
        )


__all__ = ["START_LOCK_DOMAIN", "DbStartStore"]
