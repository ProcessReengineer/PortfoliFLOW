# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (c) 2025-2026 Sönke Pinkernelle

"""What a reading yields to a case — a quote and a finding, by value (ADR-0141 §1, §6).

*Keep* on a live reading's page copies one item of the stored reading into a
case: a quote of the note becomes a ``reading_excerpt`` kept row, a finding
becomes a ``document`` row of the case's Figures. This module builds both
from the stored reading alone, addressed by the item's index in the stored
list — nothing a form posts beyond the index is used (D-RD-3-27). It is pure:
no database, no web import (``tests/regression/test_reading_desk_package_is_web_free.py``);
the route writes what it returns through ``web/case_keep.py``.

A removed reading yields nothing: its findings and its note are gone
(ADR-0140). Everything a reading holds is untrusted text; it is copied as
stored and never interpreted here.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from core.repositories import DocumentReadingDTO

#: A finding's confidence when the model did not find it.
_NOT_FOUND = "Not_Found"

#: The one finding type Keep does not offer: a list is not a figure (ADR-0141 §6).
_LIST_TYPE = "List"


def _text(value: object) -> str:
    """A stored text value, or ``""`` for anything that is not a string."""
    return value if isinstance(value, str) else ""


def _page(value: object) -> int | None:
    """A stored page number — an ``int`` that is not a ``bool`` — or ``None``."""
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def _in_range(items: list[Any], index: int) -> bool:
    return 0 <= index < len(items)


def keepable(finding: dict) -> bool:
    """Whether Keep is offered on a stored finding (ADR-0141 §6).

    A finding is kept when it was found — its confidence is not
    ``Not_Found`` and its value is not blank, the rule of the Reading Desk's
    findings table — it is not a ``List``, and it has a name: its label or,
    failing that, its key. A Figures row cannot be written without one.

    Args:
        finding: One stored finding.

    Returns:
        ``True`` when the finding can become a Figures row.
    """
    if _text(finding.get("confidence")) == _NOT_FOUND:
        return False
    if not _text(finding.get("value")).strip():
        return False
    if not (_text(finding.get("label")).strip() or _text(finding.get("key")).strip()):
        return False
    return _text(finding.get("type")) != _LIST_TYPE


def excerpt_payload(
    reading: DocumentReadingDTO, index: int, *, document_type_label: str
) -> dict[str, Any] | None:
    """The ``reading_excerpt`` payload of one quote of the reading's note (ADR-0141 §1).

    Exactly the seven keys of the contract: ``passage`` (the quote's text as
    stored, unchanged), ``page`` (an ``int`` or ``None``), ``filename``,
    ``document_date`` (ISO or ``None``), ``document_type``,
    ``document_type_label`` and ``reading_number``. No fund or manager name.

    Args:
        reading: The stored reading.
        index: The quote's position in the stored ``quotes`` list.
        document_type_label: The document type's label at this moment.

    Returns:
        The payload, or ``None`` when the reading is removed, the note holds
        no list of quotes, the index is out of range (a negative one too),
        the entry is not a dict or its text is blank.
    """
    if reading.is_removed or not isinstance(reading.note, dict):
        return None
    quotes = reading.note.get("quotes")
    if not isinstance(quotes, list) or not _in_range(quotes, index):
        return None
    quote = quotes[index]
    if not isinstance(quote, dict):
        return None
    passage = _text(quote.get("text"))
    if not passage.strip():
        return None
    return {
        "passage": passage,
        "page": _page(quote.get("page")),
        "filename": reading.filename,
        "document_date": (
            reading.document_date.isoformat() if reading.document_date is not None else None
        ),
        "document_type": reading.document_type,
        "document_type_label": document_type_label,
        "reading_number": reading.reading_number,
    }


@dataclass(frozen=True)
class KeptFinding:
    """A finding as a case's Figures row takes it (ADR-0141 §6).

    Attributes:
        label: The finding's label, its key when the label is blank.
        value_text: The stored value with its unit (D-RD-3-30), never the
            grouped display string.
        source_ref: ``{"reading_number", "filename", "page"}``.
    """

    label: str
    value_text: str
    source_ref: dict[str, Any]


def kept_finding(reading: DocumentReadingDTO, index: int) -> KeptFinding | None:
    """One finding of the reading as a Figures row takes it (ADR-0141 §6, D-RD-3-30).

    ``value_text`` is the stored value, stripped, a space and the unit; the
    unit is left out when it is empty or the value already ends with it —
    the Reading Desk's own rule. The finding's quote is not copied.

    Args:
        reading: The stored reading.
        index: The finding's position in the stored ``findings`` list.

    Returns:
        The figure's fields, or ``None`` when the reading is removed, the
        index is out of range (a negative one too), the entry is not a dict
        or the finding is not :func:`keepable`.
    """
    findings = reading.findings
    if reading.is_removed or not isinstance(findings, list) or not _in_range(findings, index):
        return None
    finding = findings[index]
    if not isinstance(finding, dict) or not keepable(finding):
        return None
    label = _text(finding.get("label")).strip() or _text(finding.get("key")).strip()
    value = _text(finding.get("value")).strip()
    unit = _text(finding.get("unit")).strip()
    value_text = f"{value} {unit}" if unit and not value.endswith(unit) else value
    return KeptFinding(
        label=label,
        value_text=value_text,
        source_ref={
            "reading_number": reading.reading_number,
            "filename": reading.filename,
            "page": _page(finding.get("page")),
        },
    )


__all__ = ["KeptFinding", "excerpt_payload", "keepable", "kept_finding"]
