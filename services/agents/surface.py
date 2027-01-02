# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (c) 2025-2026 Sönke Pinkernelle

"""What the Agents Section says of a job: the words of one row (ADR-0152 §10.1).

ADR-0152 §10.1: the Section "lists the tenant's jobs: who asked, the ask,
the case, since when, the state, and the step — "step 3 of 6", or the place
in the queue and the reason." This module turns a job's record into those
words. The sentences are those of the approved surface mockup (M-AG-1 r1,
"Copy: AG-3") and, for the states the mockup does not draw, those the owner
ruled on 2027-01-01.

The rules:

* **The stage of a running job.** The kind of the job's last step row — the
  open one, or between two steps the one that ended last: "Planning",
  "Reading the press", "Step 3 of 6", "Composing the proposals". A running
  job without a row yet is planning.
* **n and m.** n is the number of the job's ``work`` rows, m the number of
  steps its plan holds. Without a plan there is no m and no step sentence.
* **A queued job** says its place among the tenant's queued jobs, counted
  from one, and beneath it why it waits
  (:func:`services.agents.wording.wait_reason_text`).
* **An ended job** says where it ended, by its state and by the kind of its
  last row, and beneath it what came of it: the items to review, who
  stopped it, or why it failed. A job that ended before its first row says
  "before it started" when it never started and "while planning" when it
  had.
* **Since** is the moment of asking — ``HH:MM`` today, ``dd Mon HH:MM``
  before, in UTC, as the review block of a case writes a moment — with the
  time since then beneath it for a job at work and the end for an ended one.

The three reads behind a list — the queued, the running and the ended jobs —
are three statements, and a job can move on between two of them. It is then
found twice, and :func:`settle_groups` lists it once, where the later read
found it.

While agents are off, the Section says so above its list (:func:`off_note`):
for the machine while its number of agents is zero, else for the tenant
while its switch is off. A job accepted before stays on the list and is
worked to its end — the switch governs starts only.

A number in a sentence is read from the record or from the limit it states.
Nothing here is a time estimate or a percentage (ADR-0152 §2: the person
sees "step 3 of 6", not a time).

Plain text for the caller to escape: no markup, no request, no database and
no clock — every moment is the caller's ``now``. An ask, a step's title and
a reason are passed through as they stand; what renders them escapes them
(ADR-0152 §6.6).
"""

from __future__ import annotations

from collections.abc import Hashable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Final, Protocol, TypeVar
from uuid import UUID

from services.agents.admission import WAIT_REASONS, AdmissionLimits
from services.agents.stop import may_stop
from services.agents.wording import (
    AGENTS_OFF_FOR_TENANT_TEXT,
    AGENTS_OFF_ON_MACHINE_TEXT,
    short_limit_reason,
    wait_reason_text,
)

if TYPE_CHECKING:
    from core.repositories.agent_job_repository import AgentJobDTO

ENDED_PAGE: Final = 20
"""How many ended jobs the list shows before "Show older", and how many each
further press of it adds (mockup decision D-AG-M-2)."""

AT_WORK_FILTER: Final = "at-work"
"""The state filter's value for the jobs that are queued or running."""

STATE_WORDS: Final[Mapping[str, str]] = {
    "queued": "Queued",
    "running": "Running",
    "landed": "Landed",
    "stopped": "Stopped",
    "failed": "Failed",
    "interrupted": "Interrupted",
}
"""A job's state as the list writes it, in the order a job can pass them."""

ENDED_STATE_FILTERS: Final[tuple[str, ...]] = ("landed", "stopped", "failed", "interrupted")
"""The final states, in the order the state filter offers them."""

PLAN_PENDING_TEXT: Final = "the step count follows with the plan"
"""What stands beneath "Planning" while the job has no plan yet."""

_STAGE_WORDS: Final[Mapping[str, str]] = {
    "plan": "Planning",
    "press": "Reading the press",
    "compose": "Composing the proposals",
}
_ENDED_WHILE: Final[Mapping[str, str]] = {
    "plan": "while planning",
    "press": "while reading the press",
    "compose": "while composing the proposals",
}


class _Identified(Protocol):
    """Anything with an id: a job, for :func:`settle_groups`."""

    @property
    def id(self) -> Hashable:
        """What tells one job from another."""
        ...


_Job = TypeVar("_Job", bound=_Identified)


