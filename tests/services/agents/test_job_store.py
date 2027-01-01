# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (c) 2025-2026 Sönke Pinkernelle

"""A job's store against the live compose Postgres (ADR-0152 §2, §9, §11, §14).

:class:`services.agents.store.DbJobStore`: what each call leaves in
``agent_jobs``, ``agent_job_steps``, ``case_proposals`` and the case's
record, and that a job that has ended refuses every write as
:class:`services.agents.job.JobOver`.

Coverage
--------
* JS-01: the facts of a running job — the ask, the case's number and title,
  the limits it was filed with, the moment it was started.
* JS-02: the working file as text opens on its first heading, the case's
  badge and title beneath it.
* JS-03: a step is opened and completed; the record holds what it was given.
* JS-04: the plan and the usage are stored on the job.
* JS-05: landing — the package with its items, the job landed, one
  ``job_landed`` line, and nothing in the working file; a job that reached
  a limit lands with its reason.
* JS-06: landing on a closed case is refused and nothing is written.
* JS-07: a job that has ended refuses every call.
* JS-08: a failed job carries the reason and its open step ends with it;
  its requested package is closed without items and its case gets one
  ``job_ended`` line.
* JS-09: the model is resolved for the job's tenant and requester, with the
  defaults where no scope configures one.
* JS-10: the press resolves the research model inside the tenant's context,
  for the job's tenant and requester, and reads the feeds off the event
  loop, the query as written.
* JS-11: a job that fails on a closed case writes nothing to the case.
* JS-12: a failure that meets a landed job is refused and closes nothing.
* JS-13: what a running job stands on — its case takes writes, its requester
  is an active member of the tenant.
* JS-14: a step completed as failed keeps its model and its usage when the
  job fails after it.
* JS-15: what an open step has left so far — its tools, its usage and its
  model — and the job's sum are one write; a stopped job keeps them on the
  step's row; a write the step does not take leaves the sum unwritten.

All moments are fixed; the limits are read from their module.
"""

from __future__ import annotations

import threading
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any
from uuid import UUID

import pytest
from sqlalchemy.ext.asyncio import AsyncEngine

from core.exceptions import AgentJobStateInvalid
from core.repositories import (
    AgentJobRepository,
    CaseConversationRepository,
    CaseDecisionRepository,
    CaseFigureRepository,
    CaseKeptRepository,
    CasePointRepository,
    CaseProposalRepository,
    CaseRepository,
    CaseThreadRepository,
    UserRepository,
    tenant_context,
)
from services.agents.admission import AdmissionLimits, JobRef
from services.agents.job import JobOver, LandingRefused, Standing
from services.agents.job_limits import JobLimits
from services.agents.limits import MAX_UNFINISHED_JOBS_PER_PERSON
from services.agents.press import PressFound
from services.agents.start import StartFiled, start_job
from services.agents.store import DbJobStore, DbStartStore, FeedPress
from services.agents.wording import STEP_FAILED_REASON, limit_reason_text
from services.cases.system_lines import EVENT_JOB_ENDED, EVENT_JOB_LANDED, JOB_ENDED_TEXTS
from services.investments.credential_resolver import ProviderCredential
from services.llm_defaults import DEFAULT_MODEL

_T0 = datetime(2026, 12, 30, 9, 0, tzinfo=UTC)
_T1 = _T0 + timedelta(minutes=1)
_T2 = _T0 + timedelta(minutes=2)
_T3 = _T0 + timedelta(minutes=3)
_T4 = _T0 + timedelta(minutes=4)
_ASK = "Prepare the general meeting of fund X"
_TITLE = "General meeting of fund X"
_DEFAULT_BASE_URL = "https://default.example/api/v1"
_DATABASE_URL = "postgresql+asyncpg://tools.example/portfoliflow"

_LIMITS = AdmissionLimits.for_machine(
    tenant_running=MAX_UNFINISHED_JOBS_PER_PERSON + 1,
    machine_running=MAX_UNFINISHED_JOBS_PER_PERSON + 1,
)
_ITEMS: list[dict[str, Any]] = [
    {
        "kind": "figure",
        "status": "pending",
        "fields": {"label": "NAV", "value": "12.4 EUR m"},
        "why": "step 1",
    },
    {
        "kind": "point",
        "status": "pending",
        "fields": {"text": "Ask the GP for the agenda"},
        "why": "step 2",
    },
]


