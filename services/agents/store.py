# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (c) 2025-2026 Sönke Pinkernelle

"""The agents' way to the database and to the press: the adapters (ADR-0152 §2, §7.3, §8).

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

:class:`DbJobStore` is the :class:`services.agents.job.JobStore` of one job.
Unlike a start it owns its transactions: every call opens the tenant's
context, does its reads or its write and commits, so no transaction stays
open across a model call. A write to a job that has ended raises
:class:`services.agents.job.JobOver`. What an open step has left so far and
the job's sum are one call and one transaction (ADR-0152 §11). Landing is
one call with three writes — the job's end, the package and the
``job_landed`` line — and they stand or fall together. So is failing: the
job's end, its requested package closed without items and the ``job_ended``
line (ADR-0152 §8.3, §8.4). In
both the job's row is written first, so whatever ends a job decides under
the row's lock whether the job is still its to end; a failure that meets a
landed job is refused and closes nothing. On a closed case a failing job
writes its own row and nothing else. What a job stands on besides its record
— its case and its requester — is read by one function for the run and for
the queue; what follows from it is :func:`services.agents.job.end_reason`'s
to say.

:class:`FeedPress` is the :class:`services.agents.job.Press` of one job: it
resolves the tenant's research model for the call and runs the query
through the web research service off the event loop, as written.

:class:`DbQueueStore` is the :class:`services.agents.runner.QueueStore`: it
files a start in a transaction of its own, records a queued job as running
and writes waiting reasons, each inside the job's tenant's context. A job
that is no longer queued is an answer, not an error. A queued job whose case
was closed or whose requester left ends as failed when its place comes, and
a job its run left recorded as running ends as failed as well, both with
the same three writes (ADR-0152 §8.3). A stop is these three writes too, by
the person who asks for it (§8.1): the job's row says who and when, and
whether that person may is read in the same transaction and judged by
:func:`services.agents.stop.may_stop`. :func:`db_runner` builds the runner
of the web process over these adapters.

:class:`DbRestartStore` is the :class:`services.agents.restart.RestartStore`
of the start-up walk (ADR-0152 §8.5). It is the one place of the package that
holds the privileged engine, and it asks one thing of it: which tenants there
are. The jobs a restart left behind are read, and ended as interrupted with
the same three writes, inside their tenant's context on the application's
engine.

:func:`read_job_list` is what the Agents Section lists (ADR-0152 §10.1). It
reads inside the caller's session and writes nothing: the jobs in their
three groups, each job once though it may move on between two reads, then one
read each for where their steps stand, for their cases and for their
packages' item counts, and the names of the people in them. What a row
says of all that is :mod:`services.agents.surface`'s to decide.

A log line written here names a job and one of the fixed reasons, never the
ask.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncIterator, Awaitable, Iterable, Sequence
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from typing import Any, Final
from uuid import UUID

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from core.exceptions import (
    AgentJobEnded,
    AgentJobNotFound,
    AgentJobStateInvalid,
    CaseClosedError,
    CaseStateInvalid,
    CaseWorkingFileInvalid,
)
from core.models.case import Case
from core.repositories import (
    AgentJobRepository,
    CaseProposalRepository,
    CaseRepository,
    CaseThreadRepository,
    UserRepository,
    tenant_context,
)
from core.repositories._case_common import _MUTABLE_STATES
from core.repositories.agent_job_repository import (
    ENDED_STATES,
    AgentJobDTO,
    AgentJobStepMark,
)
from core.repositories.case_repository import CaseDTO
from services.agents.admission import WAIT_REASONS, AdmissionLimits, JobRef, WaitReason
from services.agents.job import (
    AgentCore,
    CaseFile,
    JobFacts,
    JobOver,
    JobRun,
    LandingRefused,
    Standing,
    end_reason,
    run_job,
)
from services.agents.press import PRESS_ARTICLES_PER_QUERY, PressFound, PressItem
from services.agents.restart import LeftOnRecord, WaitingJob
from services.agents.runner import Runner
from services.agents.start import FiledJob, StartCounts, StartFiled, StartRefused, start_job
from services.agents.stop import StopOutcome, may_stop
from services.agents.surface import (
    AT_WORK_FILTER,
    ENDED_PAGE,
    ENDED_STATE_FILTERS,
    JobList,
    JobRow,
    job_row,
    settle_groups,
)
from services.agents.switch import agents_enabled_for_tenant
from services.ai_service_core import ResolvedLLM
from services.cases.file_text import file_user_ids, render_case_file_text
from services.cases.system_lines import job_ended, job_landed, job_requested
from services.investments.credential_resolver import CredentialResolver, ProviderCredential
from services.irene.scheduling import advisory_lock_key
from services.llm_defaults import DEFAULT_MODEL
from services.tools._tool_context import ToolExecutionContext
from services.web_research.allowlist import AllowlistConfig, is_allowed, load_allowlist
from services.web_research.llm import resolve_research_llm
from services.web_research.models import WebResearchResult
from services.web_research.service import WebResearchService

logger = logging.getLogger(__name__)

START_LOCK_DOMAIN: Final = "agent_start"
"""The advisory-lock domain of a tenant's starts, apart from every tick's."""

_UNNAMED_SOURCE: Final = "an allowlisted feed"
"""How a press item is cited when no entry of the allowlist claims its address."""

_NO_LONGER_QUEUED: Final = (AgentJobEnded, AgentJobNotFound, AgentJobStateInvalid)
"""What the repository raises for a job the queue holds that cannot start or wait any more."""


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
        """Answer whether the tenant has this case and it is open or waiting.

        The case's row is locked until the transaction ends, so a close
        cannot land between this answer and the start's three writes.
        """
        state = (
            await self._db.execute(select(Case.state).where(Case.id == case_id).with_for_update())
        ).scalar_one_or_none()
        return state is not None and state in _MUTABLE_STATES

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
        rule (ADR-0152 §7.3). After :meth:`case_takes_a_job` in the same
        transaction the case's row is locked, and the case read here is the
        one that was judged.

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


async def _names(db: AsyncSession, ids: Iterable[UUID]) -> dict[UUID, str]:
    """Display names by user id, one batch: the display name, else the email."""
    users = UserRepository(db)
    names: dict[UUID, str] = {}
    for user_id in set(ids):
        user = await users.get_by_id(user_id)
        if user is not None:
            names[user_id] = user.display_name or user.email
    return names


async def _standing(db: AsyncSession, job: AgentJobDTO) -> Standing:
    """Read what a job stands on besides its own record (ADR-0152 §8.3).

    A case that is gone counts as closed, and a requester the tenant does
    not have as one who left.
    """
    case = await CaseRepository(db).get(job.case_id)
    requester = await UserRepository(db).get_by_id(job.requested_by)
    return Standing(
        case_open=case is not None and case.state in _MUTABLE_STATES,
        requester_active=requester is not None and requester.is_active,
    )


async def _end_without_package(
    db: AsyncSession, job: AgentJobDTO, *, reason: str, now: datetime
) -> None:
    """Close the requested package of a job that has just ended, and tell its case.

    The second and third write of a job's end without a package (ADR-0152
    §8.3, §8.4), in the transaction that has just written the job's row:
    the package is closed without items, then the case gets its
    ``job_ended`` line. A case that is closed, or gone, gets neither —
    nothing is written to a closed case, and the close itself has resolved
    the package.

    Args:
        db: The session of the transaction that ended the job.
        job: The job as its end left it.
        reason: Why it ended: ``stopped``, ``failed`` or ``interrupted``.
        now: The moment of the job's end.
    """
    try:
        await CaseProposalRepository(db).close_without_items(job.proposal_id, now=now)
    except (CaseClosedError, CaseStateInvalid):
        return
    cases = CaseRepository(db)
    case = await cases.get(job.case_id)
    if case is not None:
        await job_ended(cases, case=case, proposal_id=job.proposal_id, reason=reason, now=now)


class DbJobStore:
    """What a run reads and writes of one job, each call in its own transaction."""

    def __init__(
        self,
        engine: AsyncEngine,
        job: JobRef,
        *,
        default_base_url: str,
        database_url: str,
    ) -> None:
        """Bind the store to one job.

        Args:
            engine: The application's engine; every call opens the tenant's
                context on it.
            job: The job.
            default_base_url: The endpoint a model call goes to when no
                scope configures one (``settings.openrouter_base_url``).
            database_url: The connection URL a work step's tools build
                their own engine from (``settings.database_url``).
        """
        self._engine = engine
        self._job = job
        self._default_base_url = default_base_url
        self._database_url = database_url

    @asynccontextmanager
    async def _session(self) -> AsyncIterator[AsyncSession]:
        """Open one transaction in the tenant's context, as the requester.

        A write the repository refuses because the job has ended leaves
        the transaction rolled back and raises :class:`JobOver`.
        """
        try:
            async with tenant_context(
                self._engine, self._job.tenant_id, user_id=self._job.requested_by
            ) as db:
                yield db
        except AgentJobEnded as exc:
            raise JobOver from exc

    async def _row(self, db: AsyncSession) -> AgentJobDTO:
        """Return the job's row; a job that is gone or has ended is over."""
        row = await AgentJobRepository(db).get(self._job.job_id)
        if row is None or row.is_ended:
            raise JobOver
        return row

    async def _case(self, db: AsyncSession, case_id: UUID) -> CaseDTO:
        case = await CaseRepository(db).get(case_id)
        if case is None:
            raise CaseStateInvalid("The job's case is not in this tenant.", field="state")
        return case

    async def facts(self) -> JobFacts:
        """Return the job's ask, its case's number and title, its limits and its start.

        Raises:
            AgentJobStateInvalid: If the job is not recorded as running: a
                run is handed a job that has been started.
        """
        async with self._session() as db:
            row = await self._row(db)
            case = await self._case(db, row.case_id)
        if row.started_at is None:
            raise AgentJobStateInvalid("The job is not recorded as running.", field="state")
        return JobFacts(
            ask=row.ask,
            case_number=case.case_number,
            case_title=case.title,
            limits=row.limits,
            started_at=row.started_at,
        )

    async def standing(self) -> Standing:
        """Return whether the job's case still takes writes and its requester is active.

        Raises:
            JobOver: If the job has ended.
        """
        async with self._session() as db:
            return await _standing(db, await self._row(db))

    async def case_file(self, *, now: datetime) -> CaseFile:
        """Return the working file as text, read now, and the live threads."""
        async with self._session() as db:
            row = await self._row(db)
            case = await self._case(db, row.case_id)
            names = await _names(db, await file_user_ids(db, case))
            file_text = await render_case_file_text(db, case, now=now, user_names=names)
            threads = await CaseThreadRepository(db).list_for_case(case.id)
        return CaseFile(
            text=file_text, live_threads={thread.title: thread.id for thread in threads}
        )

    async def resolve_llm(self) -> ResolvedLLM:
        """Resolve the requester's Shirley model for one call (ADR-0152 §5.5).

        The chains of the typed turn, walked for the job's tenant and
        requester. Returned, never stored (ADR-0112 §4b).

        Raises:
            CredentialUnavailableError: If no scope holds a credential.
        """
        user_id = self._job.requested_by
        async with self._session() as db:
            resolver = CredentialResolver(session=db)
            credential = await resolver.resolve(
                "openrouter", tenant_id=self._job.tenant_id, user_id=user_id
            )
            if not isinstance(credential, ProviderCredential):
                raise RuntimeError("No model credential was resolved for the job's requester.")
            model = await resolver.resolve_config("openrouter", "model", user_id=user_id)
            base_url = await resolver.resolve_config("openrouter", "base_url")
        return ResolvedLLM(
            base_url=base_url or self._default_base_url,
            api_key=credential.payload["api_key"],
            model=model or DEFAULT_MODEL,
        )

    def tool_context(self) -> ToolExecutionContext:
        """Return the tool context of a work step: the tenant and the requester."""
        return ToolExecutionContext(
            tenant_id=self._job.tenant_id,
            database_url=self._database_url,
            user_id=self._job.requested_by,
        )

    async def open_step(
        self,
        *,
        kind: str,
        now: datetime,
        title: str | None = None,
        instruction: str | None = None,
    ) -> UUID:
        """Write the row of a step that starts now and return its id."""
        async with self._session() as db:
            step = await AgentJobRepository(db).open_step(
                self._job.job_id, kind=kind, now=now, title=title, instruction=instruction
            )
        return step.id

    async def complete_step(
        self,
        step_id: UUID,
        *,
        outcome: str,
        now: datetime,
        note: str | None = None,
        tool_calls: list[dict[str, Any]] | None = None,
        model: str | None = None,
        usage: dict[str, int] | None = None,
        usage_estimated: bool = False,
    ) -> None:
        """Complete the row of a step that ends now."""
        async with self._session() as db:
            await AgentJobRepository(db).complete_step(
                step_id,
                outcome=outcome,
                now=now,
                note=note,
                tool_calls=tool_calls,
                model=model,
                usage=usage,
                usage_estimated=usage_estimated,
            )

    async def record_step(
        self,
        step_id: UUID,
        *,
        tool_calls: list[dict[str, Any]],
        model: str | None = None,
        usage: dict[str, int] | None = None,
        usage_estimated: bool = False,
        job_usage: dict[str, int] | None = None,
        job_usage_estimated: bool = False,
    ) -> None:
        """Write what the open step has left so far; with ``job_usage``, the job's sum too.

        One transaction: the job's sum first, then the step's row, so the
        two never count different calls.
        """
        async with self._session() as db:
            jobs = AgentJobRepository(db)
            if job_usage is not None:
                await jobs.record_usage(
                    self._job.job_id, usage=job_usage, estimated=job_usage_estimated
                )
            await jobs.record_step(
                step_id,
                tool_calls=tool_calls,
                model=model,
                usage=usage,
                usage_estimated=usage_estimated,
            )

    async def store_plan(self, plan: dict[str, Any]) -> None:
        """Store the job's plan."""
        async with self._session() as db:
            await AgentJobRepository(db).store_plan(self._job.job_id, plan)

    async def record_usage(self, *, usage: dict[str, int], estimated: bool) -> None:
        """Replace the job's usage with the sum so far."""
        async with self._session() as db:
            await AgentJobRepository(db).record_usage(
                self._job.job_id, usage=usage, estimated=estimated
            )

    async def land(
        self, *, items: list[dict[str, Any]], now: datetime, reason: str | None = None
    ) -> None:
        """Land the package, write ``job_landed`` and end the job — one transaction.

        The job's row is written first, as every writer of a job locks it
        first; a stop and a landing therefore run one after the other. If
        the case refuses the package, nothing of the three is written. A
        job that reached a limit lands with the reason it ended early
        (ADR-0152 §5.2).

        Raises:
            JobOver: If the job has ended.
            LandingRefused: If the case was closed, is gone, or the package
                was refused.
        """
        try:
            async with self._session() as db:
                row = await self._row(db)
                case = await self._case(db, row.case_id)
                await AgentJobRepository(db).land(self._job.job_id, now=now, reason=reason)
                await CaseProposalRepository(db).land(row.proposal_id, items=items, now=now)
                await job_landed(
                    CaseRepository(db),
                    case=case,
                    proposal_id=row.proposal_id,
                    item_count=len(items),
                    now=now,
                )
        except (CaseClosedError, CaseStateInvalid, CaseWorkingFileInvalid) as exc:
            raise LandingRefused from exc

    async def fail(self, *, reason: str, now: datetime) -> None:
        """End the job as failed, close its package and tell its case — one transaction.

        The job's row is written first: an open step ends with it, and a
        job that has ended — landed just before, or stopped — refuses the
        write, so nothing of its package is touched. Then the requested
        package is closed without items and the case gets its ``job_ended``
        line (ADR-0152 §8.3, §8.4); on a closed case only the job's row is
        written.

        Raises:
            JobOver: If the job has ended.
        """
        async with self._session() as db:
            job = await AgentJobRepository(db).fail(self._job.job_id, reason=reason, now=now)
            await _end_without_package(db, job, reason="failed", now=now)