class StepStanding(Protocol):
    """What these rules read of a step row: its kind and its title.

    Both the repository's full step and its slim mark for a list fit.
    """

    @property
    def kind(self) -> str:
        """The row's kind: ``plan``, ``press``, ``work`` or ``compose``."""
        ...

    @property
    def title(self) -> str | None:
        """The row's title; a work step's is its title in the plan."""
        ...


class CaseNamed(Protocol):
    """What these rules read of a job's case: its id, its number and its title."""

    @property
    def case_id(self) -> UUID:
        """The case."""
        ...

    @property
    def case_number(self) -> int:
        """The case's number in its tenant."""
        ...

    @property
    def title(self) -> str:
        """The case's title."""
        ...


@dataclass(frozen=True)
class StepCell:
    """The Step cell of one row: where the job is, and what stands beneath.

    Attributes:
        lead: The cell's line — "Step 3 of 6", "1st in the queue", "Stopped
            at step 2 of 5".
        sub: The line beneath it, or ``None``.
    """

    lead: str
    sub: str | None = None


@dataclass(frozen=True)
class JobRow:
    """One row of the list: a job in the words the Section shows.

    Attributes:
        job_id: The job.
        state: Its state as recorded.
        state_word: The state as the list writes it.
        ask: The ask in the person's words.
        case_id: The job's case.
        case_number: The case's number, or ``None`` if the case was not read.
        case_title: The case's title, or ``None`` likewise.
        requester: The requester's display name, or ``None`` if it was not read.
        requester_is_reader: Whether the reader asked for this job — the
            mark "you".
        since: The moment of asking.
        since_sub: The time since then for a job at work, its end for an
            ended one.
        step: The Step cell.
        may_stop: Whether the reader may stop the job: it is at work and the
            reader is its requester or an owner (ADR-0152 §8.1).
    """

    job_id: UUID
    state: str
    state_word: str
    ask: str
    case_id: UUID
    case_number: int | None
    case_title: str | None
    requester: str | None
    requester_is_reader: bool
    since: str
    since_sub: str | None
    step: StepCell
    may_stop: bool

    @property
    def case_badge(self) -> str | None:
        """The case's badge, "CASE-0042"; ``None`` if the case was not read."""
        return None if self.case_number is None else case_badge(self.case_number)


@dataclass(frozen=True)
class JobList:
    """What the Section lists: the jobs at work, the ended ones, and the filter's cases.

    Attributes:
        any_job: Whether the tenant has a job at all. Without one the
            Section shows its empty state, whatever the filters say.
        running: The running jobs, oldest ask first.
        queued: The queued jobs in arrival order, after the running ones.
        ended: The ended jobs, newest ask first, as many as were asked for.
        has_older: Whether more ended jobs match than ``ended`` holds.
        cases: The cases that have a job, for the case filter.
    """

    any_job: bool
    running: tuple[JobRow, ...] = ()
    queued: tuple[JobRow, ...] = ()
    ended: tuple[JobRow, ...] = ()
    has_older: bool = False
    cases: tuple[CaseNamed, ...] = ()


@dataclass(frozen=True)
class OffNote:
    """Why no agent can be started here, as the Section's note leads with it.

    Attributes:
        scope: ``"machine"`` or ``"tenant"`` — whose setting holds the
            starts back.
        lead: The note's first sentence, the one a start is refused with.
    """

    scope: str
    lead: str


def off_note(*, tenant_on: bool, limits: AdmissionLimits) -> OffNote | None:
    """Return the note of a Section whose agents are off; ``None`` while they are on.

    The machine is asked first: while its number of agents is zero the
    tenant's switch changes nothing, so the note names the setting that
    holds every start back.

    Args:
        tenant_on: Whether the tenant's switch is on (ADR-0152 §12).
        limits: The limits of the machine; zero agents is off (§4.2).

    Returns:
        The machine's note, else the tenant's, else ``None``.
    """
    if limits.machine_running == 0:
        return OffNote(scope="machine", lead=AGENTS_OFF_ON_MACHINE_TEXT)
    if not tenant_on:
        return OffNote(scope="tenant", lead=AGENTS_OFF_FOR_TENANT_TEXT)
    return None


def case_badge(case_number: int) -> str:
    """Return a case's badge as the case pages write it: "CASE-0042"."""
    return f"CASE-{case_number:04d}"


