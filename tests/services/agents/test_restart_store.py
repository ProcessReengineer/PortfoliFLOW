# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (c) 2025-2026 Sönke Pinkernelle

"""The start-up walk's store against the live compose Postgres (ADR-0152 §8.3, §8.5).

:class:`services.agents.store.DbRestartStore`. The walk itself is proven in
``test_restart.py``; the tenants are read on the platform role in
``tests/services/test_platform_role_consumers.py`` (S-6).

Coverage
--------
* RW-01: a tenant's running and queued jobs are returned, each with what the
  queue needs of it; another tenant's are not.
* RW-02: an interrupted job leaves its step record — the open step's tools,
  usage and model as they were written — a package closed without items and
  one ``job_ended`` line; a second time nothing is written.
* RW-03: on a closed case only the job's row is written.
* RW-04: a queued job is not interrupted.
"""

from __future__ import annotations

from datetime import timedelta

from sqlalchemy.ext.asyncio import AsyncEngine

from core.repositories import CaseRepository, tenant_context
from services.agents.restart import LeftOnRecord, WaitingJob
from services.agents.store import DbJobStore, DbQueueStore, DbRestartStore
from services.agents.wording import RESTARTED_REASON
from tests.services.agents._job_seed import (
    ASKED_AT,
    STARTED_AT,
    assert_interrupted_and_told,
    file_job,
    on_record,
    seed_case,
)

_LATER = STARTED_AT + timedelta(minutes=1)
_RESTART = STARTED_AT + timedelta(minutes=5)


def _store(app_engine: AsyncEngine, superuser_engine: AsyncEngine) -> DbRestartStore:
    return DbRestartStore(app_engine, privileged_engine=superuser_engine)


async def test_rw01_a_tenants_unfinished_jobs_are_returned_and_no_other_tenants(
    app_engine: AsyncEngine, superuser_engine: AsyncEngine, seed_tenant
) -> None:
    tenant_id = await seed_tenant("RW01 A")
    other_id = await seed_tenant("RW01 B")
    user_id, case_id = await seed_case(app_engine, tenant_id, "pm@rw01a.example")
    other_user, other_case = await seed_case(app_engine, other_id, "pm@rw01b.example")
    running = await file_job(app_engine, tenant_id, user_id, case_id, running=True)
    waits = await file_job(app_engine, tenant_id, user_id, case_id, asked_at=STARTED_AT)
    newest = await file_job(app_engine, tenant_id, user_id, case_id, asked_at=_LATER)
    await file_job(app_engine, other_id, other_user, other_case, running=True)
    await DbQueueStore(app_engine).set_reasons(tenant_id, [(waits.job.job_id, "tenant")])

    left = await _store(app_engine, superuser_engine).left_on_record(tenant_id)

    assert left == LeftOnRecord(
        running=(running.job,),
        queued=(
            WaitingJob(job=waits.job, reason="tenant", requested_at=STARTED_AT),
            WaitingJob(job=newest.job, reason=None, requested_at=_LATER),
        ),
    )


async def test_rw02_an_interrupted_job_leaves_its_steps_a_closed_package_and_one_line(
    app_engine: AsyncEngine, superuser_engine: AsyncEngine, seed_tenant
) -> None:
    tenant_id = await seed_tenant("RW02")
    user_id, case_id = await seed_case(app_engine, tenant_id, "pm@rw02.example")
    filed = await file_job(app_engine, tenant_id, user_id, case_id, running=True)
    steps = DbJobStore(app_engine, filed.job, default_base_url="", database_url="")
    ended = await steps.open_step(kind="plan", now=STARTED_AT)
    await steps.complete_step(ended, outcome="ended", now=_LATER, note="done")
    at_work = await steps.open_step(kind="work", now=_LATER, title="Gather the figures")
    calls = [{"name": "get_case", "arguments": {"case_number": 31}}]
    usage = {"prompt_tokens": 200, "completion_tokens": 20, "total_tokens": 220}
    await steps.record_step(
        at_work, tool_calls=calls, model="model/work", usage=usage, job_usage=usage
    )
    store = _store(app_engine, superuser_engine)

    assert await store.interrupt(filed.job, reason=RESTARTED_REASON, now=_RESTART) is True

    record = await on_record(app_engine, filed)
    assert_interrupted_and_told(record, reason=RESTARTED_REASON)
    assert record.job.ended_at == _RESTART
    assert [(step.kind, step.outcome, step.ended_at) for step in record.steps] == [
        ("plan", "ended", _LATER),
        ("work", "interrupted", _RESTART),
    ]
    assert record.steps[0].note == "done"
    # What the step's calls had left before the restart stays on its row (ADR-0152 §11).
    interrupted = record.steps[1]
    assert (interrupted.tool_calls, interrupted.model) == (calls, "model/work")
    assert (interrupted.usage, interrupted.note) == (usage, None)
    assert record.job.usage == usage

    again = await store.interrupt(
        filed.job, reason=RESTARTED_REASON, now=_RESTART + timedelta(minutes=1)
    )
    assert again is False
    assert await on_record(app_engine, filed) == record


async def test_rw03_on_a_closed_case_only_the_jobs_row_is_written(
    app_engine: AsyncEngine, superuser_engine: AsyncEngine, seed_tenant
) -> None:
    tenant_id = await seed_tenant("RW03")
    user_id, case_id = await seed_case(app_engine, tenant_id, "pm@rw03.example")
    filed = await file_job(app_engine, tenant_id, user_id, case_id, running=True)
    async with tenant_context(app_engine, tenant_id, user_id=user_id) as session:
        await CaseRepository(session).close(
            case_id, closed_by=user_id, closing_note="done", now=_LATER
        )
    before = await on_record(app_engine, filed)

    ended = await _store(app_engine, superuser_engine).interrupt(
        filed.job, reason=RESTARTED_REASON, now=_RESTART
    )

    assert ended is True
    after = await on_record(app_engine, filed)
    assert (after.job.state, after.job.ended_at) == ("interrupted", _RESTART)
    assert (after.package, after.case, after.entries) == (
        before.package,
        before.case,
        before.entries,
    )


async def test_rw04_a_queued_job_is_not_interrupted(
    app_engine: AsyncEngine, superuser_engine: AsyncEngine, seed_tenant
) -> None:
    tenant_id = await seed_tenant("RW04")
    user_id, case_id = await seed_case(app_engine, tenant_id, "pm@rw04.example")
    filed = await file_job(app_engine, tenant_id, user_id, case_id, asked_at=ASKED_AT)
    before = await on_record(app_engine, filed)

    ended = await _store(app_engine, superuser_engine).interrupt(
        filed.job, reason=RESTARTED_REASON, now=_RESTART
    )

    assert ended is False
    assert await on_record(app_engine, filed) == before
