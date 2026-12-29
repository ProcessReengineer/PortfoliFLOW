# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (c) 2025-2026 Sönke Pinkernelle

"""What a call of a job reads: the bounds and the fences (ADR-0152 §2).

Every bound is read from its constant; no number is written here a second
time. No database, no network.
"""

from __future__ import annotations

from services.agents.context import (
    ASK_MAX_CHARS,
    NOTE_MAX_CHARS,
    StepNote,
    ask_block,
    clip_ask,
    clip_note,
    file_block,
    notes_block,
)
from services.agents.limits import MAX_PRESS_QUERIES, MAX_WORK_STEPS


def test_a_short_text_is_stripped_and_kept() -> None:
    """Within its bound a text loses its outer white space and nothing else."""
    assert clip_ask("  Prepare the meeting.\n") == "Prepare the meeting."
    assert clip_note("\nNAV 12.4 EUR m\nas of 2026-09-30  ") == "NAV 12.4 EUR m\nas of 2026-09-30"


def test_a_long_text_is_cut_to_its_bound_and_says_so() -> None:
    """Past its bound a text ends in the cut mark and is never longer than the bound."""
    ask = clip_ask("a" * (ASK_MAX_CHARS + 500))
    note = clip_note("n" * (NOTE_MAX_CHARS + 500))
    assert len(ask) == ASK_MAX_CHARS
    assert len(note) == NOTE_MAX_CHARS
    assert ask.endswith("… [cut]")
    assert note.endswith("… [cut]")


def test_a_text_at_its_bound_is_not_cut() -> None:
    """The bound itself is allowed."""
    assert clip_note("n" * NOTE_MAX_CHARS) == "n" * NOTE_MAX_CHARS


def test_the_ask_and_the_file_stand_in_their_fences() -> None:
    """Each part is headed and fenced, and the file is passed as given."""
    assert ask_block(" Prepare the meeting. ") == (
        "The PM's ask:\n<<<ASK>>>\nPrepare the meeting.\n<<<END ASK>>>"
    )
    assert file_block("The question\n  What do we vote?") == (
        "The working file of the case, as the PM sees it now:\n"
        "<<<WORKING FILE>>>\nThe question\n  What do we vote?\n<<<END WORKING FILE>>>"
    )


def test_notes_are_headed_by_query_and_by_step_number() -> None:
    """A press note carries its query, a work note its number among the work steps."""
    block = notes_block(
        [
            StepNote(kind="press", title="Fund X general meeting", note="Two items."),
            StepNote(kind="press", title="Manager Y", note=""),
            StepNote(kind="work", title="Gather the figures", note="NAV 12.4 EUR m."),
            StepNote(kind="work", title="Read the reports", note="R-0012 says so."),
        ]
    )
    assert block == (
        "The notes so far, oldest first:\n"
        "<<<NOTES>>>\n"
        "Press — Fund X general meeting\nTwo items.\n\n"
        "Press — Manager Y\n(nothing noted)\n\n"
        "Step 1 — Gather the figures\nNAV 12.4 EUR m.\n\n"
        "Step 2 — Read the reports\nR-0012 says so.\n"
        "<<<END NOTES>>>"
    )


def test_no_notes_reads_as_such() -> None:
    """Before the first stage has ended the fence says that it is empty."""
    assert notes_block([]) == (
        "The notes so far, oldest first:\n<<<NOTES>>>\n(no notes yet)\n<<<END NOTES>>>"
    )


def test_the_notes_of_a_whole_job_are_bounded_by_the_limits() -> None:
    """The most notes a job has, each past its bound, stay within count times bound."""
    oversized = "x" * (NOTE_MAX_CHARS * 2)
    notes = [StepNote(kind="press", title="q", note=oversized)] * MAX_PRESS_QUERIES
    notes += [StepNote(kind="work", title="t", note=oversized)] * MAX_WORK_STEPS
    block = notes_block(notes)
    assert block.count("… [cut]") == len(notes)
    overhead_per_note = len("Step 9 — t\n") + len("\n\n")
    fence = len(notes_block([])) - len("(no notes yet)")
    assert len(block) <= len(notes) * (NOTE_MAX_CHARS + overhead_per_note) + fence