async def _seed_user(app_engine: AsyncEngine, tenant_id: UUID, email: str) -> UUID:
    async with tenant_context(app_engine, tenant_id) as session:
        user = await UserRepository(session).create(email=email, password_hash="x" * 8)
    return user.id


async def _seed_case(app_engine: AsyncEngine, tenant_id: UUID, user_id: UUID) -> UUID:
    async with tenant_context(app_engine, tenant_id, user_id=user_id) as session:
        case = await CaseRepository(session).create(
            title=_TITLE, opened_by=user_id, opened_actor="pm", now=_T0
        )
    return case.id


async def _running_job(
    app_engine: AsyncEngine, seed_tenant, label: str
) -> tuple[JobRef, UUID, UUID]:
    """A tenant, a user, an open case and a job of that user on it, running."""
    tenant_id = await seed_tenant(f"{label} A")
    user_id = await _seed_user(app_engine, tenant_id, f"pm@{label.lower()}.example")
    case_id = await _seed_case(app_engine, tenant_id, user_id)
    async with tenant_context(app_engine, tenant_id, user_id=user_id) as session:
        filed = await start_job(
            DbStartStore(session),
            case_id=case_id,
            requested_by=user_id,
            ask=_ASK,
            now=_T1,
            limits=_LIMITS,
            machine_running=0,
        )
    assert isinstance(filed, StartFiled)
    async with tenant_context(app_engine, tenant_id, user_id=user_id) as session:
        await AgentJobRepository(session).start(filed.job.job_id, now=_T2)
    return filed.job, case_id, filed.proposal_id


def _store(app_engine: AsyncEngine, job: JobRef) -> DbJobStore:
    return DbJobStore(
        app_engine, job, default_base_url=_DEFAULT_BASE_URL, database_url=_DATABASE_URL
    )


# ---------------------------------------------------------------------------
# JS-01, JS-02: what a run reads
# ---------------------------------------------------------------------------


async def test_js01_the_facts_of_a_running_job(app_engine: AsyncEngine, seed_tenant) -> None:
    job, case_id, _ = await _running_job(app_engine, seed_tenant, "JS01")

    facts = await _store(app_engine, job).facts()

    async with tenant_context(app_engine, job.tenant_id) as session:
        case = await CaseRepository(session).get(case_id)
    assert case is not None
    assert facts.ask == _ASK
    assert facts.case_number == case.case_number
    assert facts.case_title == _TITLE
    assert JobLimits.from_record(dict(facts.limits)) == JobLimits.current()
    assert facts.started_at == _T2


async def test_js02_the_working_file_opens_on_its_heading_with_badge_and_title_beneath(
    app_engine: AsyncEngine, seed_tenant
) -> None:
    job, _, _ = await _running_job(app_engine, seed_tenant, "JS02")
    store = _store(app_engine, job)

    facts = await store.facts()
    file = await store.case_file(now=_T3)

    badge = f"CASE-{facts.case_number:04d} — {_TITLE}"
    assert file.text.splitlines()[:2] == ["The question", f"  {badge}"]
    assert file.live_threads == {}


async def test_js02_the_tool_context_names_the_tenant_and_the_requester(
    app_engine: AsyncEngine, seed_tenant
) -> None:
    job, _, _ = await _running_job(app_engine, seed_tenant, "JS02B")

    context = _store(app_engine, job).tool_context()

    assert context.tenant_id == job.tenant_id
    assert context.user_id == job.requested_by
    assert context.database_url == _DATABASE_URL


# ---------------------------------------------------------------------------
# JS-03, JS-04: the record
# ---------------------------------------------------------------------------