def settle_groups(
    queued: Sequence[_Job], running: Sequence[_Job], ended: Sequence[_Job]
) -> tuple[list[_Job], list[_Job]]:
    """Return the queued and the running jobs without those a later read found.

    The three groups are read one after the other, in this order, and a job
    only ever moves forward: from queued to running, from either to ended.
    One that moved between two reads is in both; it is listed in the later
    group, which is where it stands.

    Args:
        queued: The queued jobs, read first.
        running: The running jobs, read second.
        ended: The ended jobs, read last.

    Returns:
        The queued jobs that are neither running nor ended, and the running
        jobs that have not ended, each in the order given.
    """
    ended_ids = {job.id for job in ended}
    still_running = [job for job in running if job.id not in ended_ids]
    moved_on = ended_ids | {job.id for job in still_running}
    return [job for job in queued if job.id not in moved_on], still_running


def ordinal(position: int) -> str:
    """Return a place as an ordinal: "1st", "2nd", "3rd", "4th", "11th", "21st"."""
    if 10 <= position % 100 <= 20:
        suffix = "th"
    else:
        suffix = {1: "st", 2: "nd", 3: "rd"}.get(position % 10, "th")
    return f"{position}{suffix}"


def planned_steps(plan: Mapping[str, object] | None) -> int | None:
    """Return m, the number of work steps a plan holds; ``None`` without a plan."""
    if plan is None:
        return None
    steps = plan.get("steps")
    return len(steps) if isinstance(steps, list) else None


def worked_steps(steps: Sequence[StepStanding]) -> int:
    """Return n, the number of a job's ``work`` rows."""
    return sum(1 for step in steps if step.kind == "work")


def items_to_review(items: int) -> str:
    """Return "3 items to review", "1 item to review" or "nothing to review"."""
    if items <= 0:
        return "nothing to review"
    return f"{items} {'item' if items == 1 else 'items'} to review"


def running_cell(plan: Mapping[str, object] | None, steps: Sequence[StepStanding]) -> StepCell:
    """Return the Step cell of a running job: the stage its last row names.

    Args:
        plan: The job's plan, or ``None`` before it is stored.
        steps: The job's step rows in order.

    Returns:
        "Planning", "Reading the press" over "before step 1 of m", "Step n
        of m" over the step's title, or "Composing the proposals".
    """
    of = planned_steps(plan)
    stage = steps[-1].kind if steps else "plan"
    if stage == "work" and of is not None:
        return StepCell(f"Step {worked_steps(steps)} of {of}", steps[-1].title)
    if stage == "press":
        return StepCell(_STAGE_WORDS["press"], None if of is None else f"before step 1 of {of}")
    if stage == "compose":
        return StepCell(_STAGE_WORDS["compose"])
    return StepCell(_STAGE_WORDS["plan"], PLAN_PENDING_TEXT if of is None else None)


def queued_cell(place: int, reason: str | None) -> StepCell:
    """Return the Step cell of a queued job: its place, over why it waits.

    Args:
        place: The job's place among the tenant's queued jobs, from one.
        reason: The sentence that says why it waits, or ``None``.
    """
    return StepCell(f"{ordinal(place)} in the queue", reason)


def ended_cell(
    *,
    state: str,
    reason: str | None,
    plan: Mapping[str, object] | None,
    steps: Sequence[StepStanding],
    started: bool,
    items: int,
    stopped_by: str | None,
) -> StepCell:
    """Return the Step cell of an ended job: where it ended, over what came of it.

    Args:
        state: ``landed``, ``stopped``, ``failed`` or ``interrupted``.
        reason: The reason the job holds: a limit's clause on a landed job,
            why it failed or was interrupted otherwise. Printed as stored.
        plan: The job's plan, or ``None``.
        steps: The job's step rows in order.
        started: Whether the job ever started.
        items: How many items the job's package holds.
        stopped_by: The display name of who stopped it, or ``None``.

    Returns:
        The cell. A landed job says "n of m steps", or "Ended at step n of
        m" — "Ended before step 1 of m" — when it landed at a limit. Any
        other says its state and "at step n of m", "while planning" and so
        on by the kind of its last row, or "before it started".
    """
    word = STATE_WORDS[state]
    of = planned_steps(plan)
    worked = worked_steps(steps)
    if state == "landed":
        review = items_to_review(items)
        if of is None:
            return StepCell(word, review)
        if reason is None:
            return StepCell(
                f"{worked} of {of} steps", f"{review} on the case" if items > 0 else review
            )
        lead = f"Ended at step {worked} of {of}" if worked else f"Ended before step 1 of {of}"
        return StepCell(lead, f"{short_limit_reason(reason) or reason} · {review}")
    sub = reason
    if state == "stopped":
        sub = None if stopped_by is None else f"by {stopped_by}"
    if not steps:
        return StepCell(f"{word} while planning" if started else f"{word} before it started", sub)
    last = steps[-1].kind
    if last == "work" and of is not None:
        return StepCell(f"{word} at step {worked} of {of}", sub)
    return StepCell(f"{word} {_ENDED_WHILE.get(last, _ENDED_WHILE['plan'])}", sub)