def _source_name(url: str, allowlist: AllowlistConfig) -> str:
    """Return the name of the allowlist entry that claims ``url``."""
    for entry in allowlist.entries:
        if is_allowed(url, [entry]):
            return entry.name
    return _UNNAMED_SOURCE


def press_found(results: Sequence[WebResearchResult], allowlist: AllowlistConfig) -> PressFound:
    """Turn validated research results into what a press note is written from.

    An item carries its feed's name and never its address. A result the
    Fetcher flagged as carrying text addressed to an AI is counted and
    left out.
    """
    items: list[PressItem] = []
    left_out = 0
    for result in results:
        if result.injection_detected:
            left_out += 1
            continue
        items.append(
            PressItem(
                title=result.title,
                source=_source_name(result.source_url, allowlist),
                published=result.publication_date,
                facts=tuple(result.key_facts),
            )
        )
    return PressFound(items=tuple(items), left_out=left_out)


def read_press(
    query: str,
    llm: ResolvedLLM,
    *,
    service: WebResearchService,
    allowlist: AllowlistConfig,
) -> PressFound:
    """Run one planned query through the research service, as written.

    Synchronous, as the service is: the caller runs it off the event loop.
    """
    results = service.research(query, max_articles=PRESS_ARTICLES_PER_QUERY, llm=llm)
    return press_found(results, allowlist)


