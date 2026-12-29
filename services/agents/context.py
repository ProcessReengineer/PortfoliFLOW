# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (c) 2025-2026 Sönke Pinkernelle

"""What a call of a job reads, as bounded and fenced text (ADR-0152 §2).

The plan call reads the ask and the working file; a work step reads the ask,
the plan and the notes of the steps before it; the compose call reads the
ask, the file and the notes. This module holds what the three share: the
bounds, the note of a step as the calls see it, and the fences each part of
a call stands in.

The bound of the notes needs no second rule: a job has at most
``MAX_PRESS_QUERIES`` press notes and ``MAX_WORK_STEPS`` work notes
(:mod:`services.agents.limits`), and every note is clipped to
:data:`NOTE_MAX_CHARS` — by the runner before it stores one, and again here,
so the bound holds whatever a caller passes.

A fence marks where a part begins and ends; it does not make the part
trustworthy. A press note and the note of a step that read a reading rest
on content from outside (ADR-0152 §6.5), and the prompt of each call says
how such content is treated.

What a part cannot do is end its fence. Every part is made inert before it
is fenced (:func:`inert`): a run of three or more angle brackets is broken
by spaces, as the tool registry breaks its own delimiter in an untrusted
result (ADR-0022). No text inside a fence then reads as a marker, or as the
runner's own words behind one (finding 2b-F-1). The record keeps every text
as it was written; only what a call reads is made inert.

Standard library only: no database, no model client, no request.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Final, Literal

ASK_MAX_CHARS: Final = 4_000
"""The most characters of the ask one call reads. The record keeps the ask whole."""

NOTE_MAX_CHARS: Final = 6_000
"""The most characters one step's note has, stored and read."""

NoteKind = Literal["press", "work"]
"""The stages that leave a note for the stages after them."""

_CUT: Final = "… [cut]"

_ASK_OPEN: Final = "<<<ASK>>>"
_ASK_CLOSE: Final = "<<<END ASK>>>"
_FILE_OPEN: Final = "<<<WORKING FILE>>>"
_FILE_CLOSE: Final = "<<<END WORKING FILE>>>"
_NOTES_OPEN: Final = "<<<NOTES>>>"
_NOTES_CLOSE: Final = "<<<END NOTES>>>"

#: A run of three or more of one angle bracket: what a marker begins or ends with.
_BRACKET_RUN: Final = re.compile(r"<{3,}|>{3,}")

_NO_NOTES: Final = "(no notes yet)"
_EMPTY_NOTE: Final = "(nothing noted)"


@dataclass(frozen=True)
class StepNote:
    """The note of one press query or one work step, as later calls read it.

    Attributes:
        kind: ``press`` for a query the runner ran, ``work`` for a work step.
        title: The query as planned, or the work step's title.
        note: What the stage left behind.
    """

    kind: NoteKind
    title: str
    note: str


def _clip(text: str, limit: int) -> str:
    """Return ``text`` stripped and never longer than ``limit``, a cut marked at its end."""
    stripped = text.strip()
    if len(stripped) <= limit:
        return stripped
    keep = max(limit - len(_CUT), 0)
    return (stripped[:keep].rstrip() + _CUT)[:limit]


def inert(text: str) -> str:
    """Return ``text`` with every run of three or more angle brackets broken by spaces.

    A fence's markers begin with ``<<<`` and end with ``>>>``. A text that
    stands inside a fence carries neither after this, so it cannot close the
    fence. One or two brackets in a row are left as written.
    """
    return _BRACKET_RUN.sub(lambda run: " ".join(run.group()), text)


def clip_ask(ask: str) -> str:
    """Return the ask as a call reads it: stripped, at most :data:`ASK_MAX_CHARS`."""
    return _clip(ask, ASK_MAX_CHARS)


def clip_note(note: str) -> str:
    """Return a note as it is stored and read: stripped, at most :data:`NOTE_MAX_CHARS`."""
    return _clip(note, NOTE_MAX_CHARS)


def ask_block(ask: str) -> str:
    """Return the ask in its fence, under its heading."""
    return f"The PM's ask:\n{_ASK_OPEN}\n{clip_ask(inert(ask))}\n{_ASK_CLOSE}"


def file_block(file_text: str) -> str:
    """Return the working file in its fence, under its heading.

    Args:
        file_text: The working file as text
            (``services.cases.file_text.render_case_file_text``), which is
            bounded where it is composed.
    """
    return (
        "The working file of the case, as the PM sees it now:\n"
        f"{_FILE_OPEN}\n{inert(file_text)}\n{_FILE_CLOSE}"
    )


def notes_block(notes: Sequence[StepNote]) -> str:
    """Return the notes in their fence, oldest first, under their heading.

    A press note is headed by its query, a work note by its number among the
    work steps and its title. Each note is clipped to
    :data:`NOTE_MAX_CHARS`; an empty one says so.

    Args:
        notes: The notes of the stages that have ended, in the order they ran.
    """
    parts: list[str] = []
    work_position = 0
    for note in notes:
        if note.kind == "work":
            work_position += 1
            heading = f"Step {work_position} — {inert(note.title)}"
        else:
            heading = f"Press — {inert(note.title)}"
        parts.append(f"{heading}\n{clip_note(inert(note.note)) or _EMPTY_NOTE}")
    body = "\n\n".join(parts) if parts else _NO_NOTES
    return f"The notes so far, oldest first:\n{_NOTES_OPEN}\n{body}\n{_NOTES_CLOSE}"


__all__ = [
    "ASK_MAX_CHARS",
    "NOTE_MAX_CHARS",
    "NoteKind",
    "StepNote",
    "ask_block",
    "clip_ask",
    "clip_note",
    "file_block",
    "inert",
    "notes_block",
]
