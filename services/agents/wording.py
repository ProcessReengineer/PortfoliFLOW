# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (c) 2025-2026 Sönke Pinkernelle

"""The fixed texts of admission: the refusal and the three reasons.

ADR-0152 §4.4: a queued job "says why", and "the seventh start is refused
with a fixed text". The sentences are those of the approved surface mockup
(M-AG-1 r1, "Copy: AG-1"). A number in a sentence is read from the limit it
states and written as a word, never typed into the sentence (D-AG-1-22): a
changed limit changes the text with it.

Plain text for the caller to escape; no markup, no request, no database.
"""

from __future__ import annotations

from typing import Final

from services.agents.admission import AdmissionLimits, WaitReason

_WORDS: Final[tuple[str, ...]] = (
    "no",
    "one",
    "two",
    "three",
    "four",
    "five",
    "six",
    "seven",
    "eight",
    "nine",
    "ten",
    "eleven",
    "twelve",
)


def count_word(count: int) -> str:
    """Return a count as it stands in a sentence: a word up to twelve, digits beyond."""
    if 0 <= count < len(_WORDS):
        return _WORDS[count]
    return str(count)


def _agents_are(count: int) -> str:
    """Return "three agents are" — or "one agent is"."""
    if count == 1:
        return "one agent is"
    return f"{count_word(count)} agents are"


def refusal_text(limits: AdmissionLimits) -> str:
    """Return the text a start is refused with (ADR-0152 §4.4).

    Args:
        limits: The limits the start was judged by.

    Returns:
        The sentence shown in the start form's refusal slot.
    """
    held = limits.person_unfinished
    noun = "agent" if held == 1 else "agents"
    return (
        f"You have {count_word(held)} unfinished {noun}. Stop one, or wait until one "
        "has ended, then start this one."
    )


def wait_reason_text(
    reason: WaitReason,
    limits: AdmissionLimits,
    *,
    requester_name: str | None = None,
) -> str:
    """Return the sentence that says why a queued job waits.

    Args:
        reason: The job's waiting reason.
        limits: The limits the job is judged by.
        requester_name: The requester's display name when the reader is
            someone else; ``None`` when the reader is the requester.

    Returns:
        The sentence shown beside the place in the queue.
    """
    if reason == "person":
        at_work = _agents_are(limits.person_running)
        if requester_name is None:
            return f"Your {at_work} at work."
        return f"{requester_name}'s {at_work} at work."
    if reason == "tenant":
        return f"This tenant's {_agents_are(limits.tenant_running)} at work."
    return "Every agent place on this machine is taken."


__all__ = ["count_word", "refusal_text", "wait_reason_text"]