def _read_press_as_shipped(query: str, llm: ResolvedLLM) -> PressFound:
    """Run one query on the allowlist and the prompts the instance ships."""
    allowlist = load_allowlist()
    return read_press(
        query, llm, service=WebResearchService(allowlist=allowlist), allowlist=allowlist
    )


class FeedPress:
    """The press stage's way out for one job: the allowlisted feeds."""

    def __init__(self, engine: AsyncEngine, job: JobRef) -> None:
        """Bind the press to one job.

        Args:
            engine: The application's engine.
            job: The job; its tenant and requester decide the research model.
        """
        self._engine = engine
        self._job = job

    async def __call__(self, query: str) -> PressFound:
        """Run one planned query and return what it brought back.

        The research model is resolved for this call (ADR-0132) inside the
        tenant's context; the feeds are read in a worker thread, so a live
        turn never waits for them.

        Raises:
            ResearchLLMUnavailableError: If no scope holds a credential.
        """
        async with tenant_context(
            self._engine, self._job.tenant_id, user_id=self._job.requested_by
        ) as db:
            llm = await resolve_research_llm(
                CredentialResolver(session=db),
                tenant_id=self._job.tenant_id,
                user_id=self._job.requested_by,
            )
        return await asyncio.to_thread(_read_press_as_shipped, query, llm)