async def test_js03_a_step_is_opened_and_completed(app_engine: AsyncEngine, seed_tenant) -> None:
    job, _, _ = await _running_job(app_engine, seed_tenant, "JS03")
    store = _store(app_engine, job)
    usage = {"prompt_tokens": 200, "completion_tokens": 20, "total_tokens": 220}
    calls = [{"name": "get_case", "arguments": {"case_number": 31}}]

    step_id = await store.open_step(
        kind="work", now=_T3, title="Gather the figures", instruction="Read the NAV."
    )
    async with tenant_context(app_engine, job.tenant_id) as session:
        opened = await AgentJobRepository(session).list_steps(job.job_id)
    await store.complete_step(
        step_id,
        outcome="round_limit",
        now=_T4,
        note="NAV is 12.4 EUR m.",
        tool_calls=calls,
        model="model/work",
        usage=usage,
        usage_estimated=True,
    )
    async with tenant_context(app_engine, job.tenant_id) as session:
        completed = await AgentJobRepository(session).list_steps(job.job_id)

    assert [(step.id, step.kind, step.is_open) for step in opened] == [(step_id, "work", True)]
    assert len(completed) == 1
    step = completed[0]
    assert step.title == "Gather the figures"
    assert step.instruction == "Read the NAV."
    assert step.started_at == _T3
    assert step.ended_at == _T4
    assert step.outcome == "round_limit"
    assert step.note == "NAV is 12.4 EUR m."
    assert step.tool_calls == calls
    assert step.model == "model/work"
    assert step.usage == usage
    assert step.usage_estimated is True


async def test_js04_the_plan_and_the_usage_are_stored_on_the_job(
    app_engine: AsyncEngine, seed_tenant
) -> None:
    job, _, _ = await _running_job(app_engine, seed_tenant, "JS04")
    store = _store(app_engine, job)
    plan = {
        "steps": [{"title": "Gather the figures", "instruction": "Read the NAV."}],
        "press_queries": ["Fund X general meeting"],
        "steps_cut": 0,
        "press_queries_cut": 0,
    }
    usage = {"prompt_tokens": 300, "completion_tokens": 30, "total_tokens": 330}

    await store.store_plan(plan)
    await store.record_usage(usage=usage, estimated=True)

    async with tenant_context(app_engine, job.tenant_id) as session:
        row = await AgentJobRepository(session).get(job.job_id)
    assert row is not None
    assert row.state == "running"
    assert row.plan == plan
    assert row.usage == usage
    assert row.usage_estimated is True


# ---------------------------------------------------------------------------
# JS-05, JS-06: landing
# ---------------------------------------------------------------------------


async def test_js05_landing_stores_the_package_ends_the_job_and_writes_one_line(
    app_engine: AsyncEngine, seed_tenant
) -> None:
    job, case_id, proposal_id = await _running_job(app_engine, seed_tenant, "JS05")

    await _store(app_engine, job).land(items=_ITEMS, now=_T3)

    async with tenant_context(app_engine, job.tenant_id) as session:
        row = await AgentJobRepository(session).get(job.job_id)
        package = await CaseProposalRepository(session).get(proposal_id)
        entries = await CaseRepository(session).list_entries(case_id)
    assert row is not None
    assert row.state == "landed"
    assert row.ended_at == _T3
    assert row.reason is None
    assert package is not None
    assert package.items == _ITEMS
    assert package.landed_at == _T3
    assert package.resolved_at is None
    lines = [entry for entry in entries if entry.payload.get("event") == EVENT_JOB_LANDED]
    assert len(lines) == 1
    assert lines[0].payload["proposal_id"] == str(proposal_id)
    assert lines[0].payload["item_count"] == len(_ITEMS)


async def test_js05_a_job_that_reached_a_limit_lands_with_its_reason(
    app_engine: AsyncEngine, seed_tenant
) -> None:
    """ADR-0152 §5.2: the package is on the case, and the job's record says why it ended early."""
    job, _, proposal_id = await _running_job(app_engine, seed_tenant, "JS05C")
    reason = limit_reason_text("time")

    await _store(app_engine, job).land(items=_ITEMS, now=_T3, reason=reason)

    async with tenant_context(app_engine, job.tenant_id) as session:
        row = await AgentJobRepository(session).get(job.job_id)
        package = await CaseProposalRepository(session).get(proposal_id)
    assert row is not None
    assert row.state == "landed"
    assert row.reason == reason
    assert package is not None
    assert package.landed_at == _T3


