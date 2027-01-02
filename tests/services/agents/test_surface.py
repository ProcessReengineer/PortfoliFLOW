# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (c) 2025-2026 Sönke Pinkernelle

"""The words of one row of the Agents Section (ADR-0152 §10.1; mockup M-AG-1 r1).

Each sentence is pinned as the mockup fixed it, or as the owner ruled it on
2027-01-01 for a state the mockup does not draw. No database: a job and its
marks are built here. All moments are fixed.

Coverage
--------
* SF-01: the stage of a running job, by its last row; between two steps;
  before the first row; the step count only with a plan.
* SF-02: a queued job — its place as an ordinal over its reason, to the
  requester and to anyone else; the machine at zero; no reason.
* SF-03: an ended job — by its state and by the kind of its last row, and
  the texts for the states the mockup does not draw.
* SF-04: since and what stands beneath it.
* SF-05: people, the case and who may stop.
* SF-06: an ask, a title and a reason pass through as they stand.
* SF-07: a job that moved on between two of the list's three reads is
  listed once, where the later read found it; a case's badge.
* SF-08: the note of agents that are off — the machine at zero before the
  tenant's switch, each with the sentence a start is refused with; none
  while agents are on.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest

from core.repositories.agent_job_repository import (
    ENDED_STATES,
    JOB_STATES,
    AgentJobCaseMark,
    AgentJobDTO,
    AgentJobStepMark,
)
from services.agents.admission import AdmissionLimits
from services.agents.surface import (
    ENDED_STATE_FILTERS,
    PLAN_PENDING_TEXT,
    STATE_WORDS,
    OffNote,
    StepCell,
    case_badge,
    clock_or_day,
    elapsed_text,
    ended_cell,
    ended_text,
    items_to_review,
    job_row,
    off_note,
    ordinal,
    planned_steps,
    queued_cell,
    running_cell,
    settle_groups,
)
from services.agents.wording import (
    AGENTS_OFF_FOR_TENANT_TEXT,
    AGENTS_OFF_ON_MACHINE_TEXT,
    CASE_CLOSED_REASON,
    RESTARTED_REASON,
    STEP_FAILED_REASON,
    limit_reason_text,
)

_NOW = datetime(2026, 12, 28, 14, 19, tzinfo=UTC)
_ASKED = datetime(2026, 12, 28, 14, 6, tzinfo=UTC)
_LIMITS = AdmissionLimits(
    person_running=3, person_unfinished=6, tenant_running=3, machine_running=3
)
_TENANT = uuid4()
_CASE = uuid4()
_OKAFOR = uuid4()
_HARTWIG = uuid4()
_NAMES = {_OKAFOR: "J. Okafor", _HARTWIG: "M. Hartwig"}
_CASES = {_CASE: AgentJobCaseMark(case_id=_CASE, case_number=42, title="General meeting")}
_PLAN = {"steps": [{"title": f"Step {n}", "instruction": "Do it."} for n in range(1, 7)]}


def _job(state: str = "running", **values: object) -> AgentJobDTO:
    job = AgentJobDTO(
        id=uuid4(),
        tenant_id=_TENANT,
        case_id=_CASE,
        proposal_id=uuid4(),
        requested_by=_OKAFOR,
        ask="Prepare the general meeting",
        state=state,
        reason=None,
        plan=None,
        limits={},
        usage={},
        usage_estimated=False,
        requested_at=_ASKED,
        started_at=None if state == "queued" else _ASKED + timedelta(minutes=1),
        ended_at=_ASKED + timedelta(minutes=10) if state in ENDED_STATES else None,
        stopped_by=None,
        stopped_at=None,
        created_at=_ASKED,
    )
    return replace(job, **values)  # type: ignore[arg-type]


def _marks(*kinds: str, open_last: bool = False, title: str | None = None) -> list:
    job_id = uuid4()
    marks = []
    for position, kind in enumerate(kinds, start=1):
        is_last = position == len(kinds)
        marks.append(
            AgentJobStepMark(
                job_id=job_id,
                position=position,
                kind=kind,
                title=title if is_last else None,
                outcome=None if is_last and open_last else "ended",
                ended_at=None if is_last and open_last else _ASKED,
            )
        )
    return marks


def _row(job: AgentJobDTO, steps: list | None = None, **values: object):
    arguments: dict = {
        "now": _NOW,
        "reader_id": _OKAFOR,
        "reader_is_owner": False,
        "limits": _LIMITS,
        "names": _NAMES,
        "cases": _CASES,
    }
    arguments.update(values)
    return job_row(job, steps or [], **arguments)


# ---------------------------------------------------------------------------
# SF-01: the stage of a running job
# ---------------------------------------------------------------------------


def test_sf01_a_running_job_without_a_row_is_planning() -> None:
    assert running_cell(None, []) == StepCell("Planning", PLAN_PENDING_TEXT)
    assert PLAN_PENDING_TEXT == "the step count follows with the plan"


def test_sf01_the_open_plan_row_reads_planning() -> None:
    assert running_cell(None, _marks("plan", open_last=True)) == StepCell(
        "Planning", "the step count follows with the plan"
    )


def test_sf01_once_the_plan_is_stored_planning_promises_no_count() -> None:
    """Between the plan's end and the first row after it the count is there already."""
    assert running_cell(_PLAN, _marks("plan")) == StepCell("Planning", None)