class DbQueueStore:
    """What the queue reads and writes, each call inside the job's tenant's context."""

    def __init__(self, engine: AsyncEngine) -> None:
        """Bind the store to the application's engine.

        Args:
            engine: The application's engine; every call opens a tenant's
                context on it and has ended its transaction when it returns.
        """
        self._engine = engine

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
        """Judge one start and file it — the one transaction of ADR-0152 §7.3.

        The job row, the requested package and the ``job_requested`` line
        are committed when this returns, so the queue can record the job as
        running at once. A refusal has written nothing.
        """
        async with tenant_context(self._engine, tenant_id, user_id=requested_by) as db:
            return await start_job(
                DbStartStore(db),
                case_id=case_id,
                requested_by=requested_by,
                ask=ask,
                now=now,
                limits=limits,
                machine_running=machine_running,
            )

    async def begin(self, job: JobRef, *, now: datetime) -> bool:
        """Record a queued job as running; ``False`` if it is no longer queued.

        A queued job whose case was closed or whose requester left does not
        start: it ends as failed with that reason, its package and its case
        as after any failure (ADR-0152 §8.3, §8.4), and is no longer queued.
        """
        try:
            async with tenant_context(self._engine, job.tenant_id, user_id=job.requested_by) as db:
                jobs = AgentJobRepository(db)
                row = await jobs.get(job.job_id)
                reason = None
                if row is not None and row.state == "queued":
                    reason = end_reason(await _standing(db, row))
                if reason is None:
                    await jobs.start(job.job_id, now=now)
                else:
                    ended = await jobs.fail(job.job_id, reason=reason, now=now)
                    await _end_without_package(db, ended, reason="failed", now=now)
        except _NO_LONGER_QUEUED:
            return False
        if reason is not None:
            logger.info("agent job %s: it failed before it started (%s).", job.job_id, reason)
            return False
        return True

    async def fail(self, job: JobRef, *, reason: str, now: datetime) -> None:
        """End a job as failed that its run left recorded as running.

        The same three writes in the same order as
        :meth:`DbJobStore.fail`. A job that has ended meanwhile — its run
        raised after its last write — or that the tenant does not have is
        left as it is.
        """
        try:
            async with tenant_context(self._engine, job.tenant_id, user_id=job.requested_by) as db:
                ended = await AgentJobRepository(db).fail(job.job_id, reason=reason, now=now)
                await _end_without_package(db, ended, reason="failed", now=now)
        except (AgentJobEnded, AgentJobNotFound):
            logger.info("agent job %s: it had ended; its record is left as it is.", job.job_id)

    async def stop(
        self, *, tenant_id: UUID, job_id: UUID, stopped_by: UUID, now: datetime
    ) -> StopOutcome:
        """End a queued or running job as stopped — one transaction (ADR-0152 §8.1, §8.3).

        The job's row is written first, as by every writer that ends a job:
        an open step ends with it, and a job that ended before — landed a
        moment ago — refuses the write, so nothing of its package is
        touched. Then the requested package is closed without items and the
        case gets its ``job_ended`` line; on a closed case only the job's
        row is written. A person the tenant does not have as an active
        member may stop nothing.
        """
        try:
            async with tenant_context(self._engine, tenant_id, user_id=stopped_by) as db:
                jobs = AgentJobRepository(db)
                row = await jobs.get(job_id)
                if row is None:
                    return "unknown"
                person = await UserRepository(db).get_by_id(stopped_by)
                if (
                    person is None
                    or not person.is_active
                    or not may_stop(
                        requested_by=row.requested_by,
                        person_id=person.id,
                        is_owner=person.has_role("owner"),
                    )
                ):
                    return "not_allowed"
                ended = await jobs.stop(job_id, stopped_by=stopped_by, now=now)
                await _end_without_package(db, ended, reason="stopped", now=now)
        except AgentJobEnded:
            return "ended"
        return "stopped"

    async def set_reasons(
        self, tenant_id: UUID, reasons: Sequence[tuple[UUID, WaitReason]]
    ) -> frozenset[UUID]:
        """Write why jobs of one tenant wait, in one transaction.

        Returns:
            The jobs that are no longer queued; nothing was written for them.
        """
        gone: set[UUID] = set()
        async with tenant_context(self._engine, tenant_id) as db:
            jobs = AgentJobRepository(db)
            for job_id, reason in reasons:
                try:
                    await jobs.set_wait_reason(job_id, reason)
                except _NO_LONGER_QUEUED:
                    gone.add(job_id)
        return frozenset(gone)


