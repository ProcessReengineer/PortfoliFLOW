# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (c) 2025-2026 Sönke Pinkernelle

"""Regression guard: the Reading Desk package and the tool modules import no web framework.

ADR-0139 §5: the route layer calls the Reading Desk writer when a scraper run
returns, but the writer must stay callable without that layer — from a job,
a CLI command or a test. The tool modules of ``services/tools/`` are held to
the same rule (#098, H-5): a tool is called from a chat turn, whichever
surface started the turn, so none of them may reach into the route layer.

The check walks the syntax tree of every module in each package and inspects
each import at any depth: at module level, inside a function or under
``if TYPE_CHECKING``. ``from web import x`` counts as ``web.x``, and a
relative import is resolved against the package of the module it stands in.

If this guard goes red, move the web-facing code into the route layer; do
not relax the list.
"""

from __future__ import annotations

import ast
from importlib.util import resolve_name
from pathlib import Path

import pytest

_REPO_ROOT: Path = Path(__file__).resolve().parents[2]
_PACKAGES: tuple[str, ...] = (
    "services.reading_desk",
    "services.tools",
)

_FORBIDDEN: tuple[str, ...] = (
    "fastapi",
    "starlette",
    "web",
)


def _imported_names(node: ast.Import | ast.ImportFrom, package: str) -> list[str]:
    if isinstance(node, ast.Import):
        return [alias.name for alias in node.names]
    base = resolve_name("." * node.level + (node.module or ""), package)
    return [base, *(f"{base}.{alias.name}" for alias in node.names)]


def _is_forbidden(name: str) -> bool:
    # Whole components: ``web`` is not ``webbrowser``.
    return any(name == banned or name.startswith(f"{banned}.") for banned in _FORBIDDEN)


@pytest.mark.parametrize("package", _PACKAGES)
def test_the_package_imports_no_web_framework(package: str) -> None:
    package_dir = _REPO_ROOT.joinpath(*package.split("."))
    paths = sorted(package_dir.rglob("*.py"))
    assert paths, f"no modules found in {package_dir}"

    offenders = [
        f"{path.relative_to(_REPO_ROOT)}:{node.lineno} imports {name}"
        for path in paths
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"), filename=str(path)))
        if isinstance(node, ast.Import | ast.ImportFrom)
        for name in _imported_names(node, ".".join(path.parent.relative_to(_REPO_ROOT).parts))
        if _is_forbidden(name)
    ]
    assert not offenders, f"{package} must stay web-free:\n  " + "\n  ".join(offenders)