def test_sf01_the_press_reads_before_step_one_of_m() -> None:
    assert running_cell(_PLAN, _marks("plan", "press", "press", open_last=True)) == StepCell(
        "Reading the press", "before step 1 of 6"
    )


def test_sf01_a_work_step_reads_step_n_of_m_over_its_title() -> None:
    steps = _marks(
        "plan", "press", "work", "work", "work", open_last=True, title="Fee terms and the step-down"
    )
    assert running_cell(_PLAN, steps) == StepCell("Step 3 of 6", "Fee terms and the step-down")


def test_sf01_between_two_steps_the_cell_shows_the_step_that_ended_last() -> None:
    steps = _marks("plan", "work", "work", title="Read the reports")
    assert running_cell(_PLAN, steps) == StepCell("Step 2 of 6", "Read the reports")


def test_sf01_the_compose_stage_reads_composing_the_proposals() -> None:
    steps = _marks("plan", "work", "compose", open_last=True)
    assert running_cell(_PLAN, steps) == StepCell("Composing the proposals", None)


def test_sf01_without_a_plan_there_is_no_step_sentence() -> None:
    """A record the loop does not write: a work row on a job without a plan."""
    assert running_cell(None, _marks("work", open_last=True)).lead == "Planning"
    assert running_cell(None, _marks("press", open_last=True)) == StepCell(
        "Reading the press", None
    )


def test_sf01_m_is_the_number_of_steps_the_plan_holds() -> None:
    assert planned_steps(None) is None
    assert planned_steps(_PLAN) == 6
    assert planned_steps({"steps": "six"}) is None


# ---------------------------------------------------------------------------
# SF-02: a queued job
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("place", "word"),
    [
        (1, "1st"),
        (2, "2nd"),
        (3, "3rd"),
        (4, "4th"),
        (11, "11th"),
        (12, "12th"),
        (13, "13th"),
        (21, "21st"),
        (22, "22nd"),
        (23, "23rd"),
        (101, "101st"),
        (111, "111th"),
    ],
)
def test_sf02_a_place_is_an_ordinal(place: int, word: str) -> None:
    assert ordinal(place) == word
    assert queued_cell(place, None) == StepCell(f"{word} in the queue", None)


def test_sf02_the_persons_reason_reads_your_to_the_requester_and_the_name_to_anyone_else() -> None:
    job = _job("queued", reason="person")
    assert _row(job, place=1).step == StepCell("1st in the queue", "Your three agents are at work.")
    assert _row(job, place=1, reader_id=_HARTWIG).step == StepCell(
        "1st in the queue", "J. Okafor's three agents are at work."
    )


def test_sf02_the_tenants_and_the_machines_reason() -> None:
    assert _row(_job("queued", reason="tenant"), place=2).step == StepCell(
        "2nd in the queue", "This tenant's three agents are at work."
    )
    assert _row(_job("queued", reason="machine"), place=3).step == StepCell(
        "3rd in the queue", "Every agent place on this machine is taken."
    )


def test_sf02_a_job_that_waits_for_a_machine_at_zero_says_agents_are_off_there() -> None:
    off = replace(_LIMITS, machine_running=0)
    assert _row(_job("queued", reason="machine"), place=1, limits=off).step == StepCell(
        "1st in the queue", "Agents are switched off on this machine."
    )


