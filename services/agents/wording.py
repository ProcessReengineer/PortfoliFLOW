# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (c) 2025-2026 Sönke Pinkernelle

"""The fixed texts of admission, of a job that reached a limit and of one that failed.

The texts of the Section that lists the jobs are in
:mod:`services.agents.surface`; it reads the sentences and the reasons here.

ADR-0152 §4.4: a queued job "says why", and "the seventh start is refused
with a fixed text". The sentences are those of the approved surface mockup
(M-AG-1 r1, "Copy: AG-1"). A number in a sentence is read from the limit it
states and written as a word, never typed into the sentence (D-AG-1-22): a
changed limit changes the text with it.

ADR-0152 §5.2: a job that reaches a limit hands in what it has, and its
package "says at which step the job ended and why". The sentence and its two
reasons are the mockup's as well. A reason completes a sentence, so it is
stored as it stands here and the surface prints it without rewriting.

ADR-0152 §7 and §12: a start is refused before admission while agents are
switched off, for a case that is not open or waiting, and without an ask.
The two sentences for agents that are switched off are the mockup's (the
Section's notes "Off for the tenant" and "Off on the machine"). The mockup
renders no gesture where the other two apply, so it has no sentence for
them; theirs restate ADR-0152 §7.1 and §7.2.

Plain text for the caller to escape; no markup, no request, no database.
"""

from __future__ import annotations

from typing import Final, Literal

from services.agents.admission import AdmissionLimits, WaitReason

LimitReason = Literal["time", "tokens"]
"""The limits at which a job hands in what it has (ADR-0152 §5.2)."""

LIMIT_REASONS: Final[tuple[LimitReason, ...]] = ("time", "tokens")
"""Every limit reason, the time limit first."""

AGENTS_OFF_FOR_TENANT_TEXT: Final = "Agents are switched off for this tenant."
"""What a start is refused with while the tenant's switch is off (ADR-0152 §12)."""

AGENTS_OFF_ON_MACHINE_TEXT: Final = "Agents are switched off on this machine."
"""What a start is refused with while the machine's limit is 0 (ADR-0152 §4.2)."""

ASK_MISSING_TEXT: Final = "Say what the agent should work on."
"""What a start without an ask is refused with (ADR-0152 §7.2)."""

CASE_NOT_OPEN_TEXT: Final = "An agent needs a case that is open or waiting."
"""What a start on a closed or unknown case is refused with (ADR-0152 §7.1)."""

STEP_FAILED_REASON: Final = "a step failed"
"""Why a job failed when one of its stages could not do its work (ADR-0152
§8.3). Stored as it stands: it completes a sentence on the surface."""

RAN_PAST_TIME_LIMIT_REASON: Final = "it ran past its time limit"
"""Why a job failed that still ran when the grace period after its time
limit had passed (ADR-0152 §5.2). Stored as it stands, like the others."""

CASE_CLOSED_REASON: Final = "its case was closed"
"""Why a job failed whose case was closed while it waited or worked (ADR-0152
§8.3). Only the job's own record says so: a closed case gets no line."""

REQUESTER_LEFT_REASON: Final = "its requester is no longer a member of this tenant"
"""Why a job failed whose requester is no longer an active member of the
tenant (ADR-0152 §8.3)."""

RESTARTED_REASON: Final = "the program restarted"
"""Why a job was interrupted: the process it ran in ended under it (ADR-0152
§8.5). Written by the next start-up. Stored as it stands, like the others."""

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
        The sentence shown beside the place in the queue. A job that waits
        for the machine while the machine's number is zero is told that
        agents are switched off there: no place is taken, there is none.
    """
    if reason == "person":
        at_work = _agents_are(limits.person_running)
        if requester_name is None:
            return f"Your {at_work} at work."
        return f"{requester_name}'s {at_work} at work."
    if reason == "tenant":
        return f"This tenant's {_agents_are(limits.tenant_running)} at work."
    if limits.machine_running == 0:
        return AGENTS_OFF_ON_MACHINE_TEXT
    return "Every agent place on this machine is taken."


def limit_reason_text(reason: LimitReason) -> str:
    """Return why a job ended at a limit, as the end of a sentence.

    This is the text a job that landed at a limit stores as its reason.

    Args:
        reason: The limit the job reached.

    Returns:
        The reason, without a capital and without a full stop.
    """
    if reason == "time":
        return "its time limit was reached"
    return "its token budget was used up"


_SHORT_LIMIT_REASONS: Final[dict[LimitReason, str]] = {
    "time": "time limit reached",
    "tokens": "token budget used up",
}


def short_limit_reason(stored: str | None) -> str | None:
    """Return the short form of a limit reason, for a line with little room.

    A job that landed at a limit stores the clause of
    :func:`limit_reason_text`; a list names the same limit in three words.
    The short form is found by that stored clause, so the two cannot name
    different limits.

    Args:
        stored: The reason a landed job holds, or ``None``.

    Returns:
        "time limit reached" or "token budget used up"; ``None`` for no
        reason and for a text that is not a limit's clause.
    """
    for reason in LIMIT_REASONS:
        if stored == limit_reason_text(reason):
            return _SHORT_LIMIT_REASONS[reason]
    return None


def ended_at_limit_text(*, step: int, of: int, reason: LimitReason) -> str:
    """Return the sentence of a package whose job ended at a limit (ADR-0152 §5.2).

    Args:
        step: The work step the job ended at.
        of: The work steps its plan holds.
        reason: The limit it reached.

    Returns:
        The sentence the package's review block shows and the compose call
        is told.
    """
    return f"The agent ended at step {step} of {of}: {limit_reason_text(reason)}."


__all__ = [
    "AGENTS_OFF_FOR_TENANT_TEXT",
    "AGENTS_OFF_ON_MACHINE_TEXT",
    "ASK_MISSING_TEXT",
    "CASE_CLOSED_REASON",
    "CASE_NOT_OPEN_TEXT",
    "LIMIT_REASONS",
    "RAN_PAST_TIME_LIMIT_REASON",
    "REQUESTER_LEFT_REASON",
    "RESTARTED_REASON",
    "STEP_FAILED_REASON",
    "LimitReason",
    "count_word",
    "ended_at_limit_text",
    "limit_reason_text",
    "refusal_text",
    "short_limit_reason",
    "wait_reason_text",
]
