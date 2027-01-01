# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (c) 2025-2026 Sönke Pinkernelle

"""One job's four stages, from running to landed (ADR-0152 §2, §5.2, §9).

:func:`run_job` takes a job that is recorded as running and works it to its
end: plan, press, the work steps, compose, landing. It is the rule and
nothing else. What it needs of the database it asks through a port
(:class:`JobStore`), what it needs of the press through a second one
(:class:`Press`), and the model through the core's two call paths
(:class:`AgentCore`); :mod:`services.agents.store` holds the adapters. So
the order of the stages, the notes and the sums are tested without a
database, a feed or a model.

* **Each stage is on record as it starts and as it ends** (§2, §11): a step
  row is opened before the stage does anything and completed when it has
  ended. The plan is stored before the press is read.
* **A work step's row is written while the step works** (§11): its tools so
  far when a tool is called, and its tools, its usage and its model when a
  completion call reports what it consumed. A step that is stopped, fails
  or is interrupted therefore keeps on its row what had been written before
  its end was.
* **The plan call reads the ask and the working file** and is handed
  exactly the plan tool, forced (§2.1, §6.3). **The press stage runs the
  planned queries as written**; no model chooses one (§2.2).
* **A work step is one turn under the job's key** with a conversation of
  its own that holds one text message (§2.3, §3.1). It is offered the
  allowlist it was given and nothing else, and its usage is reported per
  call (§5.3). The system prompt is Shirley's own with the work step's
  addendum; the case brief of a typed turn is not part of it. A step that
  has used all its tool rounds writes its note in one closing call that
  may call no tool, and still ends as ``round_limit``.
* **Landing is the last write** (§9): the package, the ``job_landed`` line
  and the job's end, in one transaction of the store.
* **Usage is added up per step and per job** (§5.3); the press stage's own
  model calls are not counted.
* **Before each planned step the limits are checked** (§5.2): the time since
  the job started and the tokens its calls have used. When either is used
  up, the press queries and work steps that remain are skipped and the job
  composes with what it has. The compose call is told at which step the
  work ended and why, and the job lands with that reason. The step it names
  is the last work step that ran: 0 when none did.
* **A job past its grace period fails** (§5.2). The check before a planned
  step and before compose says so, and a watch over the whole run ends a
  stage that does not return.
* **A job whose case was closed, or whose requester is no longer an active
  member of the tenant, fails** (§8.3). Both are asked before each planned
  step and before compose, and once more when the case refuses the landing;
  :func:`end_reason` is the rule. A requester who leaves after the last
  check changes nothing: the package lands.
* **A job that was stopped has its turn closed** (§8.1). The runner writes
  the stop and then cancels the run, which reaches a turn wherever it is:
  streaming, in a tool call, or waiting for its place. The record says so as
  well: the step's row and the job's usage are written after every
  completion call of a turn, in one transaction, and a job that has ended
  refuses the write, which closes the turn. The sum of a stopped job
  therefore counts every call whose usage was written before the stop was,
  those of the step under way included, and the row of the stopped step
  counts the same calls; a call that reported in between is in neither.

A stage that fails ends the job as failed with one fixed reason; a job past
its grace period, one whose case was closed and one whose requester left,
each with its own — the grace period's also when the stage answered the
watch's cancellation with an error of its own. The step that was under way
is completed as failed with the model and the usage of the calls it had
made, then the job's sum is recorded; neither write keeps the job from its
end when the database does not take it. Ending a job as failed is one write
of the store: the job's row, its requested package closed without items and
the ``job_ended`` line (§8.3, §8.4). When that write is not taken, it leaves
the run, and the runner ends the job (:mod:`services.agents.runner`).

A job's ask, plan, queries and notes name holdings. No log line written
here carries one: a line names the job, the stage and a kind of error.
"""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import AsyncGenerator, Awaitable, Callable, Mapping, Sequence
from contextlib import aclosing
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Final, Literal, Protocol, TypeVar
from uuid import UUID

