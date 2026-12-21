# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (c) 2025-2026 Sönke Pinkernelle

"""What a reading yields to a case — ``services.reading_desk.keep`` (ADR-0141 §1, §6).

Pure: no database. The readings are DTOs built here.

Coverage
--------
* KB-01: ``excerpt_payload`` — exactly the seven keys, the passage as stored,
  the page only as an ``int``, the date ISO or ``None``, the label passed in;
  ``None`` for an item it cannot address.
* KB-02: ``kept_finding`` — the stored value with its unit (D-RD-3-30), the
  label or the key, the reference; ``None`` for what Keep does not offer.
  ``keepable`` agrees with it finding by finding.
* KB-03: a removed reading yields nothing from either builder.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import date, datetime, timezone
from typing import Any
from uuid import uuid4

from core.repositories import DocumentReadingDTO
from services.reading_desk import KeptFinding, excerpt_payload, keepable, kept_finding

_T0 = datetime(2026, 11, 20, 9, 15, tzinfo=timezone.utc)

_PASSAGE = "  We expect to call a further 8–10% of commitments before the end of Q1 2027.\n"


def _finding(**overrides: Any) -> dict[str, Any]:
    finding: dict[str, Any] = {
        "key": "nav",
        "label": "NAV",
        "value": "41236000",
        "type": "Number",
        "unit": "EUR",
        "page": 7,
        "source": "Capital account",
        "quote": "Capital account balance EUR 41,236,000",
        "confidence": "High",
        "origin": "profile",
    }
    finding.update(overrides)
    return finding


def _reading(**overrides: Any) -> DocumentReadingDTO:
    reading = DocumentReadingDTO(
        id=uuid4(),
        tenant_id=uuid4(),
        reading_number=47,
        filename="Nordlicht_II_Q3_2026_Quarterly_Report.pdf",
        sha256="a" * 64,
        size_bytes=123_456,
        page_count=24,
        read_at=_T0,
        read_by=uuid4(),
        origin="upload",
        case_attachment_id=None,
        document_type="quarterly_report",
        profile_version=1,
        language="en",
        fund_name_read="Nordlicht Infrastructure II",
        manager_name_read="Nordlicht Capital",
        document_date=date(2026, 9, 30),
        period_label="Q3 2026",
        currency="EUR",
        investment_id=None,
        manager_name=None,
        assigned_by=None,
        assigned_at=None,
        findings=[_finding()],
        note={"quotes": [{"text": _PASSAGE, "page": 4}]},
        model="vendor/model-a",
        prompt_version="0f1e2d3c",
        adhoc_keywords=[],
        trust="untrusted",
        search_text="Nordlicht",
        removed_at=None,
        removed_by=None,
        removal_reason=None,
        purge_id=None,
    )
    return replace(reading, **overrides)


def test_kb01_excerpt_payload_is_the_seven_key_contract() -> None:
    """KB-01 (ADR-0141 §1): seven keys, the passage unchanged, no fund or manager name."""
    reading = _reading(
        note={
            "quotes": [
                {"text": _PASSAGE, "page": 4},
                {"text": "No page.", "page": "4"},
                {"text": "A bool page.", "page": True},
                {"text": "Missing page."},
                {"text": "   "},
                "not a dict",
            ]
        }
    )

    payload = excerpt_payload(reading, 0, document_type_label="Quarterly report")
    assert payload == {
        "passage": _PASSAGE,
        "page": 4,
        "filename": "Nordlicht_II_Q3_2026_Quarterly_Report.pdf",
        "document_date": "2026-09-30",
        "document_type": "quarterly_report",
        "document_type_label": "Quarterly report",
        "reading_number": 47,
    }
    assert payload is not None
    assert "Nordlicht Infrastructure II" not in payload.values()
    assert "Nordlicht Capital" not in payload.values()
    for index in (1, 2, 3):
        other = excerpt_payload(reading, index, document_type_label="Quarterly report")
        assert other is not None and other["page"] is None, index
    # The label passed in comes back by value.
    renamed = excerpt_payload(reading, 0, document_type_label="Quarterly letter")
    assert renamed is not None and renamed["document_type_label"] == "Quarterly letter"
    undated = excerpt_payload(
        replace(reading, document_date=None), 0, document_type_label="Quarterly report"
    )
    assert undated is not None and undated["document_date"] is None

    for index in (4, 5, 6, -1):  # blank text, not a dict, past the end, negative
        assert excerpt_payload(reading, index, document_type_label="x") is None, index
    for note in (None, {}, {"quotes": "not a list"}, {"highlights": ["One."]}):
        assert excerpt_payload(_reading(note=note), 0, document_type_label="x") is None, note


def test_kb02_kept_finding_is_the_stored_value_with_its_unit() -> None:
    """KB-02 (ADR-0141 §6, D-RD-3-30): the stored value and unit, the reference; lists refused."""
    findings = [
        _finding(),
        _finding(key="vintage", label="Vintage", value="2019", unit="", type="Number", page=None),
        _finding(key="irr", label="IRR", value="9.4%", unit="%", type="Percentage", page=3),
        _finding(key="tvpi", label="", value="1.25", unit="x", type="Number", page="9"),
        _finding(key="persons", label="Key persons", value="A\nB", unit="", type="List"),
        _finding(key="dpi", label="DPI", value="0.4", confidence="Not_Found"),
        _finding(key="exits", label="Exits", value="   ", type="Text"),
        _finding(key="close", label="Final close", value="2020-03-31", unit="", type="Date"),
        _finding(key="", label="  ", value="7", unit="", type="Number"),
    ]
    reading = _reading(findings=findings)

    assert kept_finding(reading, 0) == KeptFinding(
        label="NAV",
        value_text="41236000 EUR",
        source_ref={
            "reading_number": 47,
            "filename": "Nordlicht_II_Q3_2026_Quarterly_Report.pdf",
            "page": 7,
        },
    )
    vintage = kept_finding(reading, 1)
    assert vintage is not None and vintage.value_text == "2019"
    assert vintage.source_ref["page"] is None
    irr = kept_finding(reading, 2)
    assert irr is not None and irr.value_text == "9.4%"
    tvpi = kept_finding(reading, 3)
    assert tvpi is not None
    assert (tvpi.label, tvpi.value_text, tvpi.source_ref["page"]) == ("tvpi", "1.25 x", None)
    close = kept_finding(reading, 7)
    assert close is not None and close.value_text == "2020-03-31"

    for index in (4, 5, 6, 8, 9, -1):  # list, not found, blank, unnamed, past the end, negative
        assert kept_finding(reading, index) is None, index
    for index, finding in enumerate(findings):
        assert keepable(finding) == (kept_finding(reading, index) is not None), finding["key"]
    assert kept_finding(_reading(findings=None), 0) is None


def test_kb03_a_removed_reading_yields_nothing() -> None:
    """KB-03 (ADR-0140): a tombstone has no findings and no note — and yields nothing."""
    removed = _reading(findings=None, note=None, removed_at=_T0, removed_by=uuid4())
    assert excerpt_payload(removed, 0, document_type_label="Quarterly report") is None
    assert kept_finding(removed, 0) is None
    # Even with its content still in hand, a removed reading yields nothing.
    stale = _reading(removed_at=_T0)
    assert excerpt_payload(stale, 0, document_type_label="Quarterly report") is None
    assert kept_finding(stale, 0) is None
