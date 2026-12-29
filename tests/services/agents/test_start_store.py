# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (c) 2025-2026 Sönke Pinkernelle

"""A start against the live compose Postgres (ADR-0152 §4.4, §7.1, §7.3, §12).

``start_job`` through :class:`services.agents.store.DbStartStore`: what a
filed start leaves in ``case_proposals``, ``agent_jobs`` and the case's
record, and that a refused start leaves nothing.

Coverage
--------
* ST-01: a filed start — the requested package, the queued job with its
  limits and the whole ask, one ``job_requested`` line.
* ST-02: a waiting case is open afterwards.
* ST-03: a closed case, and another tenant's case, are refused and nothing
  is written.
* ST-04: a start while the tenant's switch is off, and one with the machine
  at zero, are refused and nothing is written.
* ST-05: the start past the person's unfinished jobs is refused.
* ST-06: a job a count holds back is filed queued with its reason — the
  person's, the tenant's, the machine's.

Every limit is read from its name; all moments are fixed.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncEngine

from core.repositories import (
    AgentJobRepository,
    CaseProposalRepository,
    CaseRepository,
    ScopedSettingRepository,
    UserRepository,
    tenant_context,
)
from services.agents.admission import AdmissionLimits
from services.agents.job_limits import JobLimits
from services.agents.limits import MAX_RUNNING_JOBS_PER_PERSON, MAX_UNFINISHED_JOBS_PER_PERSON
from services.agents.start import StartFiled, StartRefused, start_job
from services.agents.store import DbStartStore
from services.agents.switch import AGENTS_PROVIDER, AGENTS_SWITCH_KEY
from services.agents.wording import (
    AGENTS_OFF_FOR_TENANT_TEXT,
    AGENTS_OFF_ON_MACHINE_TEXT,
    CASE_NOT_OPEN_TEXT,
    refusal_text,
)
from services.cases.system_lines import EVENT_JOB_REQUESTED

_T0 = datetime(2026, 12, 29, 9, 0, tzinfo=UTC)
_T1 = _T0 + timedelta(minutes=1)
_T2 = _T0 + timedelta(minutes=2)

_ASK = "Prepare the general meeting of fund X"

#: Roomy for the tenant and the machine, so that only the rule a test names applies.
_LIMITS = AdmissionLimits.for_machine(
    tenant_running=MAX_UNFINISHED_JOBS_PER_PERSON + 1,
    machine_running=MAX_UNFINISHED_JOBS_PER_PERSON + 1,
)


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


async def _setting(app_engine: AsyncEngine, seed_tenant, label: str) -> tuple[UUID, UUID, UUID]:
    """A tenant, a user in it and an open case of that user."""
    tenant_id = await seed_tenant(f"{label} A")
    user_id = await _seed_user(app_engine, tenant_id, f"pm@{label.lower()}.example")
    case_id = await _seed_case(app_engine, tenant_id, user_id)
    return tenant_id, user_id, case_id


async def _start(
    app_engine: AsyncEngine,
    tenant_id: UUID,
    user_id: UUID,
    case_id: UUID,
    *,
    now: datetime = _T1,
    limits: AdmissionLimits = _LIMITS,
    machine_running: int = 0,
) -> StartFiled | StartRefused:
    """One start in a transaction of its own."""
    async with tenant_context(app_engine, tenant_id, user_id=user_id) as session:
        return await start_job(
            DbStartStore(session),
            case_id=case_id,
            requested_by=user_id,
            ask=_ASK,
            now=now,
            limits=limits,
            machine_running=machine_running,
        )


async def _filed(
    app_engine: AsyncEngine,
    tenant_id: UUID,
    user_id: UUID,
    case_id: UUID,
    *,
    limits: AdmissionLimits = _LIMITS,
    machine_running: int = 0,
) -> StartFiled:
    result = await _start(
        app_engine, tenant_id, user_id, case_id, limits=limits, machine_running=machine_running
    )
    assert isinstance(result, StartFiled)
    return result


async def _run(app_engine: AsyncEngine, tenant_id: UUID, user_id: UUID, job_id: UUID) -> None:
    """Move a filed job to running, as the runner will."""
    async with tenant_context(app_engine, tenant_id, user_id=user_id) as session:
        await AgentJobRepository(session).start(job_id, now=_T2)


async def _written(app_engine: AsyncEngine, tenant_id: UUID, case_id: UUID) -> tuple[int, int, int]:
    """How many packages, jobs and ``job_requested`` lines the case has."""
    async with tenant_context(app_engine, tenant_id) as session:
        packages = await CaseProposalRepository(session).list_for_case(case_id)
        jobs = await AgentJobRepository(session).list_jobs(case_id=case_id)
        entries = await CaseRepository(session).list_entries(case_id)
    lines = [entry for entry in entries if entry.payload.get("event") == EVENT_JOB_REQUESTED]
    return len(packages), len(jobs), len(lines)


# ---------------------------------------------------------------------------
# ST-01: a filed start
# ---------------------------------------------------------------------------


async def test_st01_a_start_files_the_package_the_job_and_the_line(
    app_engine: AsyncEngine, seed_tenant
) -> None:
    tenant_id, user_id, case_id = await _setting(app_engine, seed_tenant, "ST01")

    filed = await _filed(app_engine, tenant_id, user_id, case_id)

    assert filed.case_id == case_id
    assert filed.reason is None
    assert filed.reopened is False
    assert filed.job.tenant_id == tenant_id
    assert filed.job.requested_by == user_id

    async with tenant_context(app_engine, tenant_id) as session:
        job = await AgentJobRepository(session).get(filed.job.job_id)
        package = await CaseProposalRepository(session).get(filed.proposal_id)
        entries = await CaseRepository(session).list_entries(case_id)

    assert job is not None
    assert job.state == "queued"
    assert job.reason is None
    assert job.case_id == case_id
    assert job.proposal_id == filed.proposal_id
    assert job.requested_by == user_id
    assert job.ask == _ASK
    assert job.limits == JobLimits.current().to_record()
    assert job.requested_at == _T1
    assert job.started_at is None

    assert package is not None
    assert package.case_id == case_id
    assert package.requested_by == user_id
    assert package.request_text == _ASK
    assert package.landed_at is None
    assert package.resolved_at is None
    assert package.items == []

    lines = [entry for entry in entries if entry.payload.get("event") == EVENT_JOB_REQUESTED]
    assert len(lines) == 1
    assert lines[0].payload["proposal_id"] == str(filed.proposal_id)
    assert lines[0].payload["request_text"] == _ASK


# ---------------------------------------------------------------------------
# ST-02: a waiting case
# ---------------------------------------------------------------------------


async def test_st02_a_start_on_a_waiting_case_opens_it(
    app_engine: AsyncEngine, seed_tenant
) -> None:
    tenant_id, user_id, case_id = await _setting(app_engine, seed_tenant, "ST02")
    async with tenant_context(app_engine, tenant_id, user_id=user_id) as session:
        waiting = await CaseRepository(session).wait(
            case_id, wait_until=date(2027, 6, 30), by=user_id, now=_T0
        )
    assert waiting.state == "waiting"

    filed = await _filed(app_engine, tenant_id, user_id, case_id)

    assert filed.reopened is True
    async with tenant_context(app_engine, tenant_id) as session:
        case = await CaseRepository(session).get(case_id)
    assert case is not None
    assert case.state == "open"


# ---------------------------------------------------------------------------
# ST-03: a case that takes no job
# ---------------------------------------------------------------------------


async def test_st03_a_start_on_a_closed_case_is_refused_and_writes_nothing(
    app_engine: AsyncEngine, seed_tenant
) -> None:
    tenant_id, user_id, case_id = await _setting(app_engine, seed_tenant, "ST03")
    async with tenant_context(app_engine, tenant_id, user_id=user_id) as session:
        await CaseRepository(session).close(
            case_id, closed_by=user_id, closing_note="done", now=_T0
        )

    result = await _start(app_engine, tenant_id, user_id, case_id)

    assert result == StartRefused("case", CASE_NOT_OPEN_TEXT)
    assert await _written(app_engine, tenant_id, case_id) == (0, 0, 0)


async def test_st03_another_tenants_case_is_refused_and_writes_nothing(
    app_engine: AsyncEngine, seed_tenant
) -> None:
    tenant_id, user_id, _ = await _setting(app_engine, seed_tenant, "ST03b")
    other_tenant, _, other_case = await _setting(app_engine, seed_tenant, "ST03c")

    result = await _start(app_engine, tenant_id, user_id, other_case)

    assert result == StartRefused("case", CASE_NOT_OPEN_TEXT)
    assert await _written(app_engine, other_tenant, other_case) == (0, 0, 0)


# ---------------------------------------------------------------------------
# ST-04: agents switched off
# ---------------------------------------------------------------------------


async def test_st04_a_start_while_the_tenants_switch_is_off_is_refused_and_writes_nothing(
    app_engine: AsyncEngine, seed_tenant
) -> None:
    tenant_id, user_id, case_id = await _setting(app_engine, seed_tenant, "ST04")
    async with tenant_context(app_engine, tenant_id, user_id=user_id) as session:
        await ScopedSettingRepository(session).upsert(
            scope="tenant",
            provider=AGENTS_PROVIDER,
            key=AGENTS_SWITCH_KEY,
            is_secret=False,
            value_plain="false",
        )

    result = await _start(app_engine, tenant_id, user_id, case_id)

    assert result == StartRefused("tenant_off", AGENTS_OFF_FOR_TENANT_TEXT)
    assert await _written(app_engine, tenant_id, case_id) == (0, 0, 0)


async def test_st04_a_start_with_the_machine_at_zero_is_refused_and_writes_nothing(
    app_engine: AsyncEngine, seed_tenant
) -> None:
    tenant_id, user_id, case_id = await _setting(app_engine, seed_tenant, "ST04b")

    result = await _start(
        app_engine, tenant_id, user_id, case_id, limits=replace(_LIMITS, machine_running=0)
    )

    assert result == StartRefused("machine_off", AGENTS_OFF_ON_MACHINE_TEXT)
    assert await _written(app_engine, tenant_id, case_id) == (0, 0, 0)


# ---------------------------------------------------------------------------
# ST-05: the person's unfinished jobs
# ---------------------------------------------------------------------------


async def test_st05_the_start_past_the_persons_unfinished_jobs_is_refused(
    app_engine: AsyncEngine, seed_tenant
) -> None:
    tenant_id, user_id, case_id = await _setting(app_engine, seed_tenant, "ST05")
    for _ in range(MAX_UNFINISHED_JOBS_PER_PERSON):
        await _filed(app_engine, tenant_id, user_id, case_id)

    result = await _start(app_engine, tenant_id, user_id, case_id)

    assert result == StartRefused("unfinished", refusal_text(_LIMITS))
    held = MAX_UNFINISHED_JOBS_PER_PERSON
    assert await _written(app_engine, tenant_id, case_id) == (held, held, held)


# ---------------------------------------------------------------------------
# ST-06: queued with a reason
# ---------------------------------------------------------------------------


async def test_st06_a_job_past_the_persons_running_jobs_is_queued_with_the_persons_reason(
    app_engine: AsyncEngine, seed_tenant
) -> None:
    tenant_id, user_id, case_id = await _setting(app_engine, seed_tenant, "ST06")
    for _ in range(MAX_RUNNING_JOBS_PER_PERSON):
        at_work = await _filed(app_engine, tenant_id, user_id, case_id)
        await _run(app_engine, tenant_id, user_id, at_work.job.job_id)

    filed = await _filed(app_engine, tenant_id, user_id, case_id)

    assert filed.reason == "person"
    async with tenant_context(app_engine, tenant_id) as session:
        job = await AgentJobRepository(session).get(filed.job.job_id)
    assert job is not None
    assert (job.state, job.reason) == ("queued", "person")


async def test_st06_a_job_past_the_tenants_limit_is_queued_with_the_tenants_reason(
    app_engine: AsyncEngine, seed_tenant
) -> None:
    tenant_id, user_id, case_id = await _setting(app_engine, seed_tenant, "ST06b")
    colleague = await _seed_user(app_engine, tenant_id, "colleague@st06b.example")
    limits = replace(_LIMITS, tenant_running=1)
    at_work = await _filed(app_engine, tenant_id, colleague, case_id, limits=limits)
    await _run(app_engine, tenant_id, colleague, at_work.job.job_id)

    filed = await _filed(app_engine, tenant_id, user_id, case_id, limits=limits)

    assert filed.reason == "tenant"
    async with tenant_context(app_engine, tenant_id) as session:
        job = await AgentJobRepository(session).get(filed.job.job_id)
    assert job is not None
    assert (job.state, job.reason) == ("queued", "tenant")


async def test_st06_a_job_past_the_machines_limit_is_queued_with_the_machines_reason(
    app_engine: AsyncEngine, seed_tenant
) -> None:
    tenant_id, user_id, case_id = await _setting(app_engine, seed_tenant, "ST06c")

    filed = await _filed(
        app_engine,
        tenant_id,
        user_id,
        case_id,
        machine_running=_LIMITS.machine_running,
    )

    assert filed.reason == "machine"
    async with tenant_context(app_engine, tenant_id) as session:
        job = await AgentJobRepository(session).get(filed.job.job_id)
    assert job is not None
    assert (job.state, job.reason) == ("queued", "machine")
