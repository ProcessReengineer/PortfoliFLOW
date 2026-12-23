# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (c) 2025-2026 Sönke Pinkernelle

"""Defensive JSON parser for LLM extraction responses.

The LLM is asked to return ```json ... ``` but real-world responses sometimes
include prose preamble (e.g. tool-leak artefacts) or drop the language hint.
We try three strategies in order; if all fail, raise :class:`JsonParseError`.

Tier usage is logged at WARNING level so we can monitor how often the
fallbacks are needed in practice.

The fences are found by a linear scan for the marker, not by a pattern that
captures up to the closing fence (#098, H-3). Such a pattern runs in
quadratic time on an opening fence that is followed by a long run of
whitespace and never closed — a model that emits line breaks until its
token budget ends — and it holds the interpreter lock while it does, which
stalls every request of the process.
"""

from __future__ import annotations

import json
import logging
import re
from typing import Any

logger = logging.getLogger(__name__)

_FENCE = "```"
# The opening fence with its language hint, in any case. A literal with no
# quantifier: searching for it is linear.
_JSON_FENCE_OPEN_RE = re.compile(r"```json", re.IGNORECASE)


class JsonParseError(Exception):
    """Raised when no JSON object can be extracted from the response.

    Deliberately not a ``PortfoliFlowError`` (ADR-0151 §2): the message quotes
    the model's response, and ``web/errors.py`` would show that text to the
    person wherever this exception reached it. Callers catch it and write a
    message of their own.
    """


def _fenced_json(raw: str) -> str | None:
    """Return what the first ```json fence holds, or ``None`` without a closed one.

    The block ends at the first fence marker after the opening one. An
    opening fence that is never closed holds nothing, and neither does any
    later one: a later opening fence would itself close the first.
    """
    opening = _JSON_FENCE_OPEN_RE.search(raw)
    if opening is None:
        return None
    closing = raw.find(_FENCE, opening.end())
    if closing == -1:
        return None
    return raw[opening.end() : closing]


def _fenced_any(raw: str) -> str | None:
    """Return what the first fence of any kind holds, or ``None`` without a closed one."""
    opening = raw.find(_FENCE)
    if opening == -1:
        return None
    start = opening + len(_FENCE)
    closing = raw.find(_FENCE, start)
    if closing == -1:
        return None
    return raw[start:closing]


def parse_extraction_response(raw: str) -> dict[str, Any]:
    """Parse an LLM extraction response to a dict.

    Tier 1: ```json ... ``` fenced block (the happy path).
    Tier 2: any ``` ... ``` fenced block, parsed as JSON.
    Tier 3: first ``{`` to last ``}`` in the whole response.

    Args:
        raw: The raw LLM response text.

    Returns:
        The parsed JSON object as a dict.

    Raises:
        JsonParseError: If none of the three tiers yields a valid JSON object.
    """
    # Tier 1
    block = _fenced_json(raw)
    if block is not None:
        try:
            return json.loads(block.strip())
        except json.JSONDecodeError as exc:
            logger.warning("parse_extraction_response: Tier 1 matched but JSON invalid: %s", exc)

    # Tier 2
    block = _fenced_any(raw)
    if block is not None:
        try:
            result = json.loads(block.strip())
            logger.warning("parse_extraction_response: used Tier 2 (any-fence).")
            return result
        except json.JSONDecodeError:
            pass

    # Tier 3
    first = raw.find("{")
    last = raw.rfind("}")
    if first != -1 and last != -1 and last > first:
        candidate = raw[first : last + 1]
        try:
            result = json.loads(candidate)
            logger.warning("parse_extraction_response: used Tier 3 (brace-to-brace).")
            return result
        except json.JSONDecodeError:
            pass

    raise JsonParseError(
        "Could not extract a JSON object from the LLM response. "
        f"Response preview (first 200 chars): {raw[:200]!r}"
    )
