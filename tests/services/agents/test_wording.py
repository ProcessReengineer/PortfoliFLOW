# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (c) 2025-2026 Sönke Pinkernelle

"""The fixed texts of admission and of a limit (ADR-0152 §4.4, §5.2; mockup M-AG-1 r1).

Each sentence is pinned with limits of the test's own, and once more with
the shipped limits, where the number is read and never written here.
"""

from __future__ import annotations

import pytest

from services.agents import limits as shipped
from services.agents.admission import WAIT_REASONS, AdmissionLimits
from services.agents.wording import (
    CASE_CLOSED_REASON,
    LIMIT_REASONS,
    RAN_PAST_TIME_LIMIT_REASON,
    REQUESTER_LEFT_REASON,
    RESTARTED_REASON,
    count_word,
    ended_at_limit_text,
    limit_reason_text,
    refusal_text,
    short_limit_reason,
    wait_reason_text,
)

_LIMITS = AdmissionLimits(
    person_running=3, person_unfinished=6, tenant_running=3, machine_running=3
)


def test_the_refusal_reads_as_the_mockup_fixed_it() -> None:
    """The sentence of the start form's refusal slot."""
    assert refusal_text(_LIMITS) == (
        "You have six unfinished agents. Stop one, or wait until one has ended, "
        "then start this one."
    )


def test_the_three_reasons_read_as_the_mockup_fixed_them() -> None:
    """The person's reason to the requester and to anyone else, the tenant's, the machine's."""
    assert wait_reason_text("person", _LIMITS) == "Your three agents are at work."
    assert (
        wait_reason_text("person", _LIMITS, requester_name="Ada Lovelace")
        == "Ada Lovelace's three agents are at work."
    )
    assert wait_reason_text("tenant", _LIMITS) == "This tenant's three agents are at work."
    assert wait_reason_text("machine", _LIMITS) == "Every agent place on this machine is taken."


def test_every_reason_has_a_sentence() -> None:
    """No reason of the vocabulary falls through to another's text."""
    texts = {wait_reason_text(reason, _LIMITS) for reason in WAIT_REASONS}
    assert len(texts) == len(WAIT_REASONS)


def test_a_changed_limit_changes_the_text() -> None:
    """The number is read from the limit the sentence states."""
    other = AdmissionLimits(
        person_running=2, person_unfinished=4, tenant_running=5, machine_running=1
    )
    assert refusal_text(other).startswith("You have four unfinished agents.")
    assert wait_reason_text("person", other) == "Your two agents are at work."
    assert wait_reason_text("tenant", other) == "This tenant's five agents are at work."


def test_a_limit_of_one_is_singular() -> None:
    """One agent is at work; one unfinished agent."""
    one = AdmissionLimits(
        person_running=1, person_unfinished=1, tenant_running=1, machine_running=1
    )
    assert refusal_text(one).startswith("You have one unfinished agent. ")
    assert wait_reason_text("person", one) == "Your one agent is at work."
    assert wait_reason_text("person", one, requester_name="Ada") == "Ada's one agent is at work."
    assert wait_reason_text("tenant", one) == "This tenant's one agent is at work."


@pytest.mark.parametrize(("count", "word"), [(0, "no"), (1, "one"), (12, "twelve"), (13, "13")])
def test_a_count_is_a_word_up_to_twelve(count: int, word: str) -> None:
    """Beyond twelve a count is written in digits."""
    assert count_word(count) == word


def test_the_shipped_limits_reach_the_text() -> None:
    """With the limits module's numbers, each as the word of its constant."""
    limits = AdmissionLimits.for_machine(tenant_running=4, machine_running=3)
    unfinished = count_word(shipped.MAX_UNFINISHED_JOBS_PER_PERSON)
    running = count_word(shipped.MAX_RUNNING_JOBS_PER_PERSON)
    assert refusal_text(limits).startswith(f"You have {unfinished} unfinished ")
    assert wait_reason_text("person", limits).startswith(f"Your {running} ")


def test_the_two_limit_reasons_read_as_the_mockup_fixed_them() -> None:
    """Each completes a sentence: no capital, no full stop."""
    assert LIMIT_REASONS == ("time", "tokens")
    assert limit_reason_text("time") == "its time limit was reached"
    assert limit_reason_text("tokens") == "its token budget was used up"


def test_the_package_of_a_job_at_a_limit_says_where_it_ended_and_why() -> None:
    """The sentence of ADR-0152 §5.2, step and plan length read from the call."""
    assert ended_at_limit_text(step=3, of=6, reason="time") == (
        "The agent ended at step 3 of 6: its time limit was reached."
    )
    assert ended_at_limit_text(step=1, of=2, reason="tokens") == (
        "The agent ended at step 1 of 2: its token budget was used up."
    )


def test_a_job_that_ended_before_its_first_work_step_says_step_nought() -> None:
    """The step is the last work step that ran; none ran when a limit fell in the press stage."""
    assert ended_at_limit_text(step=0, of=6, reason="time") == (
        "The agent ended at step 0 of 6: its time limit was reached."
    )


def test_the_reason_of_a_job_past_its_grace_period_completes_a_sentence() -> None:
    """ADR-0152 §5.2: no capital, no full stop, as the other reasons."""
    assert RAN_PAST_TIME_LIMIT_REASON == "it ran past its time limit"


def test_the_reasons_of_a_job_that_lost_its_case_or_its_requester_complete_a_sentence() -> None:
    """ADR-0152 §8.3, in the approved mockup's words."""
    assert CASE_CLOSED_REASON == "its case was closed"
    assert REQUESTER_LEFT_REASON == "its requester is no longer a member of this tenant"


def test_the_reason_of_a_job_a_restart_interrupted_completes_a_sentence() -> None:
    """ADR-0152 §8.5, in the approved mockup's words."""
    assert RESTARTED_REASON == "the program restarted"


def test_a_job_that_waits_for_a_machine_at_zero_is_told_agents_are_off_there() -> None:
    """No place is taken where there is none (the owner's ruling of 2027-01-01)."""
    off = AdmissionLimits(
        person_running=3, person_unfinished=6, tenant_running=3, machine_running=0
    )
    assert wait_reason_text("machine", off) == "Agents are switched off on this machine."
    assert wait_reason_text("person", off) == "Your three agents are at work."
    assert wait_reason_text("tenant", off) == "This tenant's three agents are at work."


def test_a_limit_has_a_short_reason_found_by_the_clause_a_job_stores() -> None:
    """The list names a limit in three words; the clause on record is the key."""
    assert short_limit_reason(limit_reason_text("time")) == "time limit reached"
    assert short_limit_reason(limit_reason_text("tokens")) == "token budget used up"
    assert {short_limit_reason(limit_reason_text(reason)) for reason in LIMIT_REASONS} == {
        "time limit reached",
        "token budget used up",
    }


def test_a_reason_that_is_no_limits_clause_has_no_short_form() -> None:
    for stored in (None, "", CASE_CLOSED_REASON, RESTARTED_REASON, "time limit reached"):
        assert short_limit_reason(stored) is None
