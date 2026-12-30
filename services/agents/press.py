# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (c) 2025-2026 Sönke Pinkernelle

"""What the press stage leaves behind: the note of one query (ADR-0152 §2.2).

The runner runs each planned query through the web research service and
stores what came back as the note of that step. This module is the note's
text and nothing else: it takes what was found as plain values and reads
no feed, no database and no model.

* **A source is a name, never an address.** An item is cited by the name
  its feed carries on the allowlist and by its date (ADR-0152 §6.6); the
  address it was fetched from is not part of :class:`PressItem`, so no note
  can carry one.
* **An item the Fetcher flagged is left out.** An article whose text
  addressed an AI gives the note no title and no fact; the note says how
  many were left out.

The note is text a model reads: the work steps and the compose call are
handed it among the notes so far (:func:`services.agents.context.notes_block`).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Final

PRESS_ARTICLES_PER_QUERY: Final = 5
"""How many articles one press query may fetch after the feed filter."""

_UNDATED: Final = "undated"


@dataclass(frozen=True)
class PressItem:
    """One article the press stage read.

    Attributes:
        title: The article's title.
        source: The name of its feed on the allowlist.
        published: The day it was published, when the article says so.
        facts: The facts the Fetcher extracted, in its order.
    """

    title: str
    source: str
    published: date | None
    facts: tuple[str, ...] = ()


@dataclass(frozen=True)
class PressFound:
    """What one press query brought back.

    Attributes:
        items: The articles read, in the order the feed filter ranked them.
        left_out: How many more were read and left out because the Fetcher
            flagged their text as addressed to an AI.
    """

    items: tuple[PressItem, ...] = ()
    left_out: int = 0


def _one_line(text: str) -> str:
    """Return ``text`` on one line, runs of white space collapsed."""
    return " ".join(text.split())


def _found_line(count: int) -> str:
    if count == 0:
        return "No press item was found for this query."
    if count == 1:
        return "1 press item was found."
    return f"{count} press items were found."


def _left_out_line(count: int) -> str:
    if count == 1:
        return "1 more item was left out: its text addressed an AI."
    return f"{count} more items were left out: their text addressed an AI."


def press_note(found: PressFound) -> str:
    """Return the note of one press query.

    Args:
        found: What the query brought back.

    Returns:
        How many items were found, then each with its title, source and
        date and its facts beneath it, then how many were left out. Plain
        text without an address.
    """
    lines = [_found_line(len(found.items))]
    for number, item in enumerate(found.items, start=1):
        day = item.published.isoformat() if item.published is not None else _UNDATED
        lines.append(f"{number}. {_one_line(item.title)} — {_one_line(item.source)}, {day}")
        lines.extend(f"   - {_one_line(fact)}" for fact in item.facts)
    if found.left_out > 0:
        lines.append(_left_out_line(found.left_out))
    return "\n".join(lines)


__all__ = ["PRESS_ARTICLES_PER_QUERY", "PressFound", "PressItem", "press_note"]
