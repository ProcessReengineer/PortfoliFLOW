# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (c) 2025-2026 Sönke Pinkernelle

"""Regression: a decision ID the tree cites has a row in its register.

Docstrings, comments, templates, style sheets and tests cite the decisions
of a build by ID. An ID is only worth citing when a reader can look it up,
so each family of IDs has a register under ``docs/concepts/`` with one
table row per ID, and this guard reads both sides: every ID of a family
that any file of the tree cites starts a row of that family's register.

It fails when a prompt cites a new decision and does not file it
(``AGENTS.md``, "Working protocol" 8), and when a row is removed while its
citations stay. It does not judge what a row says.

A source read, not an import: the guard needs neither the application nor
a database. Files that are not UTF-8 text are skipped; the registers
themselves and this module are not read for citations.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parents[2]
_SCANNED = (
    "bot",
    "cli",
    "config",
    "core",
    "db",
    "docs",
    "modules",
    "prompts",
    "scripts",
    "services",
    "tests",
    "tools",
    "web",
)
#: ``docs/ux/atlas`` holds local screenshot runs that git ignores.
_SKIPPED_DIRECTORIES = frozenset({"__pycache__", "node_modules", "atlas"})

#: An ID is not the tail of a longer one: ``RD-D-3`` is not ``D-3``.
_NOT_INSIDE_A_WORD = r"(?<![A-Za-z0-9-])"

_AGENTS = "docs/concepts/agents-build-decisions.md"
_CASES = "docs/concepts/cases-build-decisions.md"
_HOSTING = "docs/concepts/hosting-readiness-decisions.md"
_READING_DESK = "docs/concepts/reading-desk-build-decisions.md"
_UX_A6 = "docs/concepts/ux-strand-a6-decisions.md"

#: Family of decision IDs → its pattern and the register that holds its rows.
_REGISTERS: dict[str, tuple[str, str]] = {
    # ``D-AG-<strand>-<n>``; the mockup's ``D-AG-M-n`` is another family, its
    # strand part being a letter, with rows of its own in the same register.
    "D-AG": (r"D-AG-\d+[a-z]?-\d+[a-z]?", _AGENTS),
    "D-AG-M": (r"D-AG-M-\d+[a-z]?", _AGENTS),
    "D-CS-B": (r"D-CS-B-\d+[a-z]?", _CASES),
    "D-CS-M": (r"D-CS-M-\d+[a-z]?", _CASES),
    "D-4a to D-5c": (r"D-[45][a-c]-\d+[a-z]?", _CASES),
    "D-HS": (r"D-HS-\d+[a-z]?-\d+[a-z]?", _HOSTING),
    "D-RD": (r"D-RD-\d+[a-z]?\d*-\d+[a-z]?", _READING_DESK),
    "D-A6": (r"D-A6-\d+[a-z]?", _UX_A6),
    "D-UX-A6": (r"D-UX-A6-\d+[a-z]?", _UX_A6),
    "Q-UX-S-A6": (r"Q-UX-S-A6-\d+[a-z]?", _UX_A6),
}


def _not_read_for_citations() -> frozenset[str]:
    registers = {register for _, register in _REGISTERS.values()}
    return frozenset(registers | {Path(__file__).relative_to(_ROOT).as_posix()})


def _tree_texts() -> dict[str, str]:
    """Every UTF-8 text file of the scanned tree, by its path from the root."""
    left_out = _not_read_for_citations()
    paths = [path for path in _ROOT.glob("*.md") if path.is_file()]
    for top in _SCANNED:
        paths.extend(path for path in (_ROOT / top).rglob("*") if path.is_file())
    texts: dict[str, str] = {}
    for path in sorted(paths):
        relative = path.relative_to(_ROOT)
        if _SKIPPED_DIRECTORIES.intersection(relative.parts):
            continue
        if relative.as_posix() in left_out:
            continue
        try:
            texts[relative.as_posix()] = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
    return texts


@pytest.fixture(scope="module")
def tree_texts() -> dict[str, str]:
    return _tree_texts()


def _cited(pattern: str, texts: dict[str, str]) -> dict[str, list[str]]:
    """ID → the files that cite it."""
    found: dict[str, list[str]] = {}
    expression = re.compile(_NOT_INSIDE_A_WORD + pattern)
    for relative, text in texts.items():
        for ident in sorted(set(expression.findall(text))):
            found.setdefault(ident, []).append(relative)
    return found


def _row_ids(pattern: str, register: str) -> list[str]:
    """The IDs of the family that start a table row of the register."""
    text = (_ROOT / register).read_text(encoding="utf-8")
    return re.findall(r"^\| (" + pattern + r") \|", text, flags=re.MULTILINE)


@pytest.mark.parametrize("family", sorted(_REGISTERS))
def test_every_cited_id_has_a_row(family: str, tree_texts: dict[str, str]) -> None:
    """Each ID of the family cited in the tree starts a row of its register."""
    pattern, register = _REGISTERS[family]
    rows = set(_row_ids(pattern, register))
    cited = _cited(pattern, tree_texts)
    assert cited, f"No file cites an ID of family {family}; its pattern has gone stale."
    missing = [
        f"{ident} (cited in {', '.join(files[:3])})"
        for ident, files in sorted(cited.items())
        if ident not in rows
    ]
    assert not missing, (
        f"{register} has no row for: "
        + "; ".join(missing)
        + ". A decision that is cited is filed: add a row that starts with "
        "the ID and says what was decided (AGENTS.md, Working protocol 8)."
    )


@pytest.mark.parametrize("family", sorted(_REGISTERS))
def test_an_id_has_one_row(family: str) -> None:
    """A register states each decision once."""
    pattern, register = _REGISTERS[family]
    rows = _row_ids(pattern, register)
    twice = sorted({ident for ident in rows if rows.count(ident) > 1})
    assert rows, f"{register} holds no row of family {family}."
    assert not twice, f"{register} has more than one row for: {', '.join(twice)}."
