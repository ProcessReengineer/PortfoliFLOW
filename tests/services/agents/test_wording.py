# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (c) 2025-2026 Sönke Pinkernelle

"""The fixed texts of admission (ADR-0152 §4.4; mockup M-AG-1 r1, "Copy: AG-1").

Each sentence is pinned with limits of the test's own, and once more with
the shipped limits, where the number is read and never written here.
"""

from __future__ import annotations

import pytest

from services.agents import limits as shipped
from services.agents.admission import WAIT_REASONS, AdmissionLimits
from services.agents.wording import count_word, refusal_text, wait_reason_text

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