def test_sf02_a_queued_job_without_a_reason_says_its_place_alone() -> None:
    assert _row(_job("queued"), place=1).step == StepCell("1st in the queue", None)
    assert _row(_job("queued", reason="its case was closed"), place=1).step.sub is None


# ---------------------------------------------------------------------------
# SF-03: an ended job
# ---------------------------------------------------------------------------


def _ended(state: str, steps: list, **values: object) -> StepCell:
    arguments: dict = {
        "state": state,
        "reason": None,
        "plan": _PLAN,
        "steps": steps,
        "started": True,
        "items": 0,
        "stopped_by": None,
    }
    arguments.update(values)
    return ended_cell(**arguments)


_WORKED_ALL = ("plan", "press", *(["work"] * 6), "compose")


def test_sf03_a_landed_job_counts_its_steps_over_its_items() -> None:
    assert _ended("landed", _marks(*_WORKED_ALL), items=5) == StepCell(
        "6 of 6 steps", "5 items to review on the case"
    )
    assert _ended("landed", _marks(*_WORKED_ALL), items=1).sub == "1 item to review on the case"


def test_sf03_a_job_that_landed_without_items_has_nothing_to_review() -> None:
    assert _ended("landed", _marks(*_WORKED_ALL)) == StepCell("6 of 6 steps", "nothing to review")


@pytest.mark.parametrize(
    ("limit", "short"), [("time", "time limit reached"), ("tokens", "token budget used up")]
)
def test_sf03_a_job_that_landed_at_a_limit_says_the_step_and_the_short_reason(
    limit: str, short: str
) -> None:
    steps = _marks("plan", "work", "work", "work", "work", "compose")
    stored = limit_reason_text(limit)  # type: ignore[arg-type]
    assert _ended("landed", steps, reason=stored, items=3) == StepCell(
        "Ended at step 4 of 6", f"{short} · 3 items to review"
    )
    assert _ended("landed", steps, reason=stored).sub == f"{short} · nothing to review"


def test_sf03_a_job_that_landed_at_a_limit_before_its_first_step() -> None:
    stored = limit_reason_text("tokens")
    assert _ended("landed", _marks("plan", "press", "compose"), reason=stored, items=2) == StepCell(
        "Ended before step 1 of 6", "token budget used up · 2 items to review"
    )


def test_sf03_a_stopped_job_says_the_step_and_who_stopped_it() -> None:
    steps = _marks("plan", "work", "work")
    assert _ended("stopped", steps, stopped_by="M. Hartwig") == StepCell(
        "Stopped at step 2 of 6", "by M. Hartwig"
    )
    assert _ended("stopped", steps).sub is None


def test_sf03_a_failed_and_an_interrupted_job_say_the_step_and_the_reason() -> None:
    steps = _marks("plan", "work", "work", "work")
    assert _ended("failed", steps, reason=STEP_FAILED_REASON) == StepCell(
        "Failed at step 3 of 6", "a step failed"
    )
    assert _ended("failed", steps, reason=CASE_CLOSED_REASON).sub == "its case was closed"
    assert _ended("interrupted", _marks("plan", "work"), reason=RESTARTED_REASON) == StepCell(
        "Interrupted at step 1 of 6", "the program restarted"
    )


@pytest.mark.parametrize("state", ["stopped", "failed", "interrupted"])
@pytest.mark.parametrize(
    ("kinds", "where"),
    [
        (("plan",), "while planning"),
        (("plan", "press"), "while reading the press"),
        (("plan", "work", "compose"), "while composing the proposals"),
    ],
)
def test_sf03_a_job_that_ended_outside_a_work_step_says_the_stage(
    state: str, kinds: tuple[str, ...], where: str
) -> None:
    assert _ended(state, _marks(*kinds)).lead == f"{STATE_WORDS[state]} {where}"


def test_sf03_a_job_that_never_started_ended_before_it_started() -> None:
    assert _ended("stopped", [], started=False, plan=None, stopped_by="J. Okafor") == StepCell(
        "Stopped before it started", "by J. Okafor"
    )
    assert _ended("failed", [], started=False, plan=None, reason=CASE_CLOSED_REASON) == StepCell(
        "Failed before it started", "its case was closed"
    )