from core.exceptions import PortfoliFlowError
from services.agents.admission import JobRef
from services.agents.compose import COMPOSE_SYSTEM_PROMPT, compose_messages
from services.agents.context import StepNote, clip_note
from services.agents.job_limits import JobLimits
from services.agents.limits import JOB_GRACE_SECONDS
from services.agents.plan import (
    PLAN_SYSTEM_PROMPT,
    PLAN_TOOL,
    PLAN_TOOL_NAME,
    Plan,
    plan_from_tool_calls,
    plan_messages,
)
from services.agents.press import PressFound, press_note
from services.agents.wording import (
    CASE_CLOSED_REASON,
    RAN_PAST_TIME_LIMIT_REASON,
    REQUESTER_LEFT_REASON,
    STEP_FAILED_REASON,
    LimitReason,
    ended_at_limit_text,
    limit_reason_text,
)
from services.agents.work import ROUND_CAP_INSTRUCTION, WORK_STEP_ADDENDUM, work_step_text
from services.ai_models import Conversation, Message, MessageRole
from services.ai_usage import CallUsage, add_usage
from services.cases.proposals import PROPOSAL_TOOL, PROPOSAL_TOOL_NAME, items_from_tool_calls
from services.turn_gate import TurnKey

logger = logging.getLogger(__name__)

T = TypeVar("T")

JobOutcome = Literal["landed", "failed", "over"]
"""How a run ended: the package landed, a stage failed, or the job had
ended elsewhere and the run wrote nothing more."""

StepOutcome = Literal["ended", "round_limit"]

_Read = Literal["tool", "usage"]
"""What an event of a turn gave the record: a tool that was called, or what a
completion call consumed."""

_PLAN: Final = "plan"
_PRESS: Final = "press"
_WORK: Final = "work"
_COMPOSE: Final = "compose"
_LANDING: Final = "landing"

_PAST_GRACE: Final = "the grace period after its time limit has passed"
"""The kind a log line names when a job is ended past its grace period."""


class JobOver(PortfoliFlowError):
    """The job has ended elsewhere; the run writes nothing more.

    Raised by a :class:`JobStore` when the job is no longer unfinished —
    another writer ended it.
    """

    def __init__(self, message: str = "The agent's job has already ended.") -> None:
        super().__init__(message)


class LandingRefused(PortfoliFlowError):
    """The case no longer takes the package: it was closed, or is gone."""

    def __init__(self, message: str = "The case no longer takes the agent's proposal.") -> None:
        super().__init__(message)


class _StageFailed(Exception):
    """A stage could not do its work. Carries the stage, a kind and the reason
    the job's record is given, no value."""

    def __init__(self, stage: str, kind: str, *, reason: str = STEP_FAILED_REASON) -> None:
        super().__init__(f"{stage}: {kind}")
        self.stage = stage
        self.kind = kind
        self.reason = reason


@dataclass(frozen=True)
class JobFacts:
    """What a run reads of its job before the first stage.

    Attributes:
        ask: The ask in the person's words, whole.
        case_number: The number of the job's case.
        case_title: The title of the job's case.
        limits: The limits the job was filed with (``agent_jobs.limits``).
        started_at: The moment the job was recorded as running; its time
            limit counts from it (ADR-0152 §5.1).
    """

    ask: str
    case_number: int
    case_title: str
    limits: Mapping[str, Any]
    started_at: datetime


@dataclass(frozen=True)
class Standing:
    """What a job stands on besides its own record (ADR-0152 §8.3).

    Attributes:
        case_open: The job's case is there and takes writes: it is open or
            waiting.
        requester_active: The person who started the job is an active member
            of the tenant.
    """

    case_open: bool
    requester_active: bool


def end_reason(standing: Standing) -> str | None:
    """Return why a job must end that lost its case or its requester.

    The one rule for a running job and for a queued one whose place comes.
    A closed case is named before a requester who left.

    Args:
        standing: The case and the requester as they are now.

    Returns:
        The reason the job's record is given, or ``None`` when the job may
        go on.
    """
    if not standing.case_open:
        return CASE_CLOSED_REASON
    if not standing.requester_active:
        return REQUESTER_LEFT_REASON
    return None


@dataclass(frozen=True)
class CaseFile:
    """The job's case as a call reads it.

    Attributes:
        text: The working file as text, bounded where it is composed.
        live_threads: The case's live threads, title to id.
    """

    text: str
    live_threads: Mapping[str, UUID]


@dataclass(frozen=True)
class JobRun:
    """How a run ended.

    Attributes:
        outcome: See :data:`JobOutcome`.
        items: The items of the landed package; 0 otherwise.
        limit: The limit at which a landed job handed in what it had;
            ``None`` for a job that worked its whole plan, and for every
            other outcome.
    """

    outcome: JobOutcome
    items: int = 0
    limit: LimitReason | None = None


