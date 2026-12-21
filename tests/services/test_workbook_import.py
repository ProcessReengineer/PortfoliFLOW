# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (c) 2025-2026 Sönke Pinkernelle

"""Database-free tests of :mod:`services.workbook_import` (P-HS-5a).

The import's behaviour is pinned through the route by the data-import route
suites; this module pins the one piece the route does not exercise — hashing
a workbook that is already on disk — against the digest the route computes
while it streams an upload, so the same workbook deduplicates across both
paths.
"""

from __future__ import annotations

import hashlib
import pathlib

from services.workbook_import import FORMAT_VERSION, hash_workbook_file

_WORKBOOK_PATH = (
    pathlib.Path(__file__).resolve().parents[2]
    / "sample_data"
    / "PortfoliFLOW_example_portfolio.xlsx"
)


def test_hash_workbook_file_matches_a_whole_file_digest() -> None:
    data = _WORKBOOK_PATH.read_bytes()
    file_hash, size_bytes = hash_workbook_file(_WORKBOOK_PATH)
    assert file_hash == hashlib.sha256(data).hexdigest()
    assert size_bytes == len(data)


def test_hash_workbook_file_spans_chunk_boundaries(tmp_path: pathlib.Path) -> None:
    # Larger than one 64 KiB chunk and not a multiple of it.
    data = bytes(range(256)) * 700
    path = tmp_path / "book.xlsx"
    path.write_bytes(data)
    assert hash_workbook_file(path) == (hashlib.sha256(data).hexdigest(), len(data))


def test_format_version_is_the_persisted_identifier() -> None:
    # ADR-0059: the literal stays "v2" for audit-trail integrity.
    assert FORMAT_VERSION == "v2"