def test_sf03_a_job_that_had_started_and_has_no_row_ended_while_planning() -> None:
    assert _ended("interrupted", [], plan=None, reason=RESTARTED_REASON) == StepCell(
        "Interrupted while planning", "the program restarted"
    )


def test_sf03_every_final_state_has_a_word_and_a_filter() -> None:
    assert tuple(STATE_WORDS) == JOB_STATES
    assert frozenset(ENDED_STATE_FILTERS) == ENDED_STATES


def test_sf03_items_to_review() -> None:
    assert [items_to_review(count) for count in (0, 1, 2, 12)] == [
        "nothing to review",
        "1 item to review",
        "2 items to review",
        "12 items to review",
    ]


# ---------------------------------------------------------------------------
# SF-04: since, and what stands beneath it
# ---------------------------------------------------------------------------


def test_sf04_since_is_the_clock_today_and_carries_its_day_before() -> None:
    assert clock_or_day(_ASKED, now=_NOW) == "14:06"
    assert clock_or_day(datetime(2026, 12, 27, 15, 20, tzinfo=UTC), now=_NOW) == "27 Dec 15:20"


def test_sf04_since_is_read_in_utc() -> None:
    berlin_evening = datetime(2026, 12, 28, 0, 30, tzinfo=UTC) - timedelta(hours=1)
    assert clock_or_day(berlin_evening, now=_NOW) == "27 Dec 23:30"


def test_sf04_a_job_at_work_says_the_minutes_since_it_was_asked() -> None:
    assert elapsed_text(_ASKED, now=_NOW) == "13 min"
    assert elapsed_text(_NOW, now=_NOW) == "0 min"
    assert elapsed_text(_NOW + timedelta(seconds=5), now=_NOW) == "0 min"
    assert elapsed_text(_NOW - timedelta(minutes=65), now=_NOW) == "1 h 05 min"
    assert _row(_job("running")).since_sub == "13 min"
    assert _row(_job("queued"), place=1).since_sub == "13 min"


def test_sf04_an_ended_job_says_when_it_ended() -> None:
    asked = datetime(2026, 12, 27, 15, 20, tzinfo=UTC)
    job = _job("landed", requested_at=asked, ended_at=asked + timedelta(minutes=21), plan=_PLAN)
    row = _row(job, _marks(*_WORKED_ALL))
    assert (row.since, row.since_sub) == ("27 Dec 15:20", "ended 15:41")
    assert ended_text(asked + timedelta(days=1), asked_at=asked) == "ended 28 Dec 15:20"


# ---------------------------------------------------------------------------
# SF-05: people, the case and who may stop
# ---------------------------------------------------------------------------


def test_sf05_a_row_names_its_requester_its_case_and_its_state() -> None:
    job = _job("running")
    row = _row(job)
    assert (row.job_id, row.state, row.state_word) == (job.id, "running", "Running")
    assert (row.requester, row.requester_is_reader) == ("J. Okafor", True)
    assert (row.case_id, row.case_number, row.case_title) == (_CASE, 42, "General meeting")
    assert _row(job, reader_id=_HARTWIG).requester_is_reader is False


def test_sf05_the_stopper_is_named_beneath_the_step() -> None:
    job = _job("stopped", stopped_by=_HARTWIG, plan=_PLAN)
    assert _row(job, _marks("plan", "work", "work")).step == StepCell(
        "Stopped at step 2 of 6", "by M. Hartwig"
    )


def test_sf05_a_landed_row_counts_the_items_it_is_given() -> None:
    job = _job("landed", plan=_PLAN)
    assert _row(job, _marks(*_WORKED_ALL), items=5).step.sub == "5 items to review on the case"


@pytest.mark.parametrize("state", ["queued", "running"])
def test_sf05_the_requester_and_an_owner_may_stop_a_job_at_work(state: str) -> None:
    job = _job(state)
    stranger = uuid4()
    assert _row(job, place=1).may_stop is True
    assert _row(job, place=1, reader_id=_HARTWIG, reader_is_owner=True).may_stop is True
    assert _row(job, place=1, reader_id=stranger).may_stop is False