class JobStore(Protocol):
    """What a run reads and writes of one job. Every call is its own transaction.

    Every write raises :class:`JobOver` when the job has ended.
    """

    async def facts(self) -> JobFacts:
        """Return the job's ask, case and limits."""
        ...

    async def standing(self) -> Standing:
        """Return whether the job's case still takes writes and its requester is active."""
        ...

    async def case_file(self, *, now: datetime) -> CaseFile:
        """Return the working file as text, read now, and the live threads."""
        ...

    async def resolve_llm(self) -> Any:
        """Resolve the requester's Shirley model for one call (ADR-0152 §5.5)."""
        ...

    def tool_context(self) -> Any:
        """Return the tool context of a work step: the tenant and the requester."""
        ...

    async def open_step(
        self,
        *,
        kind: str,
        now: datetime,
        title: str | None = None,
        instruction: str | None = None,
    ) -> UUID:
        """Write the row of a step that starts now and return its id."""
        ...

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
        ...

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
        """Write what the open step has left so far.

        With ``job_usage`` the job's usage is replaced by that sum in the
        same transaction, so a step's row and its job never count different
        calls.
        """
        ...

    async def store_plan(self, plan: dict[str, Any]) -> None:
        """Store the job's plan."""
        ...

    async def record_usage(self, *, usage: dict[str, int], estimated: bool) -> None:
        """Replace the job's usage with the sum so far."""
        ...

    async def land(
        self, *, items: list[dict[str, Any]], now: datetime, reason: str | None = None
    ) -> None:
        """Land the package, write ``job_landed`` and end the job as landed.

        Args:
            items: The package's items.
            now: The moment of the landing.
            reason: Why the job ended early, for a job that reached a limit
                (ADR-0152 §5.2); ``None`` for a job that worked its whole plan.

        Raises:
            LandingRefused: If the case no longer takes the package.
        """
        ...

    async def fail(self, *, reason: str, now: datetime) -> None:
        """End the job as failed, with the reason.

        The job's requested package is closed without items and its case
        gets the ``job_ended`` line, in the same transaction; a closed case
        gets nothing (ADR-0152 §8.3, §8.4).
        """
        ...


class Press(Protocol):
    """The press stage's way out: one planned query, run as written."""

    async def __call__(self, query: str) -> PressFound:
        """Run one query and return what it brought back."""
        ...


class AgentCore(Protocol):
    """The part of :class:`services.ai_service_core.AIServiceCore` a run calls."""

    def get_system_prompt(self) -> str:
        """Return Shirley's system prompt."""
        ...

    async def run_synthesis(
        self,
        *,
        system_prompt: str,
        context_messages: list[dict[str, Any]],
        tool: dict[str, Any],
        llm: Any,
        tool_choice: Any = "auto",
    ) -> Any:
        """Run one call with one tool and return its result."""
        ...

    def stream_response(
        self,
        conversation: Conversation,
        system_prompt: str = "",
        *,
        tool_context: Any = None,
        llm: Any,
        tool_names: frozenset[str] | None = None,
        turn_key: TurnKey | None = None,
        report_usage: bool = False,
        closing_instruction: str | None = None,
    ) -> AsyncGenerator[Any, None]:
        """Run one turn and yield its events; closing it gives its place back."""
        ...


def _forced(tool_name: str) -> dict[str, Any]:
    """Return the tool choice that forces one tool."""
    return {"type": "function", "function": {"name": tool_name}}


def _arguments(raw: object) -> dict[str, Any]:
    """Return a tool call's arguments as the record wants them: an object.

    The stream carries them as the raw JSON string; a string that does not
    parse, or parses to anything but an object, is recorded as empty.
    """
    if isinstance(raw, dict):
        return raw
    if not isinstance(raw, str):
        return {}
    try:
        parsed = json.loads(raw)
    except ValueError:
        return {}
    return parsed if isinstance(parsed, dict) else {}


