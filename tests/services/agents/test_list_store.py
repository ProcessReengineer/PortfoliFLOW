# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (c) 2025-2026 Sönke Pinkernelle

"""What the Agents Section lists, against the live compose Postgres (ADR-0152 §10.1, §10.5).

:func:`services.agents.store.read_job_list`: the jobs of a tenant in their
two groups, each row with its case, its people and its step, and what the
filters keep. The words of a row are pinned without a database in
``test_surface.py``; here they are read from a record.

Coverage
--------
* LS-01: a tenant without a job lists nothing and says so; a tenant reads
  none of another's jobs.
* LS-02: the running jobs oldest ask first, the queued ones in arrival
  order with their places and reasons, the ended ones newest ask first;
  every row names its case and its people; every job is listed for a reader
  who asked for none of them.
* LS-03: the filters — at work, one final state, a case, the reader's own —
  and that a place is counted among all queued jobs, whatever a filter keeps;
  a case no job is on is no filter.
* LS-04: the ended jobs are returned up to the number asked for, and the
  list says whether there are more.

All moments are fixed; the limits are read from their module.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta
from uuid import UUID, uuid4

from sqlalchemy.ext.asyncio import AsyncEngine

from core.repositories import (
    AgentJobRepository,
    CaseProposalRepository,
    tenant_context,
)
from services.agents.admission import AdmissionLimits
from services.agents.limits import MAX_RUNNING_JOBS_PER_PERSON, MAX_UNFINISHED_JOBS_PER_PERSON
from services.agents.store import read_job_list
from services.agents.surface import JobList, StepCell
from tests.services.agents._job_seed import ASKED_AT, STARTED_AT, file_job, seed_case

_NOW = ASKED_AT + timedelta(hours=1)
_LIMITS = AdmissionLimits.for_machine(
    tenant_running=MAX_UNFINISHED_JOBS_PER_PERSON + 1,
    machine_running=MAX_UNFINISHED_JOBS_PER_PERSON + 1,
)
_ITEMS = [
    {"kind": "point", "status": "pending", "fields": {"text": "Ask the GP for the agenda"}},
    {"kind": "point", "status": "pending", "fields": {"text": "Check the fee step-down"}},
]
_PLAN = {"steps": [{"title": "Read the reports", "instruction": "Read."}], "press_queries": []}


@dataclass(frozen=True)
class _Scene:
    """Two members, a case each, and jobs in five states."""

    tenant_id: UUID
    anna: UUID
    ben: UUID
    anna_case: UUID
    ben_case: UUID
    anna_running: list[UUID]
    ben_queued: UUID
    anna_queued: UUID
    ben_landed: UUID
    ben_stopped: UUID


def _minutes(count: int) -> timedelta:
    return timedelta(minutes=count)


async def _scene(app_engine: AsyncEngine, seed_tenant, label: str) -> _Scene:
    tenant_id = await seed_tenant(f"{label} A")
    anna, anna_case = await seed_case(app_engine, tenant_id, f"anna@{label.lower()}.example")
    ben, ben_case = await seed_case(app_engine, tenant_id, f"ben@{label.lower()}.example")

    # Ben's two jobs that end, asked first.
    landed = await file_job(app_engine, tenant_id, ben, ben_case, asked_at=ASKED_AT, running=True)
    stopped = await file_job(
        app_engine, tenant_id, ben, ben_case, asked_at=ASKED_AT + _minutes(1), running=True
    )
    async with tenant_context(app_engine, tenant_id, user_id=ben) as session:
        jobs = AgentJobRepository(session)
        plan = await jobs.open_step(landed.job.job_id, kind="plan", now=STARTED_AT)
        await jobs.complete_step(plan.id, outcome="ended", now=STARTED_AT, note="Planned.")
        await jobs.store_plan(landed.job.job_id, _PLAN)
        work = await jobs.open_step(
            landed.job.job_id,
            kind="work",
            now=STARTED_AT,
            title="Read the reports",
            instruction="Read.",
        )
        await jobs.complete_step(work.id, outcome="ended", now=STARTED_AT, note="Read.")
        ended_at = STARTED_AT + _minutes(9)
        await CaseProposalRepository(session).land(landed.proposal_id, items=_ITEMS, now=ended_at)
        await jobs.land(landed.job.job_id, now=ended_at)
        await jobs.stop(stopped.job.job_id, stopped_by=anna, now=ended_at)

    # Anna's three that run, then one of Ben's and one of hers that wait.
    anna_running = []
    for minute in range(MAX_RUNNING_JOBS_PER_PERSON):
        filed = await file_job(
            app_engine,
            tenant_id,
            anna,
            anna_case,
            asked_at=ASKED_AT + _minutes(10 + minute),
            running=True,
        )
        anna_running.append(filed.job.job_id)
    ben_queued = await file_job(
        app_engine, tenant_id, ben, ben_case, asked_at=ASKED_AT + _minutes(20)
    )
    anna_queued = await file_job(
        app_engine, tenant_id, anna, anna_case, asked_at=ASKED_AT + _minutes(21)
    )
    assert anna_queued.reason == "person"
    return _Scene(
        tenant_id=tenant_id,
        anna=anna,
        ben=ben,
        anna_case=anna_case,
        ben_case=ben_case,
        anna_running=anna_running,
        ben_queued=ben_queued.job.job_id,
        anna_queued=anna_queued.job.job_id,
        ben_landed=landed.job.job_id,
        ben_stopped=stopped.job.job_id,
    )


async def _read(app_engine: AsyncEngine, tenant_id: UUID, reader: UUID, **filters) -> JobList:
    async with tenant_context(app_engine, tenant_id, user_id=reader) as session:
        return await read_job_list(
            session,
            reader_id=reader,
            reader_is_owner=False,
            limits=_LIMITS,
            now=_NOW,
            **filters,
        )


def _ids(rows) -> list[UUID]:
    return [row.job_id for row in rows]


# ---------------------------------------------------------------------------
# LS-01: nothing to list
# ---------------------------------------------------------------------------


async def test_ls01_a_tenant_without_a_job_lists_nothing_and_says_so(
    app_engine: AsyncEngine, seed_tenant
) -> None:
    tenant_id = await seed_tenant("LS-01 A")
    reader, _ = await seed_case(app_engine, tenant_id, "pm@ls-01.example")

    assert await _read(app_engine, tenant_id, reader) == JobList(any_job=False)
    assert await _read(app_engine, tenant_id, reader, state="landed", mine=True) == JobList(
        any_job=False
    )


async def test_ls01_a_tenant_reads_none_of_anothers_jobs(
    app_engine: AsyncEngine, seed_tenant
) -> None:
    scene = await _scene(app_engine, seed_tenant, "LS-01b")
    other = await seed_tenant("LS-01b B")
    reader, _ = await seed_case(app_engine, other, "pm@ls-01b-other.example")

    assert await _read(app_engine, other, reader) == JobList(any_job=False)
    assert (await _read(app_engine, scene.tenant_id, scene.anna)).any_job is True


# ---------------------------------------------------------------------------
# LS-02: the two groups and what a row names
# ---------------------------------------------------------------------------


async def test_ls02_the_jobs_at_work_and_the_ended_ones_each_in_their_order(
    app_engine: AsyncEngine, seed_tenant
) -> None:
    scene = await _scene(app_engine, seed_tenant, "LS-02")

    listed = await _read(app_engine, scene.tenant_id, scene.anna)

    assert _ids(listed.running) == scene.anna_running
    assert _ids(listed.queued) == [scene.ben_queued, scene.anna_queued]
    assert _ids(listed.ended) == [scene.ben_stopped, scene.ben_landed]
    assert listed.has_older is False
    assert {case.case_id for case in listed.cases} == {scene.anna_case, scene.ben_case}
    assert [case.case_number for case in listed.cases] == sorted(
        (case.case_number for case in listed.cases), reverse=True
    )


async def test_ls02_a_row_names_its_case_its_people_and_its_step(
    app_engine: AsyncEngine, seed_tenant
) -> None:
    scene = await _scene(app_engine, seed_tenant, "LS-02b")

    listed = await _read(app_engine, scene.tenant_id, scene.anna)

    ben_waits, anna_waits = listed.queued
    assert ben_waits.step == StepCell("1st in the queue", None)
    assert anna_waits.step == StepCell("2nd in the queue", "Your three agents are at work.")
    assert (anna_waits.requester, anna_waits.requester_is_reader) == (
        "anna@ls-02b.example",
        True,
    )
    assert (ben_waits.requester, ben_waits.requester_is_reader) == ("ben@ls-02b.example", False)
    assert (anna_waits.may_stop, ben_waits.may_stop) == (True, False)
    assert anna_waits.case_id == scene.anna_case
    assert anna_waits.case_title == "General meeting"
    assert {case.case_number for case in listed.cases} == {
        anna_waits.case_number,
        ben_waits.case_number,
    }
    assert [row.step for row in listed.running] == [
        StepCell("Planning", "the step count follows with the plan")
    ] * len(scene.anna_running)
    assert (anna_waits.since, anna_waits.since_sub) == ("09:21", "39 min")

    stopped, landed = listed.ended
    assert stopped.step == StepCell("Stopped while planning", "by anna@ls-02b.example")
    assert landed.step == StepCell("1 of 1 steps", "2 items to review on the case")
    assert (landed.since, landed.since_sub) == ("09:00", "ended 09:10")
    assert (stopped.may_stop, landed.may_stop) == (False, False)


async def test_ls02_every_job_is_listed_for_a_reader_who_asked_for_none(
    app_engine: AsyncEngine, seed_tenant
) -> None:
    """A case has no reader list: a job is visible to every member (ADR-0152 §10.5)."""
    scene = await _scene(app_engine, seed_tenant, "LS-02c")
    carol, _ = await seed_case(app_engine, scene.tenant_id, "carol@ls-02c.example")

    listed = await _read(app_engine, scene.tenant_id, carol)
    as_anna = await _read(app_engine, scene.tenant_id, scene.anna)

    assert _ids(listed.running) == _ids(as_anna.running)
    assert _ids(listed.queued) == _ids(as_anna.queued)
    assert _ids(listed.ended) == _ids(as_anna.ended)
    assert not any(row.may_stop or row.requester_is_reader for row in listed.running)
    assert listed.queued[1].step.sub == "anna@ls-02c.example's three agents are at work."


# ---------------------------------------------------------------------------
# LS-03: the filters
# ---------------------------------------------------------------------------


async def test_ls03_the_state_filter_keeps_one_group_or_one_final_state(
    app_engine: AsyncEngine, seed_tenant
) -> None:
    scene = await _scene(app_engine, seed_tenant, "LS-03")
    everything = await _read(app_engine, scene.tenant_id, scene.anna)

    at_work = await _read(app_engine, scene.tenant_id, scene.anna, state="at-work")
    assert (_ids(at_work.running), _ids(at_work.queued)) == (
        _ids(everything.running),
        _ids(everything.queued),
    )
    assert (at_work.ended, at_work.has_older) == ((), False)

    landed = await _read(app_engine, scene.tenant_id, scene.anna, state="landed")
    assert (landed.running, landed.queued) == ((), ())
    assert _ids(landed.ended) == [scene.ben_landed]
    assert (await _read(app_engine, scene.tenant_id, scene.anna, state="failed")).ended == ()

    # A value the filter does not offer is no filter.
    assert await _read(app_engine, scene.tenant_id, scene.anna, state="paused") == everything
    # The filter's cases are the tenant's, whatever the list keeps.
    assert landed.cases == everything.cases


async def test_ls03_the_case_filter_and_the_readers_own(
    app_engine: AsyncEngine, seed_tenant
) -> None:
    scene = await _scene(app_engine, seed_tenant, "LS-03b")

    on_bens_case = await _read(app_engine, scene.tenant_id, scene.anna, case_id=scene.ben_case)
    assert on_bens_case.running == ()
    assert _ids(on_bens_case.queued) == [scene.ben_queued]
    assert _ids(on_bens_case.ended) == [scene.ben_stopped, scene.ben_landed]

    mine = await _read(app_engine, scene.tenant_id, scene.anna, mine=True)
    assert _ids(mine.running) == scene.anna_running
    assert _ids(mine.queued) == [scene.anna_queued]
    assert mine.ended == ()
    # The place is counted among all of the tenant's queued jobs.
    assert mine.queued[0].step.lead == "2nd in the queue"

    bens_ended = await _read(
        app_engine, scene.tenant_id, scene.ben, mine=True, state="stopped", case_id=scene.ben_case
    )
    assert _ids(bens_ended.ended) == [scene.ben_stopped]


async def test_ls03_a_case_no_job_is_on_is_no_filter(app_engine: AsyncEngine, seed_tenant) -> None:
    scene = await _scene(app_engine, seed_tenant, "LS-03c")

    everything = await _read(app_engine, scene.tenant_id, scene.anna)
    assert await _read(app_engine, scene.tenant_id, scene.anna, case_id=uuid4()) == everything

    # The other filters are still read.
    at_work = await _read(app_engine, scene.tenant_id, scene.anna, state="at-work")
    narrowed = await _read(
        app_engine, scene.tenant_id, scene.anna, state="at-work", case_id=uuid4()
    )
    assert narrowed == at_work and narrowed.ended == ()


# ---------------------------------------------------------------------------
# LS-04: the ended jobs, as many as asked for
# ---------------------------------------------------------------------------


async def test_ls04_the_ended_jobs_up_to_the_number_asked_for(
    app_engine: AsyncEngine, seed_tenant
) -> None:
    scene = await _scene(app_engine, seed_tenant, "LS-04")

    first_page = await _read(app_engine, scene.tenant_id, scene.anna, ended_shown=1)
    assert _ids(first_page.ended) == [scene.ben_stopped]
    assert first_page.has_older is True
    # The jobs at work are listed in full whatever the ended group shows.
    assert len(first_page.running) == len(scene.anna_running)

    both = await _read(app_engine, scene.tenant_id, scene.anna, ended_shown=2)
    assert _ids(both.ended) == [scene.ben_stopped, scene.ben_landed]
    assert both.has_older is False
