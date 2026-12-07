# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (c) 2025-2026 Sönke Pinkernelle

"""Regression: nothing in the web process reads the superuser URL but the fallback.

ADR-0143 clause 7. The web process builds its privileged engine from
``DATABASE_URL_PLATFORM`` and falls back to ``DATABASE_URL_SUPERUSER`` only
when that is unset; the fallback lives in exactly one place,
``WebSettings.privileged_database_url`` (``web/settings.py``). Everything
else under ``web/``, ``bot/`` and ``services/`` receives the resolved URL or
the engine built from it. Alembic and the CLI keep the superuser
(``cli/_db.py``, ``cli/reset_dev.py``, ``db/migrations/env.py``) and are
outside this scan.

Parsed with :mod:`ast` over every ``*.py`` file under the three trees
(``web/static`` skipped), so prose, docstrings and log messages — longer
strings that merely mention the variable — neither satisfy nor trip it:

* no call and no subscript carries the string constant
  ``"DATABASE_URL_SUPERUSER"`` as an argument or key — every spelling of
  ``os.getenv``, ``os.environ.get`` and ``os.environ[…]``. The one named
  exception is the resolver, which hands the variable's *name* to its
  result type;
* the attribute ``database_url_superuser`` is read exactly once, in
  ``web/settings.py`` inside ``privileged_database_url``;
* no call passes a keyword argument ``database_url_superuser``;
* the scan is not vacuous: it parsed the files the six paths live in.
"""

from __future__ import annotations

import ast
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[2]
_TREES = ("web", "bot", "services")
_VARIABLE = "DATABASE_URL_SUPERUSER"
_ATTRIBUTE = "database_url_superuser"

# The resolver of ADR-0143 clause 2: it builds its result from the
# variable's name, ``PrivilegedDatabaseUrl(url, "DATABASE_URL_SUPERUSER")``,
# which is a call argument by shape but reads nothing.
_RESOLVER = ("web/settings.py", "privileged_database_url")


def _sources() -> dict[str, ast.Module]:
    """Every parsed ``*.py`` under the three trees, keyed by its posix path."""
    parsed: dict[str, ast.Module] = {}
    for tree in _TREES:
        for path in sorted((_ROOT / tree).rglob("*.py")):
            relative = path.relative_to(_ROOT).as_posix()
            if relative.startswith("web/static/"):
                continue
            parsed[relative] = ast.parse(path.read_text(encoding="utf-8"), filename=relative)
    return parsed


_SOURCES = _sources()


def _enclosing_functions(module: ast.Module) -> dict[int, str]:
    """Map every node id to the name of the innermost function around it."""
    owner: dict[int, str] = {}

    def _visit(node: ast.AST, current: str | None) -> None:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            current = node.name
        if current is not None:
            owner[id(node)] = current
        for child in ast.iter_child_nodes(node):
            _visit(child, current)

    _visit(module, None)
    return owner


def _is_variable(node: ast.AST) -> bool:
    return isinstance(node, ast.Constant) and node.value == _VARIABLE


def test_scan_is_not_vacuous() -> None:
    """The files of the privileged paths are among those parsed."""
    for required in ("web/main.py", "bot/token_discovery.py", "services/scheduler/tick_runner.py"):
        assert required in _SOURCES, f"{required} was not scanned — the tree layout changed."
    assert not any(path.startswith("web/static/") for path in _SOURCES)


def test_no_module_reads_the_superuser_variable() -> None:
    """No getenv, environ.get or environ[...] spelling of the variable's name."""
    offences: list[str] = []
    for path, module in _SOURCES.items():
        owners = _enclosing_functions(module)
        for node in ast.walk(module):
            if isinstance(node, ast.Call):
                carried = any(_is_variable(arg) for arg in node.args) or any(
                    _is_variable(keyword.value) for keyword in node.keywords
                )
            elif isinstance(node, ast.Subscript):
                carried = _is_variable(node.slice)
            else:
                continue
            if not carried or (path, owners.get(id(node))) == _RESOLVER:
                continue
            offences.append(f"{path}:{node.lineno}")
    assert not offences, (
        f"{_VARIABLE} is read outside the resolver of ADR-0143 clause 2: {offences}. "
        "The web process gets the privileged URL from "
        "WebSettings.privileged_database_url(); bot/ and services/ receive it."
    )


def test_superuser_attribute_is_read_only_by_the_resolver() -> None:
    """``.database_url_superuser`` is read once, inside ``privileged_database_url``."""
    reads: list[tuple[str, str | None, int]] = []
    for path, module in _SOURCES.items():
        owners = _enclosing_functions(module)
        for node in ast.walk(module):
            if isinstance(node, ast.Attribute) and node.attr == _ATTRIBUTE:
                reads.append((path, owners.get(id(node)), node.lineno))

    assert [(path, owner) for path, owner, _ in reads] == [_RESOLVER], (
        f"`.{_ATTRIBUTE}` must be read exactly once, by the resolver "
        f"({_RESOLVER[0]}::{_RESOLVER[1]}); found {reads}."
    )


def test_no_call_passes_the_superuser_keyword() -> None:
    """No ``…(database_url_superuser=…)`` under web/, bot/ or services/."""
    offences = [
        f"{path}:{node.lineno}"
        for path, module in _SOURCES.items()
        for node in ast.walk(module)
        if isinstance(node, ast.Call)
        and any(keyword.arg == _ATTRIBUTE for keyword in node.keywords)
    ]
    assert not offences, (
        f"A call passes `{_ATTRIBUTE}=` at {offences}; the superuser URL is not "
        "handed around inside the web process (ADR-0143 clause 7)."
    )