def plan_within(plan: Plan, limits: JobLimits) -> Plan:
    """Return the plan cut to the limits the job was filed with (ADR-0152 §5.1).

    The plan call cuts to the limits of the day; a job is bound by its own.
    What is cut here is added to what the plan already records as cut.
    """
    steps = plan.steps[: limits.work_steps]
    queries = plan.press_queries[: limits.press_queries]
    if len(steps) == len(plan.steps) and len(queries) == len(plan.press_queries):
        return plan
    return Plan(
        steps=steps,
        press_queries=queries,
        steps_cut=plan.steps_cut + len(plan.steps) - len(steps),
        press_queries_cut=plan.press_queries_cut + len(plan.press_queries) - len(queries),
    )


@dataclass
class _Turn:
    """What a run keeps of one work step's turn."""

    tool_calls: list[dict[str, Any]] = field(default_factory=list)
    usages: list[CallUsage] = field(default_factory=list)
    model: str | None = None
    text: str = ""
    iterations: int = 0
    finished: bool = False
    failed: bool = False

    def read(self, event: Any) -> _Read | None:
        """Take what the record needs from one event; a tool's result is never read.

        Returns:
            ``"tool"`` when the event named a tool that was called,
            ``"usage"`` when it reported what a completion call consumed,
            ``None`` for every other event.
        """
        kind = getattr(event, "event_type", None)
        payload = getattr(event, "payload", None)
        if not isinstance(payload, Mapping):
            return None
        if kind == "tool_called":
            self.tool_calls.append(
                {
                    "name": str(payload.get("name") or ""),
                    "arguments": _arguments(payload.get("arguments")),
                }
            )
            return "tool"
        if kind == "call_usage":
            model = payload.get("model")
            if isinstance(model, str) and model:
                self.model = model
            usage = payload.get("usage")
            if isinstance(usage, CallUsage):
                self.usages.append(usage)
                return "usage"
        elif kind == "stream_finished":
            message = payload.get("message")
            content = getattr(message, "content", "")
            self.text = content if isinstance(content, str) else ""
            iterations = payload.get("iterations")
            self.iterations = iterations if isinstance(iterations, int) else 0
            self.finished = True
        elif kind == "error":
            self.failed = True
        return None


@dataclass
class _OpenStep:
    """The step on record that has not ended, and what its calls have left so far."""

    step_id: UUID
    usage: CallUsage | None = None
    model: str | None = None
    tool_calls: list[dict[str, Any]] | None = None


