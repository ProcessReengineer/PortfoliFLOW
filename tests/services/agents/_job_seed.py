# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (c) 2025-2026 Sönke Pinkernelle

"""Agents' jobs on the test database, for the suites that start from a record.

A job is filed and begun through the adapter the runner uses, so what a test
finds on record is what a process leaves there.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncEngine

from core.repositories import (
    AgentJobRepository,
    CaseProposalRepository,
    CaseRepository,
    UserRepository,
    tenant_context,
)
from core.repositories.agent_job_repository import AgentJobDTO, AgentJobStepDTO
from core.repositories.case_repository import CaseDTO, CaseEntryDTO
from core.repositories.case_working_file_repository import CaseProposalDTO
from services.agents.admission import AdmissionLimits
from services.agents.limits import MAX_UNFINISHED_JOBS_PER_PERSON
from services.agents.start import StartFiled
from services.agents.store import DbQueueStore
from services.cases.system_lines import EVENT_JOB_ENDED, JOB_ENDED_TEXTS

_OPENED_AT = datetime(2026, 12, 31, 8, 59, tzinfo=UTC)
ASKED_AT = _OPENED_AT + timedelta(minutes=1)
STARTED_AT = ASKED_AT + timedelta(minutes=1)

_ROOMY = AdmissionLimits.for_machine(
    tenant_running=MAX_UNFINISHED_JOBS_PER_PERSON + 1,
    machine_running=MAX_UNFINISHED_JOBS_PER_PERSON + 1,
)


@dataclass(frozen=True)
class OnRecord:
    """A job, its steps, its package and its case as they stand."""

    job: AgentJobDTO
    steps: list[AgentJobStepDTO]
    package: CaseProposalDTO
    case: CaseDTO
    entries: list[CaseEntryDTO]


async def seed_case(app_engine: AsyncEngine, tenant_id: UUID, email: str) -> tuple[UUID, UUID]:
    """A member of the tenant and an open case of theirs: ``(user_id, case_id)``."""
    async with tenant_context(app_engine, tenant_id) as session:
        user = await UserRepository(session).create(
            email=email, password_hash="x" * 8, roles=("member",)
        )
    async with tenant_context(app_engine, tenant_id, user_id=user.id) as session:
        case = await CaseRepository(session).create(
            title="General meeting", opened_by=user.id, opened_actor="pm", now=_OPENED_AT
        )
    return user.id, case.id


async def file_job(
    app_engine: AsyncEngine,
    tenant_id: UUID,
    user_id: UUID,
    case_id: UUID,
    *,
    asked_at: datetime = ASKED_AT,
    running: bool = False,
) -> StartFiled:
    """File one job, queued — and begun, if it is to be on record as running."""
    store = DbQueueStore(app_engine)
    filed = await store.file(
        tenant_id=tenant_id,
        case_id=case_id,
        requested_by=user_id,
        ask="Prepare the general meeting",
        now=asked_at,
        limits=_ROOMY,
        machine_running=0,
    )
    assert isinstance(filed, StartFiled)
    if running:
        assert await store.begin(filed.job, now=STARTED_AT) is True
    return filed


async def on_record(app_engine: AsyncEngine, filed: StartFiled) -> OnRecord:
    """Read everything the end of a job could have written."""
    async with tenant_context(app_engine, filed.job.tenant_id) as session:
        jobs = AgentJobRepository(session)
        job = await jobs.get(filed.job.job_id)
        steps = await jobs.list_steps(filed.job.job_id)
        package = await CaseProposalRepository(session).get(filed.proposal_id)
        case = await CaseRepository(session).get(filed.case_id)
        entries = await CaseRepository(session).list_entries(filed.case_id)
    assert job is not None and package is not None and case is not None
    return OnRecord(job=job, steps=steps, package=package, case=case, entries=entries)


def assert_interrupted_and_told(record: OnRecord, *, reason: str) -> None:
    """The job was interrupted, its package is closed and its case has one line."""
    assert (record.job.state, record.job.reason) == ("interrupted", reason)
    assert record.job.ended_at is not None
    assert record.package.landed_at is None
    assert record.package.items == []
    assert record.package.resolved_at == record.job.ended_at
    lines = [e for e in record.entries if e.payload.get("event") == EVENT_JOB_ENDED]
    assert len(lines) == 1
    assert lines[0].payload["reason"] == "interrupted"
    assert lines[0].payload["text"] == JOB_ENDED_TEXTS["interrupted"]