async def test_js05_nothing_is_in_the_working_file_after_a_job_landed(
    app_engine: AsyncEngine, seed_tenant
) -> None:
    """An agent proposes (ADR-0152 §1.2, §14): the items wait in the package, pending."""
    job, case_id, proposal_id = await _running_job(app_engine, seed_tenant, "JS05B")

    await _store(app_engine, job).land(items=_ITEMS, now=_T3)

    async with tenant_context(app_engine, job.tenant_id) as session:
        assert await CaseThreadRepository(session).list_for_case(case_id) == []
        assert await CaseKeptRepository(session).list_for_case(case_id) == []
        assert await CaseFigureRepository(session).list_for_case(case_id) == []
        assert await CaseConversationRepository(session).list_for_case(case_id) == []
        assert await CasePointRepository(session).list_for_case(case_id) == []
        decisions = CaseDecisionRepository(session)
        assert await decisions.list_recorded(case_id) == []
        assert await decisions.get_draft(case_id) is None
        package = await CaseProposalRepository(session).get(proposal_id)
    assert package is not None
    assert [item["status"] for item in package.items] == ["pending", "pending"]


async def test_js06_landing_on_a_closed_case_is_refused_and_writes_nothing(
    app_engine: AsyncEngine, seed_tenant
) -> None:
    job, case_id, proposal_id = await _running_job(app_engine, seed_tenant, "JS06")
    async with tenant_context(app_engine, job.tenant_id, user_id=job.requested_by) as session:
        await CaseRepository(session).close(
            case_id, closed_by=job.requested_by, closing_note="done", now=_T3
        )

    with pytest.raises(LandingRefused):
        await _store(app_engine, job).land(items=_ITEMS, now=_T4)

    async with tenant_context(app_engine, job.tenant_id) as session:
        row = await AgentJobRepository(session).get(job.job_id)
        package = await CaseProposalRepository(session).get(proposal_id)
        entries = await CaseRepository(session).list_entries(case_id)
    assert row is not None
    assert row.state == "running"
    assert row.ended_at is None
    assert package is not None
    assert package.landed_at is None
    assert package.items == []
    assert [e for e in entries if e.payload.get("event") == EVENT_JOB_LANDED] == []


# ---------------------------------------------------------------------------
# JS-07, JS-08: a job's end
# ---------------------------------------------------------------------------


async def test_js07_a_job_that_has_ended_refuses_every_call(
    app_engine: AsyncEngine, seed_tenant
) -> None:
    job, _, _ = await _running_job(app_engine, seed_tenant, "JS07")
    store = _store(app_engine, job)
    step_id = await store.open_step(kind="plan", now=_T3)
    async with tenant_context(app_engine, job.tenant_id, user_id=job.requested_by) as session:
        await AgentJobRepository(session).stop(job.job_id, stopped_by=job.requested_by, now=_T4)

    with pytest.raises(JobOver):
        await store.facts()
    with pytest.raises(JobOver):
        await store.standing()
    with pytest.raises(JobOver):
        await store.case_file(now=_T4)
    with pytest.raises(JobOver):
        await store.open_step(kind="press", now=_T4, title="Fund X")
    with pytest.raises(JobOver):
        await store.complete_step(step_id, outcome="ended", now=_T4)
    with pytest.raises(JobOver):
        await store.record_step(step_id, tool_calls=[], job_usage={"total_tokens": 1})
    with pytest.raises(JobOver):
        await store.store_plan({"steps": []})
    with pytest.raises(JobOver):
        await store.record_usage(usage={"total_tokens": 1}, estimated=False)
    with pytest.raises(JobOver):
        await store.land(items=_ITEMS, now=_T4)
    with pytest.raises(JobOver):
        await store.fail(reason=STEP_FAILED_REASON, now=_T4)

    async with tenant_context(app_engine, job.tenant_id) as session:
        row = await AgentJobRepository(session).get(job.job_id)
        steps = await AgentJobRepository(session).list_steps(job.job_id)
    assert row is not None
    assert row.state == "stopped"
    assert row.plan is None
    assert row.usage == {}
    assert [(step.kind, step.outcome) for step in steps] == [("plan", "stopped")]


