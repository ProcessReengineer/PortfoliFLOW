# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (c) 2025-2026 Sönke Pinkernelle

"""Regression: the database fixtures have one definition.

``tests/_db_fixtures.py`` holds the engines and the reset, and
``tests/conftest.py`` loads it for the whole suite. Before that, some eighty
modules carried a copy of their own, each with a hand-written ``TRUNCATE``
list; the lists had drifted apart, and only the ``CASCADE`` from ``tenants``
kept newer tables covered. A source read, so it needs no database:

* no other file under ``tests/`` defines a fixture of one of the shared names,
  except the one module named below;
* no other file writes a ``TRUNCATE TABLE`` list.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

_TESTS = Path(__file__).resolve().parents[1]
_SHARED = _TESTS / "_db_fixtures.py"

_NAMES = frozenset(
    {
        "app_engine",
        "bare_superuser_engine",
        "platform_engine",
        "reset_schema",
        "seed_tenant",
        "superuser_engine",
    }
)

#: Its ``app_engine`` depends on the module's seeded tenant, so that naming
#: the engine is enough to have the rows it reads.
_OWN_DEFINITION = {("web/test_chat_call.py", "app_engine")}

#: A statement that lists tables, not a mention of the word.
_TRUNCATE_LIST = re.compile(r"TRUNCATE\s+TABLE\s+\w+\s*,", re.IGNORECASE)


def _other_files() -> list[Path]:
    return [p for p in sorted(_TESTS.rglob("*.py")) if p not in (_SHARED, Path(__file__))]


def test_no_module_defines_a_shared_database_fixture_again() -> None:
    defined = {
        (path.relative_to(_TESTS).as_posix(), node.name)
        for path in _other_files()
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8")))
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef)
        and node.name in _NAMES
        and any("fixture" in ast.unparse(decorator) for decorator in node.decorator_list)
    }

    assert defined == _OWN_DEFINITION


def test_no_module_writes_a_truncate_list() -> None:
    offenders = [
        path.relative_to(_TESTS).as_posix()
        for path in _other_files()
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8")))
        if isinstance(node, ast.Constant)
        and isinstance(node.value, str)
        and _TRUNCATE_LIST.search(node.value)
    ]

    assert offenders == []
