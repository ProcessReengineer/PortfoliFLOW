# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (c) 2025-2026 Sönke Pinkernelle

"""What one model call consumed (ADR-0152 §5.3).

"The core asks the endpoint for the usage of each call and the runner adds
it up per step and per job. A call that reports none is counted by an
estimate from its text, and the record marks the figure as estimated."

Three pure functions and one value: :func:`usage_from_report` reads what an
endpoint reports, :func:`estimate_usage` counts a call that reported
nothing, :func:`add_usage` adds calls up. Tokens only — an endpoint's cost
field is not read (ADR-0152 §5.4 leaves an amount of money to a follow-up).

The reading is total: a report that is absent or malformed yields ``None``
and never raises, so reading usage cannot end a turn.

Standard library only, and no import of the application: the core reads the
module on its call paths and the agents' runner reads it for its sums.
"""

from __future__ import annotations

import json
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any, Final

#: The estimate's one number: how many characters of a call's text count as
#: one token. A rule of thumb for a call whose endpoint reported no usage —
#: it knows nothing of a model's tokeniser or of tokens a model spent
#: thinking, which is why such a figure is marked as estimated.
ESTIMATE_CHARS_PER_TOKEN: Final = 4


@dataclass(frozen=True, slots=True)
class CallUsage:
    """The tokens of one model call, or of several added up.

    Attributes:
        prompt_tokens: The tokens the endpoint read.
        completion_tokens: The tokens the model wrote, the ones it spent
            reasoning included, as the endpoint counts them.
        estimated: ``True`` when the figure, or a part of it, is an estimate
            from the call's text and not the endpoint's report.
    """

    prompt_tokens: int
    completion_tokens: int
    estimated: bool = False

    @property
    def total_tokens(self) -> int:
        """Return prompt and completion tokens together."""
        return self.prompt_tokens + self.completion_tokens

    def to_record(self) -> dict[str, int]:
        """Return the figure as a record stores it; ``estimated`` is kept beside it."""
        return {
            "prompt_tokens": self.prompt_tokens,
            "completion_tokens": self.completion_tokens,
            "total_tokens": self.total_tokens,
        }


def _field(report: object, name: str) -> object:
    """Return one field of a report that is a mapping or an SDK object."""
    if isinstance(report, Mapping):
        return report.get(name)
    return getattr(report, name, None)


def _count(value: object) -> int | None:
    """Return ``value`` if it is a count of tokens, else ``None``."""
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        return None
    return value


def usage_from_report(report: object) -> CallUsage | None:
    """Read the usage an endpoint reported for one call.

    Args:
        report: The ``usage`` of a response or of a stream chunk — the SDK's
            object or a mapping — or ``None`` when there was none.

    Returns:
        The figure, or ``None`` when the report is absent or does not carry
        both ``prompt_tokens`` and ``completion_tokens`` as counts. Never
        raises.
    """
    if report is None:
        return None
    try:
        prompt = _count(_field(report, "prompt_tokens"))
        completion = _count(_field(report, "completion_tokens"))
    except Exception:  # noqa: BLE001 — a foreign object's attribute access may raise anything
        return None
    if prompt is None or completion is None:
        return None
    return CallUsage(prompt_tokens=prompt, completion_tokens=completion)


def _as_text(value: object) -> str:
    """Return a part of a call as the text an estimate counts."""
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    try:
        return json.dumps(value, ensure_ascii=False, default=str)
    except (TypeError, ValueError):
        return str(value)


def estimate_tokens(text: str) -> int:
    """Return the estimated tokens of ``text``: its length by the rule, rounded up."""
    return -(-len(text) // ESTIMATE_CHARS_PER_TOKEN)


def estimate_usage(*, prompt: Iterable[Any], completion: Iterable[Any]) -> CallUsage:
    """Count a call that reported no usage, from its text.

    Args:
        prompt: What the call sent — the messages and the tools it offered.
            A string counts as written, anything else as its JSON.
        completion: What came back — the answer's text and its tool calls.

    Returns:
        The estimate, marked ``estimated``.
    """
    return CallUsage(
        prompt_tokens=sum(estimate_tokens(_as_text(part)) for part in prompt),
        completion_tokens=sum(estimate_tokens(_as_text(part)) for part in completion),
        estimated=True,
    )


def add_usage(usages: Iterable[CallUsage]) -> CallUsage:
    """Add calls up — per step, per job.

    Returns:
        The sum; ``estimated`` as soon as one part is. No call at all is
        zero tokens, not estimated.
    """
    prompt = completion = 0
    estimated = False
    for usage in usages:
        prompt += usage.prompt_tokens
        completion += usage.completion_tokens
        estimated = estimated or usage.estimated
    return CallUsage(prompt_tokens=prompt, completion_tokens=completion, estimated=estimated)


__all__ = [
    "ESTIMATE_CHARS_PER_TOKEN",
    "CallUsage",
    "add_usage",
    "estimate_tokens",
    "estimate_usage",
    "usage_from_report",
]