async def test_js08_a_failed_job_carries_the_reason_and_its_open_step_ends_with_it(
    app_engine: AsyncEngine, seed_tenant
) -> None:
    job, case_id, proposal_id = await _running_job(app_engine, seed_tenant, "JS08")
    store = _store(app_engine, job)
    await store.open_step(kind="work", now=_T3, title="Gather the figures")

    await store.fail(reason=STEP_FAILED_REASON, now=_T4)

    async with tenant_context(app_engine, job.tenant_id) as session:
        row = await AgentJobRepository(session).get(job.job_id)
        steps = await AgentJobRepository(session).list_steps(job.job_id)
        package = await CaseProposalRepository(session).get(proposal_id)
        entries = await CaseRepository(session).list_entries(case_id)
    assert row is not None
    assert row.state == "failed"
    assert row.reason == STEP_FAILED_REASON
    assert row.ended_at == _T4
    assert [(step.outcome, step.ended_at) for step in steps] == [("failed", _T4)]
    assert package is not None
    assert package.landed_at is None
    assert package.items == []
    assert package.resolved_at == _T4
    lines = [entry for entry in entries if entry.payload.get("event") == EVENT_JOB_ENDED]
    assert len(lines) == 1
    assert lines[0].payload["proposal_id"] == str(proposal_id)
    assert lines[0].payload["reason"] == "failed"
    assert lines[0].payload["text"] == JOB_ENDED_TEXTS["failed"]


async def test_js11_a_job_that_fails_on_a_closed_case_writes_nothing_to_the_case(
    app_engine: AsyncEngine, seed_tenant
) -> None:
    job, case_id, proposal_id = await _running_job(app_engine, seed_tenant, "JS11")
    async with tenant_context(app_engine, job.tenant_id, user_id=job.requested_by) as session:
        await CaseRepository(session).close(
            case_id, closed_by=job.requested_by, closing_note="done", now=_T3
        )
    async with tenant_context(app_engine, job.tenant_id) as session:
        case_before = await CaseRepository(session).get(case_id)
        entries_before = await CaseRepository(session).list_entries(case_id)
        package_before = await CaseProposalRepository(session).get(proposal_id)

    await _store(app_engine, job).fail(reason=STEP_FAILED_REASON, now=_T4)

    async with tenant_context(app_engine, job.tenant_id) as session:
        row = await AgentJobRepository(session).get(job.job_id)
        case_after = await CaseRepository(session).get(case_id)
        entries_after = await CaseRepository(session).list_entries(case_id)
        package_after = await CaseProposalRepository(session).get(proposal_id)
    assert row is not None
    assert row.state == "failed"
    assert row.reason == STEP_FAILED_REASON
    assert row.ended_at == _T4
    assert case_before is not None
    assert case_before.state == "closed"
    assert case_after == case_before
    assert entries_after == entries_before
    assert package_after == package_before
    assert [e for e in entries_after if e.payload.get("event") == EVENT_JOB_ENDED] == []


async def test_js12_a_failure_that_meets_a_landed_job_is_refused_and_closes_nothing(
    app_engine: AsyncEngine, seed_tenant
) -> None:
    job, case_id, proposal_id = await _running_job(app_engine, seed_tenant, "JS12")
    store = _store(app_engine, job)
    await store.land(items=_ITEMS, now=_T3)

    with pytest.raises(JobOver):
        await store.fail(reason=STEP_FAILED_REASON, now=_T4)

    async with tenant_context(app_engine, job.tenant_id) as session:
        row = await AgentJobRepository(session).get(job.job_id)
        package = await CaseProposalRepository(session).get(proposal_id)
        entries = await CaseRepository(session).list_entries(case_id)
    assert row is not None
    assert row.state == "landed"
    assert row.ended_at == _T3
    assert package is not None
    assert package.items == _ITEMS
    assert package.landed_at == _T3
    assert package.resolved_at is None
    assert [e for e in entries if e.payload.get("event") == EVENT_JOB_ENDED] == []


async def test_js13_what_a_running_job_stands_on(app_engine: AsyncEngine, seed_tenant) -> None:
    job, case_id, _ = await _running_job(app_engine, seed_tenant, "JS13")
    store = _store(app_engine, job)

    at_first = await store.standing()
    async with tenant_context(app_engine, job.tenant_id) as session:
        await UserRepository(session).set_active(job.requested_by, False)
    without_requester = await store.standing()
    async with tenant_context(app_engine, job.tenant_id, user_id=job.requested_by) as session:
        await CaseRepository(session).close(
            case_id, closed_by=job.requested_by, closing_note="done", now=_T3
        )
    without_both = await store.standing()

    assert at_first == Standing(case_open=True, requester_active=True)
    assert without_requester == Standing(case_open=True, requester_active=False)
    assert without_both == Standing(case_open=False, requester_active=False)