def _ref(row: AgentJobDTO) -> JobRef:
    """Return a job's row as the queue sees it."""
    return JobRef(job_id=row.id, tenant_id=row.tenant_id, requested_by=row.requested_by)


def _stored_wait_reason(row: AgentJobDTO) -> WaitReason | None:
    """Return the waiting reason a queued job's row holds.

    Anything else it might hold reads as no reason; the queue then writes
    the one that is true.
    """
    return next((reason for reason in WAIT_REASONS if reason == row.reason), None)


class DbRestartStore:
    """What the start-up walk reads and writes (ADR-0152 §8.5)."""

    def __init__(self, engine: AsyncEngine, *, privileged_engine: AsyncEngine) -> None:
        """Bind the store to the two engines.

        Args:
            engine: The application's engine; the jobs are read and written
                on it, inside a tenant's context.
            privileged_engine: The engine that bypasses row-level security
                (ADR-0143). Only the tenants are read on it.
        """
        self._engine = engine
        self._privileged_engine = privileged_engine

    async def tenants(self) -> list[UUID]:
        """Return every tenant, one that was deactivated included, id ascending.

        The application's role sees a tenant only from inside its context,
        so this one read runs on the privileged engine.
        """
        async with self._privileged_engine.connect() as conn:
            result = await conn.execute(text("SELECT id FROM tenants ORDER BY id"))
            return [UUID(str(row.id)) for row in result]

    async def left_on_record(self, tenant_id: UUID) -> LeftOnRecord:
        """Return one tenant's running and queued jobs, each in arrival order."""
        async with tenant_context(self._engine, tenant_id) as db:
            jobs = AgentJobRepository(db)
            running = await jobs.list_running()
            queued = await jobs.list_queued()
        return LeftOnRecord(
            running=tuple(_ref(row) for row in running),
            queued=tuple(
                WaitingJob(
                    job=_ref(row),
                    reason=_stored_wait_reason(row),
                    requested_at=row.requested_at,
                )
                for row in queued
            ),
        )

    async def interrupt(self, job: JobRef, *, reason: str, now: datetime) -> bool:
        """End a running job as interrupted — one transaction (ADR-0152 §8.3, §8.5).

        The three writes of every end without a package, in their order: the
        job's row, with it the step that was open; the requested package,
        closed without items; the case's ``job_ended`` line. On a closed case
        only the job's row is written.

        Returns:
            ``False`` if the job is no longer running; nothing was written.
        """
        try:
            async with tenant_context(self._engine, job.tenant_id, user_id=job.requested_by) as db:
                ended = await AgentJobRepository(db).interrupt(job.job_id, reason=reason, now=now)
                await _end_without_package(db, ended, reason="interrupted", now=now)
        except (AgentJobEnded, AgentJobNotFound, AgentJobStateInvalid):
            return False
        logger.info("agent job %s: it was interrupted by a restart.", job.job_id)
        return True


