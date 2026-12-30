# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (c) 2025-2026 Sönke Pinkernelle

"""The note a press query leaves (ADR-0152 §2.2, §6.6)."""

from __future__ import annotations

from dataclasses import fields
from datetime import date

from services.agents.press import PressFound, PressItem, press_note

_ITEM = PressItem(
    title="Fund X calls its meeting",
    source="FT",
    published=date(2026, 12, 20),
    facts=("The meeting is on 14 January.", "The agenda holds a vote on the extension."),
)


def test_a_note_counts_the_items_and_lists_each_with_source_date_and_facts() -> None:
    undated = PressItem(title="Manager Y names a successor", source="ECB", published=None)
    assert press_note(PressFound(items=(_ITEM, undated))) == (
        "2 press items were found.\n"
        "1. Fund X calls its meeting — FT, 2026-12-20\n"
        "   - The meeting is on 14 January.\n"
        "   - The agenda holds a vote on the extension.\n"
        "2. Manager Y names a successor — ECB, undated"
    )


def test_a_query_that_found_nothing_says_so_in_one_line() -> None:
    assert press_note(PressFound()) == "No press item was found for this query."


def test_one_item_is_counted_in_the_singular() -> None:
    assert press_note(PressFound(items=(_ITEM,))).startswith("1 press item was found.\n1. ")


def test_items_left_out_are_counted_and_nothing_else_of_them_is_said() -> None:
    assert press_note(PressFound(items=(_ITEM,), left_out=1)).endswith(
        "\n1 more item was left out: its text addressed an AI."
    )
    assert press_note(PressFound(left_out=2)) == (
        "No press item was found for this query.\n"
        "2 more items were left out: their text addressed an AI."
    )


def test_a_title_a_source_and_a_fact_stay_on_one_line_each() -> None:
    item = PressItem(
        title="Fund X\ncalls  its meeting",
        source="F\tT",
        published=None,
        facts=("One.\nTwo.",),
    )
    assert press_note(PressFound(items=(item,))) == (
        "1 press item was found.\n1. Fund X calls its meeting — F T, undated\n   - One. Two."
    )


def test_an_item_has_no_field_for_an_address() -> None:
    """A source is a name (ADR-0152 §6.6): what is not on the item cannot reach a note."""
    assert {f.name for f in fields(PressItem)} == {"title", "source", "published", "facts"}