def clock_or_day(moment: datetime, *, now: datetime) -> str:
    """Return ``HH:MM`` when ``moment`` falls on the day of ``now`` (UTC), else ``dd Mon HH:MM``."""
    utc = moment.astimezone(UTC)
    if utc.date() == now.astimezone(UTC).date():
        return f"{utc:%H:%M}"
    return f"{utc:%d %b %H:%M}"


def elapsed_text(since: datetime, *, now: datetime) -> str:
    """Return the time since a moment in whole minutes: "13 min", "1 h 05 min"."""
    minutes = max(int((now - since).total_seconds() // 60), 0)
    if minutes < 60:
        return f"{minutes} min"
    return f"{minutes // 60} h {minutes % 60:02d} min"


def ended_text(ended_at: datetime, *, asked_at: datetime) -> str:
    """Return "ended 11:12" — with its day when the job did not end on the day it was asked."""
    return f"ended {clock_or_day(ended_at, now=asked_at)}"


def job_row(
    job: AgentJobDTO,
    steps: Sequence[StepStanding],
    *,
    now: datetime,
    reader_id: UUID,
    reader_is_owner: bool,
    limits: AdmissionLimits,
    names: Mapping[UUID, str],
    cases: Mapping[UUID, CaseNamed],
    place: int | None = None,
    items: int = 0,
) -> JobRow:
    """Return one row of the list for one job.

    Args:
        job: The job.
        steps: Its step rows in order; marks are enough.
        now: The moment the list is read.
        reader_id: The person who reads the list.
        reader_is_owner: Whether that person is an owner of the tenant.
        limits: The limits a queued job's reason is written with.
        names: Display names by user id, for the requester and the stopper.
        cases: The job's case by id.
        place: A queued job's place among the tenant's queued jobs, from one.
        items: How many items the job's package holds.

    Returns:
        The row.
    """
    mine = job.requested_by == reader_id
    requester = names.get(job.requested_by)
    if job.state == "queued":
        waits = None
        if job.reason in WAIT_REASONS:
            waits = wait_reason_text(job.reason, limits, requester_name=None if mine else requester)
        step = queued_cell(place if place is not None else 1, waits)
    elif job.state == "running":
        step = running_cell(job.plan, steps)
    else:
        step = ended_cell(
            state=job.state,
            reason=job.reason,
            plan=job.plan,
            steps=steps,
            started=job.started_at is not None,
            items=items,
            stopped_by=None if job.stopped_by is None else names.get(job.stopped_by),
        )
    if job.ended_at is None:
        since_sub = elapsed_text(job.requested_at, now=now)
    else:
        since_sub = ended_text(job.ended_at, asked_at=job.requested_at)
    case = cases.get(job.case_id)
    return JobRow(
        job_id=job.id,
        state=job.state,
        state_word=STATE_WORDS[job.state],
        ask=job.ask,
        case_id=job.case_id,
        case_number=None if case is None else case.case_number,
        case_title=None if case is None else case.title,
        requester=requester,
        requester_is_reader=mine,
        since=clock_or_day(job.requested_at, now=now),
        since_sub=since_sub,
        step=step,
        may_stop=job.ended_at is None
        and may_stop(requested_by=job.requested_by, person_id=reader_id, is_owner=reader_is_owner),
    )


__all__ = [
    "AT_WORK_FILTER",
    "ENDED_PAGE",
    "ENDED_STATE_FILTERS",
    "PLAN_PENDING_TEXT",
    "STATE_WORDS",
    "CaseNamed",
    "JobList",
    "JobRow",
    "OffNote",
    "StepCell",
    "StepStanding",
    "case_badge",
    "clock_or_day",
    "elapsed_text",
    "ended_cell",
    "ended_text",
    "items_to_review",
    "job_row",
    "off_note",
    "ordinal",
    "planned_steps",
    "queued_cell",
    "running_cell",
    "settle_groups",
    "worked_steps",
]