async def read_job_list(
    db: AsyncSession,
    *,
    reader_id: UUID,
    reader_is_owner: bool,
    limits: AdmissionLimits,
    now: datetime,
    state: str | None = None,
    case_id: UUID | None = None,
    mine: bool = False,
    ended_shown: int = ENDED_PAGE,
) -> JobList:
    """Read what the Agents Section lists (ADR-0152 §10.1, §10.5).

    Every job of the tenant is listed for every reader: a filter narrows the
    list and is never a boundary. A queued job's place is counted among all
    of the tenant's queued jobs, whatever the filters keep.

    Args:
        db: A session inside the tenant's context. Nothing is written.
        reader_id: The person who reads the list.
        reader_is_owner: Whether that person is an owner of the tenant.
        limits: The limits a queued job's reason is written with.
        now: The moment of the read.
        state: ``None`` for every state, ``"at-work"`` for the queued and
            the running jobs, or one of the four final states. Any other
            value is read as ``None``.
        case_id: Keep only the jobs of this case. A case no job is on is
            read as ``None``: the Case control does not offer it.
        mine: Keep only the jobs the reader asked for.
        ended_shown: How many ended jobs to return at most.

    Returns:
        The list. Without any job in the tenant it is empty and says so.
    """
    jobs = AgentJobRepository(db)
    case_marks = await jobs.list_job_cases()
    if not case_marks:
        return JobList(any_job=False)
    if state != AT_WORK_FILTER and state not in ENDED_STATE_FILTERS:
        state = None
    if case_id is not None and all(mark.case_id != case_id for mark in case_marks):
        case_id = None
    asked_by = reader_id if mine else None

    def kept(job: AgentJobDTO) -> bool:
        return (case_id is None or job.case_id == case_id) and (
            asked_by is None or job.requested_by == asked_by
        )

    running: list[AgentJobDTO] = []
    queued: list[AgentJobDTO] = []
    places: dict[UUID, int] = {}
    if state in (None, AT_WORK_FILTER):
        waiting = await jobs.list_queued()
        places = {job.id: place for place, job in enumerate(waiting, start=1)}
        queued = [job for job in waiting if kept(job)]
        running = [job for job in await jobs.list_running() if kept(job)]
    ended: list[AgentJobDTO] = []
    if state != AT_WORK_FILTER:
        ended = await jobs.list_jobs(
            states=ENDED_STATES if state is None else frozenset({state}),
            case_id=case_id,
            requested_by=asked_by,
            limit=max(ended_shown, 0) + 1,
        )
    # A job that moved on between two of the three reads is listed once.
    queued, running = settle_groups(queued, running, ended)
    has_older = len(ended) > max(ended_shown, 0)
    ended = ended[: max(ended_shown, 0)]

    listed = [*running, *queued, *ended]
    steps: dict[UUID, list[AgentJobStepMark]] = {job.id: [] for job in listed}
    for mark in await jobs.list_step_marks(steps):
        steps[mark.job_id].append(mark)
    held = await jobs.package_item_counts(job.id for job in ended if job.state == "landed")
    people = {job.requested_by for job in listed}
    people.update(job.stopped_by for job in listed if job.stopped_by is not None)
    names = await _names(db, people)
    cases = {mark.case_id: mark for mark in case_marks}

    def row(job: AgentJobDTO) -> JobRow:
        return job_row(
            job,
            steps[job.id],
            now=now,
            reader_id=reader_id,
            reader_is_owner=reader_is_owner,
            limits=limits,
            names=names,
            cases=cases,
            place=places.get(job.id),
            items=held.get(job.id, 0),
        )

    return JobList(
        any_job=True,
        running=tuple(row(job) for job in running),
        queued=tuple(row(job) for job in queued),
        ended=tuple(row(job) for job in ended),
        has_older=has_older,
        cases=tuple(case_marks),
    )