async def test_js14_a_failed_step_keeps_its_model_and_usage_when_the_job_fails_after_it(
    app_engine: AsyncEngine, seed_tenant
) -> None:
    job, _, _ = await _running_job(app_engine, seed_tenant, "JS14")
    store = _store(app_engine, job)
    usage = {"prompt_tokens": 200, "completion_tokens": 20, "total_tokens": 220}
    step_id = await store.open_step(kind="work", now=_T2, title="Gather the figures")

    await store.complete_step(
        step_id, outcome="failed", now=_T3, tool_calls=[], model="model/work", usage=usage
    )
    await store.fail(reason=STEP_FAILED_REASON, now=_T4)

    async with tenant_context(app_engine, job.tenant_id) as session:
        row = await AgentJobRepository(session).get(job.job_id)
        steps = await AgentJobRepository(session).list_steps(job.job_id)
    assert row is not None
    assert row.state == "failed"
    assert len(steps) == 1
    assert steps[0].outcome == "failed"
    assert steps[0].ended_at == _T3
    assert steps[0].model == "model/work"
    assert steps[0].usage == usage


# ---------------------------------------------------------------------------
# JS-15: what an open step has left so far (ADR-0152 §11)
# ---------------------------------------------------------------------------

_CALLS = [{"name": "get_case", "arguments": {"case_number": 31}}]
_STEP_USAGE = {"prompt_tokens": 200, "completion_tokens": 20, "total_tokens": 220}
_JOB_USAGE = {"prompt_tokens": 300, "completion_tokens": 30, "total_tokens": 330}


async def _job_and_steps(app_engine: AsyncEngine, job: JobRef) -> tuple[Any, list[Any]]:
    async with tenant_context(app_engine, job.tenant_id) as session:
        row = await AgentJobRepository(session).get(job.job_id)
        steps = await AgentJobRepository(session).list_steps(job.job_id)
    assert row is not None
    return row, steps


async def test_js15_an_open_steps_record_and_the_jobs_sum_are_written_together(
    app_engine: AsyncEngine, seed_tenant
) -> None:
    job, _, _ = await _running_job(app_engine, seed_tenant, "JS15")
    store = _store(app_engine, job)
    step_id = await store.open_step(kind="work", now=_T3, title="Gather the figures")

    await store.record_step(
        step_id,
        tool_calls=[],
        model="model/work",
        usage=_STEP_USAGE,
        usage_estimated=True,
        job_usage=_JOB_USAGE,
        job_usage_estimated=True,
    )

    row, [step] = await _job_and_steps(app_engine, job)
    assert (row.state, row.usage, row.usage_estimated) == ("running", _JOB_USAGE, True)
    assert step.is_open
    assert (step.tool_calls, step.model) == ([], "model/work")
    assert (step.usage, step.usage_estimated) == (_STEP_USAGE, True)

    # A tool was called: the step's row is written, the job's sum is not.
    await store.record_step(step_id, tool_calls=_CALLS, usage=_STEP_USAGE, usage_estimated=True)

    row, [step] = await _job_and_steps(app_engine, job)
    assert (row.usage, row.usage_estimated) == (_JOB_USAGE, True)
    assert step.is_open
    assert (step.tool_calls, step.model) == (_CALLS, "model/work")


async def test_js15_a_stopped_job_keeps_what_its_open_step_had_on_record(
    app_engine: AsyncEngine, seed_tenant
) -> None:
    job, _, _ = await _running_job(app_engine, seed_tenant, "JS15S")
    store = _store(app_engine, job)
    step_id = await store.open_step(kind="work", now=_T3, title="Gather the figures")
    await store.record_step(
        step_id, tool_calls=_CALLS, model="model/work", usage=_STEP_USAGE, job_usage=_JOB_USAGE
    )
    async with tenant_context(app_engine, job.tenant_id, user_id=job.requested_by) as session:
        await AgentJobRepository(session).stop(job.job_id, stopped_by=job.requested_by, now=_T4)

    row, [step] = await _job_and_steps(app_engine, job)
    assert (row.state, row.usage) == ("stopped", _JOB_USAGE)
    assert (step.outcome, step.ended_at) == ("stopped", _T4)
    assert (step.tool_calls, step.model, step.usage) == (_CALLS, "model/work", _STEP_USAGE)