class _Run:
    """One run of one job: the stages in their order, the notes and the sums."""

    def __init__(
        self,
        job: JobRef,
        *,
        store: JobStore,
        core: AgentCore,
        press: Press,
        tools: frozenset[str],
        clock: Callable[[], datetime],
    ) -> None:
        self._job = job
        self._store = store
        self._core = core
        self._press = press
        self._tools = tools
        self._clock = clock
        self._usages: list[CallUsage] = []
        self._stage: str = _PLAN
        self._limit: LimitReason | None = None
        self._worked = 0
        self._step: _OpenStep | None = None

    async def _guarded(self, stage: str, work: Awaitable[T]) -> T:
        """Await a stage; whatever it raises becomes the stage's failure."""
        self._stage = stage
        try:
            return await work
        except (JobOver, _StageFailed):
            raise
        except Exception as exc:  # noqa: BLE001 — a stage's failure ends the job, never the runner
            raise _StageFailed(stage, type(exc).__name__) from exc

    async def _open(
        self, kind: str, *, title: str | None = None, instruction: str | None = None
    ) -> _OpenStep:
        """Write the row of a step that starts now and hold it until it has ended."""
        step_id = await self._store.open_step(
            kind=kind, now=self._clock(), title=title, instruction=instruction
        )
        self._step = _OpenStep(step_id)
        return self._step

    async def _complete(self, step: _OpenStep, *, outcome: str, note: str | None = None) -> None:
        """Complete the row of a step that ends now, with what its calls have left."""
        await self._store.complete_step(
            step.step_id,
            outcome=outcome,
            now=self._clock(),
            note=note,
            tool_calls=step.tool_calls,
            model=step.model,
            usage=None if step.usage is None else step.usage.to_record(),
            usage_estimated=step.usage is not None and step.usage.estimated,
        )
        self._step = None

    async def _record_usage(self) -> None:
        """Write the job's sum: the calls of its steps so far."""
        total = add_usage(self._usages)
        await self._store.record_usage(usage=total.to_record(), estimated=total.estimated)

    async def _record_step(self, step: _OpenStep, turn: _Turn, *, with_sum: bool) -> None:
        """Write the open step's tools, usage and model so far (ADR-0152 §11).

        After a call that reported what it consumed the job's sum goes with
        it, in the store's one transaction: its ended steps' calls and
        those of the turn under way.
        """
        so_far = add_usage(turn.usages)
        total = add_usage([*self._usages, *turn.usages])
        await self._store.record_step(
            step.step_id,
            tool_calls=list(turn.tool_calls),
            model=turn.model,
            usage=so_far.to_record() if turn.usages else None,
            usage_estimated=bool(turn.usages) and so_far.estimated,
            job_usage=total.to_record() if with_sum else None,
            job_usage_estimated=with_sum and total.estimated,
        )

    async def _try_to_record(self, what: str, write: Awaitable[None]) -> None:
        """Await a write that ends neither a turn nor a failing job's way to its end."""
        try:
            await write
        except JobOver:
            raise
        except Exception as exc:  # noqa: BLE001 — a later write carries the job on
            logger.warning(
                "agent job %s: %s could not be recorded (%s).",
                self._job.job_id,
                what,
                type(exc).__name__,
            )

    def _elapsed(self, facts: JobFacts) -> float:
        """Return the seconds since the job was recorded as running."""
        return (self._clock() - facts.started_at).total_seconds()

    def _past_grace(self) -> _StageFailed:
        """Return the failure of a job that still runs past its grace period."""
        return _StageFailed(self._stage, _PAST_GRACE, reason=RAN_PAST_TIME_LIMIT_REASON)

    def _within_grace(self, facts: JobFacts, limits: JobLimits) -> float:
        """Read the clock; a job past its grace period fails (ADR-0152 §5.2).

        Returns:
            The seconds since the job started.
        """
        elapsed = self._elapsed(facts)
        if elapsed >= limits.time_limit_seconds + JOB_GRACE_SECONDS:
            raise self._past_grace()
        return elapsed

    async def _in_standing(self) -> None:
        """Ask for the case and the requester; a job that lost either fails (ADR-0152 §8.3)."""
        reason = end_reason(await self._store.standing())
        if reason is not None:
            raise _StageFailed(self._stage, reason, reason=reason)

    async def _refusal_reason(self) -> str:
        """Return why the case refused the landing, asked of the store once more."""
        try:
            standing = await self._store.standing()
        except JobOver:
            raise
        except Exception as exc:  # noqa: BLE001 — the job fails either way
            logger.warning(
                "agent job %s: why its landing was refused could not be read (%s).",
                self._job.job_id,
                type(exc).__name__,
            )
            return STEP_FAILED_REASON
        return end_reason(standing) or STEP_FAILED_REASON

    async def _may_go_on(self, facts: JobFacts, limits: JobLimits) -> bool:
        """Check the job before a planned step: its standing, then its limits (ADR-0152 §5.2, §8.3).

        Returns:
            ``False`` when a limit is used up — the time is asked before the
            tokens. Which one is kept, and every step that remains is skipped.
        """
        if self._limit is not None:
            return False
        elapsed = self._within_grace(facts, limits)
        await self._in_standing()
        if elapsed >= limits.time_limit_seconds:
            self._limit = "time"
        elif add_usage(self._usages).total_tokens >= limits.token_budget:
            self._limit = "tokens"
        if self._limit is None:
            return True
        logger.info(
            "agent job %s: a limit is used up (%s) after %d work steps; "
            "the steps that remain are skipped.",
            self._job.job_id,
            self._limit,
            self._worked,
        )
        return False

    async def run(self) -> JobRun:
        facts = await self._store.facts()
        watch: asyncio.Timeout | None = None
        try:
            try:
                limits = JobLimits.from_record(dict(facts.limits))
            except ValueError as exc:
                raise _StageFailed(_PLAN, "the job's limits are unreadable") from exc
            left = limits.time_limit_seconds + JOB_GRACE_SECONDS - self._elapsed(facts)
            watch = asyncio.timeout(max(left, 0.0))
            try:
                async with watch:
                    items = await self._stages(facts, limits)
            except TimeoutError as exc:
                if not watch.expired():
                    raise
                raise self._past_grace() from exc
        except _StageFailed as failed:
            # A stage may answer the watch's cancellation with an error of
            # its own; the job then still ran past its time limit.
            past_grace = watch is not None and watch.expired()
            logger.warning(
                "agent job %s: the %s stage failed (%s).",
                self._job.job_id,
                failed.stage,
                _PAST_GRACE if past_grace else failed.kind,
            )
            if self._step is not None:
                await self._try_to_record(
                    "the failed step", self._complete(self._step, outcome="failed")
                )
            await self._try_to_record("its usage", self._record_usage())
            await self._store.fail(
                reason=RAN_PAST_TIME_LIMIT_REASON if past_grace else failed.reason,
                now=self._clock(),
            )
            return JobRun(outcome="failed")
        return JobRun(outcome="landed", items=len(items), limit=self._limit)

    async def _stages(self, facts: JobFacts, limits: JobLimits) -> list[dict[str, Any]]:
        """Work the four stages and land the package; return its items."""
        plan = await self._guarded(_PLAN, self._plan(facts, limits))
        notes = await self._guarded(_PRESS, self._press_stage(facts, plan, limits))
        notes = await self._guarded(_WORK, self._work(facts, plan, limits, notes))
        items = await self._guarded(_COMPOSE, self._compose(facts, plan, limits, notes))
        self._stage = _LANDING
        reason = None if self._limit is None else limit_reason_text(self._limit)
        try:
            await self._store.land(items=items, now=self._clock(), reason=reason)
        except LandingRefused as exc:
            raise _StageFailed(
                _LANDING,
                "the case no longer takes the package",
                reason=await self._refusal_reason(),
            ) from exc
        return items

    async def _plan(self, facts: JobFacts, limits: JobLimits) -> Plan:
        step = await self._open(_PLAN)
        file = await self._store.case_file(now=self._clock())
        llm = await self._store.resolve_llm()
        result = await self._core.run_synthesis(
            system_prompt=PLAN_SYSTEM_PROMPT,
            context_messages=plan_messages(facts.ask, file.text),
            tool=dict(PLAN_TOOL),
            tool_choice=_forced(PLAN_TOOL_NAME),
            llm=llm,
        )
        self._count(step, [result.usage], model=result.model or getattr(llm, "model", None))
        answered, reasons = plan_from_tool_calls(result.tool_calls)
        if reasons:
            logger.info(
                "agent job %s: %d parts of the plan's answer were dropped.",
                self._job.job_id,
                len(reasons),
            )
        if answered is None:
            raise _StageFailed(_PLAN, "the answer holds no usable plan")
        plan = plan_within(answered, limits)
        await self._store.store_plan(plan.to_record())
        await self._complete(step, outcome="ended")
        await self._record_usage()
        return plan

    def _count(
        self, step: _OpenStep, usages: Sequence[CallUsage | None], *, model: str | None
    ) -> None:
        """Add a step's calls to the job's; the step keeps its own sum and its model."""
        counted = [usage for usage in usages if usage is not None]
        self._usages.extend(counted)
        step.usage = add_usage(counted)
        step.model = model

    async def _press_stage(self, facts: JobFacts, plan: Plan, limits: JobLimits) -> list[StepNote]:
        notes: list[StepNote] = []
        for query in plan.press_queries:
            if not await self._may_go_on(facts, limits):
                break
            step = await self._open(_PRESS, title=query)
            note = clip_note(press_note(await self._press(query)))
            await self._complete(step, outcome="ended", note=note)
            notes.append(StepNote(kind="press", title=query, note=note))
        return notes

    async def _work(
        self, facts: JobFacts, plan: Plan, limits: JobLimits, press_notes: list[StepNote]
    ) -> list[StepNote]:
        notes = list(press_notes)
        system_prompt = f"{self._core.get_system_prompt()}\n\n{WORK_STEP_ADDENDUM}"
        key = TurnKey(
            tenant_id=self._job.tenant_id,
            user_id=self._job.requested_by,
            job_id=self._job.job_id,
        )
        for position, planned in enumerate(plan.steps, start=1):
            if not await self._may_go_on(facts, limits):
                break
            step = await self._open(_WORK, title=planned.title, instruction=planned.instruction)
            llm = await self._store.resolve_llm()
            conversation = Conversation()
            conversation.add_message(
                Message(
                    role=MessageRole.USER,
                    content=work_step_text(
                        ask=facts.ask,
                        case_number=facts.case_number,
                        case_title=facts.case_title,
                        plan=plan,
                        position=position,
                        notes=notes,
                    ),
                )
            )
            turn = _Turn()
            try:
                async with aclosing(
                    self._core.stream_response(
                        conversation,
                        system_prompt,
                        tool_context=self._store.tool_context(),
                        llm=llm,
                        tool_names=self._tools,
                        turn_key=key,
                        report_usage=True,
                        closing_instruction=ROUND_CAP_INSTRUCTION,
                    )
                ) as events:
                    async for event in events:
                        seen = turn.read(event)
                        if seen == "tool":
                            await self._try_to_record(
                                "its tools so far",
                                self._record_step(step, turn, with_sum=False),
                            )
                        elif seen == "usage":
                            await self._try_to_record(
                                "its usage so far",
                                self._record_step(step, turn, with_sum=True),
                            )
            finally:
                step.tool_calls = turn.tool_calls
                if turn.usages or turn.finished:
                    self._count(step, turn.usages, model=turn.model or getattr(llm, "model", None))
            if turn.failed or not turn.finished:
                raise _StageFailed(_WORK, "the turn ended with an error")
            outcome: StepOutcome = (
                "round_limit" if turn.iterations >= limits.tool_rounds_per_step else "ended"
            )
            note = clip_note(turn.text)
            await self._complete(step, outcome=outcome, note=note)
            await self._record_usage()
            notes.append(StepNote(kind="work", title=planned.title, note=note))
            self._worked = position
        return notes

    async def _compose(
        self, facts: JobFacts, plan: Plan, limits: JobLimits, notes: list[StepNote]
    ) -> list[dict[str, Any]]:
        self._within_grace(facts, limits)
        await self._in_standing()
        ended_early = (
            None
            if self._limit is None
            else ended_at_limit_text(step=self._worked, of=len(plan.steps), reason=self._limit)
        )
        step = await self._open(_COMPOSE)
        file = await self._store.case_file(now=self._clock())
        llm = await self._store.resolve_llm()
        result = await self._core.run_synthesis(
            system_prompt=COMPOSE_SYSTEM_PROMPT,
            context_messages=compose_messages(
                ask=facts.ask, file_text=file.text, notes=notes, ended_early=ended_early
            ),
            tool=dict(PROPOSAL_TOOL),
            tool_choice=_forced(PROPOSAL_TOOL_NAME),
            llm=llm,
        )
        self._count(step, [result.usage], model=result.model or getattr(llm, "model", None))
        calls = [call for call in result.tool_calls if call.get("name") == PROPOSAL_TOOL_NAME]
        if not calls:
            raise _StageFailed(_COMPOSE, "the answer holds no package")
        items, reasons = items_from_tool_calls(calls, live_threads=file.live_threads)
        if reasons:
            logger.info(
                "agent job %s: %d items of the package were dropped.",
                self._job.job_id,
                len(reasons),
            )
        await self._complete(step, outcome="ended")
        await self._record_usage()
        return items