def _now() -> datetime:
    """Return the moment of a write."""
    return datetime.now(UTC)


def db_runner(
    engine: AsyncEngine,
    *,
    core: AgentCore,
    tools: frozenset[str],
    limits: AdmissionLimits,
    default_base_url: str,
    database_url: str,
) -> Runner:
    """Build the runner of the web process over the database, the feeds and the core.

    Args:
        engine: The application's engine.
        core: The AI core every run calls.
        tools: The names a work step is offered
            (:func:`services.agents.allowlist.work_step_tools`).
        limits: The limits admission judges by
            (:meth:`services.agents.admission.AdmissionLimits.for_machine`
            of the two settings).
        default_base_url: The endpoint a model call goes to when no scope
            configures one (``settings.openrouter_base_url``).
        database_url: The connection URL a work step's tools build their
            own engine from (``settings.database_url``).

    Returns:
        A runner with an empty queue. Whoever builds it holds it and closes
        it: the web process, in ``web/agent_runner.py``.
    """

    def run(job: JobRef) -> Awaitable[JobRun]:
        return run_job(
            job,
            store=DbJobStore(
                engine, job, default_base_url=default_base_url, database_url=database_url
            ),
            core=core,
            press=FeedPress(engine, job),
            tools=tools,
            clock=_now,
        )

    return Runner(store=DbQueueStore(engine), run=run, limits=limits, clock=_now)


__all__ = [
    "START_LOCK_DOMAIN",
    "DbJobStore",
    "DbQueueStore",
    "DbRestartStore",
    "DbStartStore",
    "FeedPress",
    "db_runner",
    "press_found",
    "read_job_list",
    "read_press",
]