@pytest.mark.parametrize("state", sorted(ENDED_STATES))
def test_sf05_nobody_stops_an_ended_job(state: str) -> None:
    row = _row(_job(state, plan=_PLAN), _marks("plan", "work"), reader_is_owner=True)
    assert row.may_stop is False


def test_sf05_a_row_without_its_case_or_its_names_says_nothing_of_them() -> None:
    row = _row(_job("running"), names={}, cases={})
    assert (row.requester, row.case_number, row.case_title) == (None, None, None)


# ---------------------------------------------------------------------------
# SF-06: what a person or a model wrote passes through as it stands
# ---------------------------------------------------------------------------


def test_sf06_an_ask_a_title_and_a_reason_are_not_rewritten() -> None:
    marked = '<script>alert(1)</script> see https://example.test/a?b=c & "more"'
    job = _job("running", ask=marked, plan=_PLAN)
    row = _row(job, _marks("plan", "work", open_last=True, title=marked))
    assert row.ask == marked
    assert row.step.sub == marked
    failed = _row(_job("failed", reason=marked, plan=_PLAN), _marks("plan", "work"))
    assert failed.step.sub == marked


# ---------------------------------------------------------------------------
# SF-07: a job is listed once; a case's badge
# ---------------------------------------------------------------------------


def test_sf07_jobs_that_stood_still_keep_their_groups_and_their_order() -> None:
    queued = [_job("queued"), _job("queued")]
    running = [_job("running"), _job("running")]
    ended = [_job("landed"), _job("failed")]
    assert settle_groups(queued, running, ended) == (queued, running)
    assert settle_groups([], [], []) == ([], [])


def test_sf07_a_job_that_started_between_two_reads_is_listed_as_running() -> None:
    waited = _job("queued")
    started = replace(waited, state="running")
    other = _job("queued")
    assert settle_groups([waited, other], [started], []) == ([other], [started])


def test_sf07_a_job_that_ended_between_two_reads_is_listed_as_ended() -> None:
    worked = _job("running")
    other = _job("running")
    landed = replace(worked, state="landed")
    assert settle_groups([], [worked, other], [landed]) == ([], [other])


def test_sf07_a_queued_job_that_was_stopped_between_two_reads_is_listed_as_ended() -> None:
    waited = _job("queued")
    stopped = replace(waited, state="stopped")
    assert settle_groups([waited], [], [stopped]) == ([], [])


def test_sf07_a_job_found_by_all_three_reads_is_listed_as_ended() -> None:
    job = _job("queued")
    assert settle_groups(
        [job], [replace(job, state="running")], [replace(job, state="failed")]
    ) == ([], [])


def test_sf07_a_cases_badge_has_four_digits_at_least() -> None:
    assert [case_badge(number) for number in (1, 42, 9999, 12345)] == [
        "CASE-0001",
        "CASE-0042",
        "CASE-9999",
        "CASE-12345",
    ]
    assert _row(_job("running")).case_badge == "CASE-0042"
    assert _row(_job("running"), cases={}).case_badge is None


# ---------------------------------------------------------------------------
# SF-08: the note of agents that are off
# ---------------------------------------------------------------------------

_MACHINE_AT_ZERO = replace(_LIMITS, machine_running=0)


def test_sf08_no_note_while_agents_are_on() -> None:
    assert off_note(tenant_on=True, limits=_LIMITS) is None
    assert off_note(tenant_on=True, limits=replace(_LIMITS, machine_running=1)) is None


def test_sf08_the_tenants_switch_gives_the_tenants_note() -> None:
    note = off_note(tenant_on=False, limits=_LIMITS)
    assert note == OffNote(scope="tenant", lead=AGENTS_OFF_FOR_TENANT_TEXT)
    assert AGENTS_OFF_FOR_TENANT_TEXT == "Agents are switched off for this tenant."


def test_sf08_a_machine_at_zero_gives_the_machines_note() -> None:
    note = off_note(tenant_on=True, limits=_MACHINE_AT_ZERO)
    assert note == OffNote(scope="machine", lead=AGENTS_OFF_ON_MACHINE_TEXT)
    assert AGENTS_OFF_ON_MACHINE_TEXT == "Agents are switched off on this machine."


def test_sf08_the_machine_is_named_before_the_tenants_switch() -> None:
    note = off_note(tenant_on=False, limits=_MACHINE_AT_ZERO)
    assert note is not None and note.scope == "machine"