async def run_job(
    job: JobRef,
    *,
    store: JobStore,
    core: AgentCore,
    press: Press,
    tools: frozenset[str],
    clock: Callable[[], datetime],
) -> JobRun:
    """Work a running job through its four stages to its end.

    Args:
        job: The job, recorded as running.
        store: The job's way to the database.
        core: The AI core.
        press: The press stage's way out.
        tools: The names a work step is offered
            (:func:`services.agents.allowlist.work_step_tools`).
        clock: Returns the moment of a write, timezone-aware.

    Returns:
        How the run ended. A job that reaches its time limit or its token
        budget lands with what it has and says so; a stage that fails, a
        grace period that has passed, a closed case and a requester who
        left end the job as failed; a job that had ended elsewhere is left
        as it is.

    Raises:
        Exception: What the first read of the job, the landing or the write
            of its failure raised, a refused landing apart. The job is then
            still recorded as running, and the caller ends it. Nothing
            another stage raises leaves this function, a cancellation
            apart.
    """
    try:
        return await _Run(job, store=store, core=core, press=press, tools=tools, clock=clock).run()
    except JobOver:
        logger.info("agent job %s: it has ended elsewhere; the run stops.", job.job_id)
        return JobRun(outcome="over")


__all__ = [
    "AgentCore",
    "CaseFile",
    "JobFacts",
    "JobOutcome",
    "JobOver",
    "JobRun",
    "JobStore",
    "LandingRefused",
    "Press",
    "Standing",
    "end_reason",
    "plan_within",
    "run_job",
]
