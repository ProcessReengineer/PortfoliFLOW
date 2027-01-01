# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (c) 2025-2026 Sönke Pinkernelle

"""AgentJobRepository — the record of agents (ADR-0152 §11).

Backs the ``agent_jobs`` and ``agent_job_steps`` tables of migration b040.
Shape mirrors the other tenant-scoped repositories: a tenant-scoped
:class:`AsyncSession` is passed in, methods return frozen DTOs, and
``tenant_id`` is implicit in the session context (RLS derives it from
``app.tenant_id``). No method reads a clock: every moment is the caller's
``now``.

* **The state machine.** A job is created ``queued``. ``queued`` moves to
  ``running``, to ``stopped`` or to ``failed``; ``running`` moves to
  ``landed``, ``stopped``, ``failed`` or ``interrupted``. A job that failed
  while it was queued has no start. Every other move raises
  :class:`~core.exceptions.AgentJobStateInvalid`. Each write locks the job
  row first, so two writers of one job run one after the other.
* **An ended job refuses every write.** ``landed``, ``stopped``, ``failed``
  and ``interrupted`` are final: a write to such a job, or to one of its
  steps, raises :class:`~core.exceptions.AgentJobEnded` and changes nothing
  ("an ended job's rows are not changed", ADR-0152 §11).
* **Steps.** A step row is written when the step starts
  (:meth:`AgentJobRepository.open_step`) and completed when it ends
  (:meth:`AgentJobRepository.complete_step`). While it is open, its tools,
  its usage and its model are written as they come
  (:meth:`AgentJobRepository.record_step`), so a step that is closed from
  outside keeps what its calls had left. A job has at most one open
  step. A job that is stopped, fails or is interrupted closes its open step
  in the same write, with the job's end as the step's outcome; a job cannot
  land while a step is open.
* **No raw tool result.** A step's ``tool_calls`` is a list of
  ``{"name": ..., "arguments": {...}}`` and nothing else; an entry with any
  other key is refused.
* **The counts.** :meth:`AgentJobRepository.counts` returns, for one person
  and for the tenant, the jobs that run and the unfinished ones (queued or
  running) — what admission needs of the database (ADR-0152 §3.3, §4.3,
  §4.4). The machine's count is not here: it crosses tenants and lives in
  the runner's memory.
* **What a list of jobs reads.** A row of such a list needs more than its
  job: where the job's steps stand, its case's number and title, and how
  many items its package holds. Three reads answer that for all rows at
  once (:meth:`AgentJobRepository.list_step_marks`,
  :meth:`AgentJobRepository.list_job_cases`,
  :meth:`AgentJobRepository.package_item_counts`), each with one statement
  and none of them with a note, a tool call or an item's content.

A job's ask, plan and notes name holdings, so no error message raised here
repeats a value it was given: the message names the field and the rule.

This module is FastAPI-free and knows nothing of ``services/agents/``:
``core/`` imports nothing from the project.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import func, insert, select, text, update

from core.exceptions import (
    AgentJobEnded,
    AgentJobInvalid,
    AgentJobNotFound,
    AgentJobStateInvalid,
)
from core.models.agent_job import AgentJob, AgentJobStep
from core.models.case import Case, CaseProposal
from core.repositories.base import BaseRepository

#: The states of a job (ADR-0152 §11), in the order a job can pass them.
JOB_STATES: tuple[str, ...] = (
    "queued",
    "running",
    "landed",
    "stopped",
    "failed",
    "interrupted",
)

#: A job that is not over yet: it waits or it works.
UNFINISHED_STATES: frozenset[str] = frozenset({"queued", "running"})

#: The final states. A job in one of them refuses every write.
ENDED_STATES: frozenset[str] = frozenset({"landed", "stopped", "failed", "interrupted"})

#: Why a queued job waits (ADR-0152 §4.4), in the order the reasons are
#: reported when several apply: the person's limit, the tenant's, the machine's.
WAIT_REASONS: tuple[str, ...] = ("person", "tenant", "machine")

#: The kinds of a step row (ADR-0152 §11): the four stages of §2.
STEP_KINDS: tuple[str, ...] = ("plan", "press", "work", "compose")

#: How a step can end. ``ended`` is the plain case; ``round_limit`` is a work
#: step that reached the tool rounds of a turn and ended with what it had.
STEP_OUTCOMES: frozenset[str] = frozenset(
    {"ended", "round_limit", "failed", "stopped", "interrupted"}
)

#: The outcomes :meth:`AgentJobRepository.complete_step` accepts. ``stopped``
#: and ``interrupted`` are written by the job's own end, never by a caller.
COMPLETION_OUTCOMES: frozenset[str] = frozenset({"ended", "round_limit", "failed"})

_TOOL_CALL_KEYS: frozenset[str] = frozenset({"name", "arguments"})

_JOB_COLUMNS = tuple(AgentJob.__table__.columns)
_STEP_COLUMNS = tuple(AgentJobStep.__table__.columns)

#: What a list of jobs reads of a step: where it stands, never what it holds.
_STEP_MARK_COLUMNS = (
    AgentJobStep.job_id,
    AgentJobStep.position,
    AgentJobStep.kind,
    AgentJobStep.title,
    AgentJobStep.outcome,
    AgentJobStep.ended_at,
)

#: Arrival order (ADR-0152 §4.4): the moment of asking, then the row's own.
_ARRIVAL = (AgentJob.requested_at.asc(), AgentJob.created_at.asc(), AgentJob.id.asc())
_NEWEST_FIRST = (AgentJob.requested_at.desc(), AgentJob.created_at.desc(), AgentJob.id.desc())


@dataclass(frozen=True)
class AgentJobDTO:
    """Plain data-only view of an ``agent_jobs`` row."""

    id: UUID
    tenant_id: UUID
    case_id: UUID
    proposal_id: UUID
    requested_by: UUID
    ask: str
    state: str
    reason: str | None
    plan: dict | None
    limits: dict
    usage: dict
    usage_estimated: bool
    requested_at: datetime
    started_at: datetime | None
    ended_at: datetime | None
    stopped_by: UUID | None
    stopped_at: datetime | None
    created_at: datetime

    @property
    def is_ended(self) -> bool:
        """Whether the job is in a final state."""
        return self.state in ENDED_STATES


@dataclass(frozen=True)
class AgentJobStepDTO:
    """Plain data-only view of an ``agent_job_steps`` row."""

    id: UUID
    tenant_id: UUID
    job_id: UUID
    position: int
    kind: str
    title: str | None
    instruction: str | None
    tool_calls: list
    note: str | None
    model: str | None
    usage: dict
    usage_estimated: bool
    started_at: datetime
    ended_at: datetime | None
    outcome: str | None
    created_at: datetime

    @property
    def is_open(self) -> bool:
        """Whether the step has started and not ended."""
        return self.ended_at is None


@dataclass(frozen=True)
class AgentJobStepMark:
    """Where one step of a job stands — what a list of jobs reads of it.

    The slim view of an ``agent_job_steps`` row: no instruction, no tool
    call, no note and no usage.
    """

    job_id: UUID
    position: int
    kind: str
    title: str | None
    outcome: str | None
    ended_at: datetime | None

    @property
    def is_open(self) -> bool:
        """Whether the step has started and not ended."""
        return self.ended_at is None


@dataclass(frozen=True)
class AgentJobCaseMark:
    """A case that has a job: its id, its number and its title."""

    case_id: UUID
    case_number: int
    title: str


@dataclass(frozen=True)
class AgentJobCounts:
    """What admission needs to know of the database (ADR-0152 §3.3, §4.3, §4.4).

    Attributes:
        person_running: The person's jobs in state ``running``.
        person_unfinished: The person's jobs that are ``queued`` or ``running``.
        tenant_running: The tenant's jobs in state ``running``.
        tenant_unfinished: The tenant's jobs that are ``queued`` or ``running``.
    """

    person_running: int
    person_unfinished: int
    tenant_running: int
    tenant_unfinished: int


def _invalid(message: str, field: str) -> AgentJobInvalid:
    return AgentJobInvalid(message, field=field)


def _require_object(value: object, field: str) -> None:
    if not isinstance(value, dict):
        raise _invalid(f"A job's {field} must be an object.", field)


def _require_text(value: object, field: str) -> None:
    if not isinstance(value, str) or not value.strip():
        raise _invalid(f"A job's {field} must be a non-empty text.", field)


def _validate_tool_calls(tool_calls: object) -> None:
    """Refuse anything but ``[{"name": str, "arguments": dict}, ...]``."""
    if not isinstance(tool_calls, list):
        raise _invalid("A step's tool calls must be a list.", "tool_calls")
    for call in tool_calls:
        if (
            not isinstance(call, dict)
            or set(call) != _TOOL_CALL_KEYS
            or not isinstance(call["name"], str)
            or not call["name"].strip()
            or not isinstance(call["arguments"], dict)
        ):
            raise _invalid(
                'Each tool call must be an object with exactly a "name" and its '
                '"arguments"; a tool result is never recorded.',
                "tool_calls",
            )


class AgentJobRepository(BaseRepository):
    """Write and read jobs and their steps in the active tenant context."""

    # ------------------------------------------------------------------
    # Internals
    # ------------------------------------------------------------------

    async def _active_tenant(self) -> UUID:
        """Return the tenant bound to the active session (``app.tenant_id``)."""
        row = await self._session.execute(
            text("SELECT current_setting('app.tenant_id')::uuid AS tid")
        )
        return row.scalar_one()

    async def _lock_state(self, job_id: UUID, *, action: str) -> str:
        """Lock a job for a write and return its state.

        Raises:
            AgentJobNotFound: If the active tenant has no job by this id.
            AgentJobEnded: If the job is in a final state.
        """
        row = (
            await self._session.execute(
                select(AgentJob.state).where(AgentJob.id == job_id).with_for_update()
            )
        ).one_or_none()
        if row is None:
            raise AgentJobNotFound(f"Cannot {action}: no job {job_id} in this tenant.")
        if row.state in ENDED_STATES:
            raise AgentJobEnded(
                f"Cannot {action}: job {job_id} has ended ({row.state}).", field="state"
            )
        return row.state

    async def _lock_in(self, job_id: UUID, allowed: frozenset[str], *, action: str) -> str:
        """Lock a job and require one of ``allowed`` states.

        Raises:
            AgentJobNotFound: If the active tenant has no job by this id.
            AgentJobEnded: If the job is in a final state.
            AgentJobStateInvalid: If the job is in a state outside ``allowed``.
        """
        state = await self._lock_state(job_id, action=action)
        if state not in allowed:
            raise AgentJobStateInvalid(f"Cannot {action}: job {job_id} is {state}.", field="state")
        return state

    async def _update_job(self, job_id: UUID, values: dict[str, Any]) -> AgentJobDTO:
        row = (
            await self._session.execute(
                update(AgentJob)
                .where(AgentJob.id == job_id)
                .values(**values)
                .returning(*_JOB_COLUMNS)
            )
        ).one()
        return AgentJobDTO(**row._mapping)

    async def _open_step_ids(self, job_id: UUID) -> list[UUID]:
        result = await self._session.execute(
            select(AgentJobStep.id).where(
                AgentJobStep.job_id == job_id, AgentJobStep.ended_at.is_(None)
            )
        )
        return list(result.scalars().all())

    async def _end(
        self,
        job_id: UUID,
        *,
        state: str,
        allowed: frozenset[str],
        action: str,
        now: datetime,
        values: dict[str, Any],
    ) -> AgentJobDTO:
        """Move a job into a final state, closing its open step with it."""
        await self._lock_in(job_id, allowed, action=action)
        open_steps = await self._open_step_ids(job_id)
        if open_steps and state == "landed":
            raise AgentJobStateInvalid(
                f"Cannot {action}: job {job_id} has a step that has not ended.", field="steps"
            )
        if open_steps:
            await self._session.execute(
                update(AgentJobStep)
                .where(AgentJobStep.id.in_(open_steps))
                .values(ended_at=now, outcome=state)
            )
        return await self._update_job(job_id, {"state": state, "ended_at": now, **values})

    # ------------------------------------------------------------------
    # Jobs: create and read
    # ------------------------------------------------------------------

    async def create(
        self,
        *,
        case_id: UUID,
        proposal_id: UUID,
        requested_by: UUID,
        ask: str,
        limits: dict,
        now: datetime,
        reason: str | None = None,
    ) -> AgentJobDTO:
        """Record a new job, ``queued``.

        The package is the one the start transaction requested on
        ``case_proposals`` (ADR-0152 §7.3); a package has at most one job.

        Args:
            case_id: The job's case.
            proposal_id: The requested package on that case.
            requested_by: The person who starts the job.
            ask: The ask in the person's words. It is never edited.
            limits: The limits the job starts with (ADR-0152 §5.1), stored
                as given.
            now: The moment of asking.
            reason: Why the job waits, one of :data:`WAIT_REASONS`, or
                ``None`` for a job that may run at once.

        Returns:
            The new job.

        Raises:
            AgentJobInvalid: On an empty ask, limits that are not an object,
                an unknown reason, a package that is unknown in this tenant
                or belongs to another case, or a package that has a job.
        """
        _require_text(ask, "ask")
        _require_object(limits, "limits")
        if reason is not None and reason not in WAIT_REASONS:
            raise _invalid("A job's waiting reason is not one of the known reasons.", "reason")
        proposal = (
            await self._session.execute(
                select(CaseProposal.case_id).where(CaseProposal.id == proposal_id)
            )
        ).one_or_none()
        if proposal is None or proposal.case_id != case_id:
            raise _invalid("The package is not a package of this case.", "proposal_id")
        if await self.get_by_proposal(proposal_id) is not None:
            raise _invalid("The package already has a job.", "proposal_id")
        row = (
            await self._session.execute(
                insert(AgentJob)
                .values(
                    tenant_id=await self._active_tenant(),
                    case_id=case_id,
                    proposal_id=proposal_id,
                    requested_by=requested_by,
                    ask=ask,
                    state="queued",
                    reason=reason,
                    limits=limits,
                    usage={},
                    usage_estimated=False,
                    requested_at=now,
                    created_at=now,
                )
                .returning(*_JOB_COLUMNS)
            )
        ).one()
        return AgentJobDTO(**row._mapping)

    async def get(self, job_id: UUID) -> AgentJobDTO | None:
        """Return one job by id, or ``None`` if the active tenant has none by this id."""
        row = (
            await self._session.execute(select(*_JOB_COLUMNS).where(AgentJob.id == job_id))
        ).one_or_none()
        return AgentJobDTO(**row._mapping) if row is not None else None

    async def get_by_proposal(self, proposal_id: UUID) -> AgentJobDTO | None:
        """Return the job that owns a package, or ``None`` (ADR-0152 §9)."""
        row = (
            await self._session.execute(
                select(*_JOB_COLUMNS).where(AgentJob.proposal_id == proposal_id)
            )
        ).one_or_none()
        return AgentJobDTO(**row._mapping) if row is not None else None

    async def list_jobs(
        self,
        *,
        states: frozenset[str] | None = None,
        case_id: UUID | None = None,
        requested_by: UUID | None = None,
        limit: int | None = None,
        offset: int = 0,
    ) -> list[AgentJobDTO]:
        """Return the tenant's jobs, newest ask first.

        Args:
            states: Keep only jobs in one of these states.
            case_id: Keep only the jobs of this case.
            requested_by: Keep only the jobs this person asked for.
            limit: Return at most this many.
            offset: Skip this many from the top.

        Raises:
            AgentJobInvalid: On a state outside :data:`JOB_STATES`.
        """
        stmt = select(*_JOB_COLUMNS)
        if states is not None:
            if not states <= frozenset(JOB_STATES):
                raise _invalid("A state filter names an unknown state.", "states")
            stmt = stmt.where(AgentJob.state.in_(sorted(states)))
        if case_id is not None:
            stmt = stmt.where(AgentJob.case_id == case_id)
        if requested_by is not None:
            stmt = stmt.where(AgentJob.requested_by == requested_by)
        stmt = stmt.order_by(*_NEWEST_FIRST).offset(offset)
        if limit is not None:
            stmt = stmt.limit(limit)
        result = await self._session.execute(stmt)
        return [AgentJobDTO(**row._mapping) for row in result.all()]

    async def list_queued(self) -> list[AgentJobDTO]:
        """Return the tenant's queued jobs in arrival order (ADR-0152 §4.4)."""
        result = await self._session.execute(
            select(*_JOB_COLUMNS).where(AgentJob.state == "queued").order_by(*_ARRIVAL)
        )
        return [AgentJobDTO(**row._mapping) for row in result.all()]

    async def list_running(self) -> list[AgentJobDTO]:
        """Return the tenant's running jobs, oldest ask first (the start-up walk, §8.5)."""
        result = await self._session.execute(
            select(*_JOB_COLUMNS).where(AgentJob.state == "running").order_by(*_ARRIVAL)
        )
        return [AgentJobDTO(**row._mapping) for row in result.all()]

    async def counts(self, requested_by: UUID) -> AgentJobCounts:
        """Count the running and the unfinished jobs, for one person and for the tenant."""
        result = await self._session.execute(
            select(AgentJob.requested_by, AgentJob.state, func.count().label("jobs"))
            .where(AgentJob.state.in_(sorted(UNFINISHED_STATES)))
            .group_by(AgentJob.requested_by, AgentJob.state)
        )
        person_running = person_unfinished = tenant_running = tenant_unfinished = 0
        for row in result.all():
            tenant_unfinished += row.jobs
            if row.state == "running":
                tenant_running += row.jobs
            if row.requested_by == requested_by:
                person_unfinished += row.jobs
                if row.state == "running":
                    person_running += row.jobs
        return AgentJobCounts(
            person_running=person_running,
            person_unfinished=person_unfinished,
            tenant_running=tenant_running,
            tenant_unfinished=tenant_unfinished,
        )

    # ------------------------------------------------------------------
    # What a list of jobs reads beside the jobs
    # ------------------------------------------------------------------

    async def list_step_marks(self, job_ids: Iterable[UUID]) -> list[AgentJobStepMark]:
        """Return the steps of several jobs as marks, job by job and in order.

        One statement for all of them, served by the unique index on
        ``(job_id, position)``. A mark says where a step stands — its kind,
        its title and how it ended; it holds no note and no tool call, so a
        list reads no more of a step than it shows.

        Args:
            job_ids: The jobs. A job of another tenant, or none by that id,
                has no marks.

        Returns:
            The marks, a job's together and by position; empty without jobs.
        """
        wanted = list(dict.fromkeys(job_ids))
        if not wanted:
            return []
        result = await self._session.execute(
            select(*_STEP_MARK_COLUMNS)
            .where(AgentJobStep.job_id.in_(wanted))
            .order_by(AgentJobStep.job_id.asc(), AgentJobStep.position.asc())
        )
        return [AgentJobStepMark(**row._mapping) for row in result.all()]

    async def list_job_cases(self) -> list[AgentJobCaseMark]:
        """Return the cases the tenant's jobs belong to, the highest number first.

        One statement. It is what a list of jobs names its cases by and what
        its case filter offers: a case without a job is not in it.
        """
        result = await self._session.execute(
            select(Case.id.label("case_id"), Case.case_number, Case.title)
            .where(Case.id.in_(select(AgentJob.case_id)))
            .order_by(Case.case_number.desc())
        )
        return [AgentJobCaseMark(**row._mapping) for row in result.all()]

    async def package_item_counts(self, job_ids: Iterable[UUID]) -> dict[UUID, int]:
        """Return how many items the package of each job holds, by job id.

        One statement; the items themselves are not read. An item stays in
        its package when it is accepted or discarded, so the count of a
        landed package is the count it landed with. A package that has not
        landed, or was closed without items, holds none.

        Args:
            job_ids: The jobs. A job of another tenant, or none by that id,
                is not in the answer.
        """
        wanted = list(dict.fromkeys(job_ids))
        if not wanted:
            return {}
        result = await self._session.execute(
            select(AgentJob.id, func.jsonb_array_length(CaseProposal.items).label("held"))
            .join(CaseProposal, CaseProposal.id == AgentJob.proposal_id)
            .where(AgentJob.id.in_(wanted))
        )
        return {row.id: row.held for row in result.all()}

    # ------------------------------------------------------------------
    # Jobs: the state machine
    # ------------------------------------------------------------------

    async def set_wait_reason(self, job_id: UUID, reason: str | None) -> AgentJobDTO:
        """Say why a queued job waits, or clear the reason.

        Raises:
            AgentJobInvalid: On a reason outside :data:`WAIT_REASONS`.
            AgentJobNotFound: If the active tenant has no job by this id.
            AgentJobEnded: If the job has ended.
            AgentJobStateInvalid: If the job is not queued.
        """
        if reason is not None and reason not in WAIT_REASONS:
            raise _invalid("A job's waiting reason is not one of the known reasons.", "reason")
        await self._lock_in(job_id, frozenset({"queued"}), action="set the waiting reason")
        return await self._update_job(job_id, {"reason": reason})

    async def start(self, job_id: UUID, *, now: datetime) -> AgentJobDTO:
        """Move a queued job to ``running`` and clear its waiting reason.

        Raises:
            AgentJobNotFound: If the active tenant has no job by this id.
            AgentJobEnded: If the job has ended.
            AgentJobStateInvalid: If the job is not queued.
        """
        await self._lock_in(job_id, frozenset({"queued"}), action="start")
        return await self._update_job(
            job_id, {"state": "running", "reason": None, "started_at": now}
        )

    async def store_plan(self, job_id: UUID, plan: dict) -> AgentJobDTO:
        """Store a running job's plan, as given (ADR-0152 §2.1).

        Raises:
            AgentJobInvalid: If the plan is not an object.
            AgentJobNotFound: If the active tenant has no job by this id.
            AgentJobEnded: If the job has ended.
            AgentJobStateInvalid: If the job is not running.
        """
        _require_object(plan, "plan")
        await self._lock_in(job_id, frozenset({"running"}), action="store the plan")
        return await self._update_job(job_id, {"plan": plan})

    async def record_usage(self, job_id: UUID, *, usage: dict, estimated: bool) -> AgentJobDTO:
        """Replace a running job's usage with the caller's sum (ADR-0152 §5.3).

        Args:
            job_id: The job.
            usage: What the job has consumed so far, stored as given.
            estimated: Whether any part of it is an estimate.

        Raises:
            AgentJobInvalid: If the usage is not an object.
            AgentJobNotFound: If the active tenant has no job by this id.
            AgentJobEnded: If the job has ended.
            AgentJobStateInvalid: If the job is not running.
        """
        _require_object(usage, "usage")
        await self._lock_in(job_id, frozenset({"running"}), action="record usage")
        return await self._update_job(job_id, {"usage": usage, "usage_estimated": bool(estimated)})

    async def land(self, job_id: UUID, *, now: datetime, reason: str | None = None) -> AgentJobDTO:
        """End a running job as ``landed``: its package is on the case.

        Args:
            job_id: The job.
            now: The moment it ended.
            reason: Why it ended early, for a job that reached a limit and
                handed in what it had (ADR-0152 §5.2); ``None`` otherwise.

        Raises:
            AgentJobInvalid: On a reason that is an empty text.
            AgentJobNotFound: If the active tenant has no job by this id.
            AgentJobEnded: If the job has ended.
            AgentJobStateInvalid: If the job is not running, or has a step
                that has not ended.
        """
        if reason is not None:
            _require_text(reason, "reason")
        return await self._end(
            job_id,
            state="landed",
            allowed=frozenset({"running"}),
            action="land",
            now=now,
            values={"reason": reason},
        )

    async def stop(self, job_id: UUID, *, stopped_by: UUID, now: datetime) -> AgentJobDTO:
        """End a queued or running job as ``stopped`` (ADR-0152 §8.1).

        A step that has not ended is closed with the outcome ``stopped``.

        Raises:
            AgentJobNotFound: If the active tenant has no job by this id.
            AgentJobEnded: If the job has ended.
        """
        return await self._end(
            job_id,
            state="stopped",
            allowed=UNFINISHED_STATES,
            action="stop",
            now=now,
            values={"reason": None, "stopped_by": stopped_by, "stopped_at": now},
        )

    async def fail(self, job_id: UUID, *, reason: str, now: datetime) -> AgentJobDTO:
        """End a queued or running job as ``failed``, with the reason.

        A queued job fails when it can no longer start: its case was closed
        or its requester left (ADR-0152 §8.3). The reason then replaces the
        one it waited with. A step that has not ended is closed with the
        outcome ``failed``.

        Raises:
            AgentJobInvalid: On an empty reason.
            AgentJobNotFound: If the active tenant has no job by this id.
            AgentJobEnded: If the job has ended.
        """
        _require_text(reason, "reason")
        return await self._end(
            job_id,
            state="failed",
            allowed=UNFINISHED_STATES,
            action="fail",
            now=now,
            values={"reason": reason},
        )

    async def interrupt(self, job_id: UUID, *, reason: str, now: datetime) -> AgentJobDTO:
        """End a running job as ``interrupted``, with the reason (ADR-0152 §8.5).

        A step that has not ended is closed with the outcome ``interrupted``.

        Raises:
            AgentJobInvalid: On an empty reason.
            AgentJobNotFound: If the active tenant has no job by this id.
            AgentJobEnded: If the job has ended.
            AgentJobStateInvalid: If the job is not running.
        """
        _require_text(reason, "reason")
        return await self._end(
            job_id,
            state="interrupted",
            allowed=frozenset({"running"}),
            action="interrupt",
            now=now,
            values={"reason": reason},
        )

    # ------------------------------------------------------------------
    # Steps
    # ------------------------------------------------------------------

    async def open_step(
        self,
        job_id: UUID,
        *,
        kind: str,
        now: datetime,
        title: str | None = None,
        instruction: str | None = None,
        model: str | None = None,
    ) -> AgentJobStepDTO:
        """Write the row of a step that starts now, at the job's next position.

        Raises:
            AgentJobInvalid: On a kind outside :data:`STEP_KINDS`.
            AgentJobNotFound: If the active tenant has no job by this id.
            AgentJobEnded: If the job has ended.
            AgentJobStateInvalid: If the job is not running, or has a step
                that has not ended.
        """
        if kind not in STEP_KINDS:
            raise _invalid("A step's kind is not one of the known kinds.", "kind")
        await self._lock_in(job_id, frozenset({"running"}), action="open a step")
        if await self._open_step_ids(job_id):
            raise AgentJobStateInvalid(
                f"Cannot open a step: job {job_id} has a step that has not ended.",
                field="steps",
            )
        next_position = (
            select(func.coalesce(func.max(AgentJobStep.position), 0) + 1)
            .where(AgentJobStep.job_id == job_id)
            .scalar_subquery()
        )
        row = (
            await self._session.execute(
                insert(AgentJobStep)
                .values(
                    tenant_id=await self._active_tenant(),
                    job_id=job_id,
                    position=next_position,
                    kind=kind,
                    title=title,
                    instruction=instruction,
                    tool_calls=[],
                    model=model,
                    usage={},
                    usage_estimated=False,
                    started_at=now,
                    created_at=now,
                )
                .returning(*_STEP_COLUMNS)
            )
        ).one()
        return AgentJobStepDTO(**row._mapping)

    async def complete_step(
        self,
        step_id: UUID,
        *,
        outcome: str,
        now: datetime,
        note: str | None = None,
        tool_calls: list | None = None,
        model: str | None = None,
        usage: dict | None = None,
        usage_estimated: bool = False,
    ) -> AgentJobStepDTO:
        """Complete the row of a step that ends now.

        Args:
            step_id: The step.
            outcome: How it ended, one of :data:`COMPLETION_OUTCOMES`.
            now: The moment it ended.
            note: The step's note.
            tool_calls: The tools called with their arguments, in order.
            model: The model that answered (ADR-0146); ``None`` keeps what
                :meth:`open_step` wrote.
            usage: What the step consumed, stored as given.
            usage_estimated: Whether any part of the usage is an estimate.

        Raises:
            AgentJobInvalid: On an unknown outcome, tool calls of another
                shape, or a usage that is not an object.
            AgentJobNotFound: If the active tenant has no step by this id.
            AgentJobEnded: If the step's job has ended.
            AgentJobStateInvalid: If the step has ended already.
        """
        if outcome not in COMPLETION_OUTCOMES:
            raise _invalid("A step's outcome is not one a step can be completed with.", "outcome")
        calls = [] if tool_calls is None else tool_calls
        _validate_tool_calls(calls)
        consumed = {} if usage is None else usage
        if not isinstance(consumed, dict):
            raise _invalid("A step's usage must be an object.", "usage")
        found = (
            await self._session.execute(
                select(AgentJobStep.job_id).where(AgentJobStep.id == step_id)
            )
        ).one_or_none()
        if found is None:
            raise AgentJobNotFound(f"Cannot complete a step: no step {step_id} in this tenant.")
        # The job first, then the step: every writer locks in this order.
        await self._lock_state(found.job_id, action="complete a step")
        step = (
            await self._session.execute(
                select(AgentJobStep.ended_at).where(AgentJobStep.id == step_id).with_for_update()
            )
        ).one()
        if step.ended_at is not None:
            raise AgentJobStateInvalid(
                f"Cannot complete a step: step {step_id} has ended.", field="steps"
            )
        values: dict[str, Any] = {
            "outcome": outcome,
            "ended_at": now,
            "note": note,
            "tool_calls": calls,
            "usage": consumed,
            "usage_estimated": bool(usage_estimated),
        }
        if model is not None:
            values["model"] = model
        row = (
            await self._session.execute(
                update(AgentJobStep)
                .where(AgentJobStep.id == step_id)
                .values(**values)
                .returning(*_STEP_COLUMNS)
            )
        ).one()
        return AgentJobStepDTO(**row._mapping)

    async def record_step(
        self,
        step_id: UUID,
        *,
        tool_calls: list,
        model: str | None = None,
        usage: dict | None = None,
        usage_estimated: bool = False,
    ) -> AgentJobStepDTO:
        """Write what an open step of a running job has left so far (ADR-0152 §11).

        The row then holds the tools called, the usage and the model while
        the step works, and keeps them when the job is stopped, fails or is
        interrupted under it: those writes close the row and change nothing
        else on it.

        Args:
            step_id: The step.
            tool_calls: The tools called so far with their arguments, in order.
            model: The model that answered (ADR-0146); ``None`` keeps what
                the row holds.
            usage: What the step has consumed so far, stored as given.
            usage_estimated: Whether any part of the usage is an estimate.

        Raises:
            AgentJobInvalid: On tool calls of another shape, or a usage that
                is not an object.
            AgentJobNotFound: If the active tenant has no step by this id.
            AgentJobEnded: If the step's job has ended.
            AgentJobStateInvalid: If the step's job is not running, or the
                step has ended already.
        """
        _validate_tool_calls(tool_calls)
        consumed = {} if usage is None else usage
        if not isinstance(consumed, dict):
            raise _invalid("A step's usage must be an object.", "usage")
        found = (
            await self._session.execute(
                select(AgentJobStep.job_id).where(AgentJobStep.id == step_id)
            )
        ).one_or_none()
        if found is None:
            raise AgentJobNotFound(f"Cannot record a step: no step {step_id} in this tenant.")
        # The job first, then the step: every writer locks in this order.
        await self._lock_in(found.job_id, frozenset({"running"}), action="record a step")
        step = (
            await self._session.execute(
                select(AgentJobStep.ended_at).where(AgentJobStep.id == step_id).with_for_update()
            )
        ).one()
        if step.ended_at is not None:
            raise AgentJobStateInvalid(
                f"Cannot record a step: step {step_id} has ended.", field="steps"
            )
        values: dict[str, Any] = {
            "tool_calls": tool_calls,
            "usage": consumed,
            "usage_estimated": bool(usage_estimated),
        }
        if model is not None:
            values["model"] = model
        row = (
            await self._session.execute(
                update(AgentJobStep)
                .where(AgentJobStep.id == step_id)
                .values(**values)
                .returning(*_STEP_COLUMNS)
            )
        ).one()
        return AgentJobStepDTO(**row._mapping)

    async def list_steps(self, job_id: UUID) -> list[AgentJobStepDTO]:
        """Return a job's steps in order; empty for an unknown job."""
        result = await self._session.execute(
            select(*_STEP_COLUMNS)
            .where(AgentJobStep.job_id == job_id)
            .order_by(AgentJobStep.position.asc())
        )
        return [AgentJobStepDTO(**row._mapping) for row in result.all()]