async def test_js15_a_record_the_step_does_not_take_leaves_the_jobs_sum_unwritten(
    app_engine: AsyncEngine, seed_tenant
) -> None:
    """One transaction: the sum is not written when the step's row is refused."""
    job, _, _ = await _running_job(app_engine, seed_tenant, "JS15T")
    store = _store(app_engine, job)
    step_id = await store.open_step(kind="work", now=_T3)
    await store.complete_step(step_id, outcome="ended", now=_T4, usage=_STEP_USAGE)

    with pytest.raises(AgentJobStateInvalid):
        await store.record_step(step_id, tool_calls=_CALLS, job_usage=_JOB_USAGE)

    row, [step] = await _job_and_steps(app_engine, job)
    assert (row.state, row.usage) == ("running", {})
    assert (step.tool_calls, step.usage) == ([], _STEP_USAGE)


# ---------------------------------------------------------------------------
# JS-09: the model of a call
# ---------------------------------------------------------------------------


def _resolver_class(config: dict[str, str], seen: list[tuple[Any, ...]]) -> type:
    """A stand-in for ``CredentialResolver``: one credential, the given config."""

    class _Resolver:
        def __init__(self, session: Any = None) -> None:
            seen.append(("session", session is not None))

        async def resolve(self, provider: str, *, tenant_id: UUID, user_id: UUID) -> Any:
            seen.append(("resolve", provider, tenant_id, user_id))
            return ProviderCredential(provider=provider, payload={"api_key": "key-of-the-job"})

        async def resolve_config(
            self, provider: str, key: str, *, user_id: UUID | None = None
        ) -> str | None:
            seen.append(("config", provider, key, user_id))
            return config.get(key)

    return _Resolver


async def test_js09_the_model_is_resolved_for_the_jobs_tenant_and_requester(
    app_engine: AsyncEngine, seed_tenant, monkeypatch: pytest.MonkeyPatch
) -> None:
    job, _, _ = await _running_job(app_engine, seed_tenant, "JS09")
    seen: list[tuple[Any, ...]] = []
    config = {"model": "model/of-the-requester", "base_url": "https://tenant.example/v1"}
    monkeypatch.setattr("services.agents.store.CredentialResolver", _resolver_class(config, seen))

    llm = await _store(app_engine, job).resolve_llm()

    assert llm.model == "model/of-the-requester"
    assert llm.base_url == "https://tenant.example/v1"
    assert llm.api_key == "key-of-the-job"
    assert seen == [
        ("session", True),
        ("resolve", "openrouter", job.tenant_id, job.requested_by),
        ("config", "openrouter", "model", job.requested_by),
        ("config", "openrouter", "base_url", None),
    ]


async def test_js09_without_a_configured_model_or_endpoint_the_defaults_apply(
    app_engine: AsyncEngine, seed_tenant, monkeypatch: pytest.MonkeyPatch
) -> None:
    job, _, _ = await _running_job(app_engine, seed_tenant, "JS09B")
    monkeypatch.setattr("services.agents.store.CredentialResolver", _resolver_class({}, []))

    llm = await _store(app_engine, job).resolve_llm()

    assert llm.model == DEFAULT_MODEL
    assert llm.base_url == _DEFAULT_BASE_URL


# ---------------------------------------------------------------------------
# JS-10: the press's own call
# ---------------------------------------------------------------------------


async def test_js10_the_press_resolves_in_the_tenants_context_and_reads_off_the_loop(
    app_engine: AsyncEngine, seed_tenant, monkeypatch: pytest.MonkeyPatch
) -> None:
    job, _, _ = await _running_job(app_engine, seed_tenant, "JS10")
    query = "Fund X general meeting"
    research_llm = SimpleNamespace(model="model/research")
    found = PressFound()
    seen: dict[str, Any] = {}

    async def _resolve(resolver: Any, *, tenant_id: UUID, user_id: UUID) -> Any:
        seen["resolved_for"] = (tenant_id, user_id)
        return research_llm

    def _read(asked: str, llm: Any) -> PressFound:
        seen["read"] = (asked, llm, threading.get_ident())
        return found

    monkeypatch.setattr("services.agents.store.resolve_research_llm", _resolve)
    monkeypatch.setattr("services.agents.store._read_press_as_shipped", _read)

    result = await FeedPress(app_engine, job)(query)

    assert result is found
    assert seen["resolved_for"] == (job.tenant_id, job.requested_by)
    asked, llm, thread = seen["read"]
    assert asked == query
    assert llm is research_llm
    assert thread != threading.get_ident()
