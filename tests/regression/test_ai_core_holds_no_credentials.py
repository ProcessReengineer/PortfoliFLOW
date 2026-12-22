# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (c) 2025-2026 Sönke Pinkernelle

"""Regression guard: the AI core holds no credentials (ADR-0142).

ADR-0142 removed the stored-credential path from
:class:`~services.ai_service_core.AIServiceCore`. The core holds no endpoint,
credential, model or connection state; every call of ``stream_response``,
``send_one_shot_extraction`` and ``run_synthesis`` carries its own
:class:`~services.ai_service_core.ResolvedLLM` as the required keyword
argument ``llm``. On a hosted instance that serves several tenants from one
process, there is then no slot in which one tenant's key could wait for
another tenant's turn.

This module is the audit evidence for that guarantee (ADR-0142 Decision 6):

* the five attributes and nine methods of the stored path are gone, and so
  is the connection-status enum that described them;
* the three public signatures require ``llm`` and accept no ``model``;
* every runtime call site of the three methods passes ``llm`` — an AST walk
  over ``bot/``, ``cli/``, ``core/``, ``modules/``, ``services/`` and
  ``web/``, because those callers lie outside the typing islands
  (ADR-0109 §3) and no type checker sees them in CI.

DB-free and network-free.
"""

from __future__ import annotations

import ast
import inspect
from pathlib import Path

import pytest

import services.ai_models as ai_models
from services.ai_service_core import AIServiceCore

_REPO_ROOT: Path = Path(__file__).resolve().parents[2]

#: The runtime roots whose call sites the guard walks.
_RUNTIME_ROOTS: tuple[str, ...] = ("bot", "cli", "core", "modules", "services", "web")

#: The four public methods that take a resolution.
_METHODS: tuple[str, ...] = (
    "stream_response",
    "send_one_shot_extraction",
    "send_one_shot_extraction_result",
    "run_synthesis",
)

#: The methods of the removed stored-credential path.
_REMOVED_METHODS: tuple[str, ...] = (
    "configure",
    "fetch_models",
    "reset",
    "get_status",
    "set_status",
    "get_available_models",
    "set_available_models",
    "set_model",
    "get_model",
)

#: The attributes of the removed stored-credential path.
_REMOVED_ATTRIBUTES: tuple[str, ...] = (
    "_base_url",
    "_api_key",
    "_status",
    "_available_models",
    "_active_model",
)


def _calls(source: str) -> list[tuple[str, int, bool]]:
    """Find every call of one of the three methods in ``source``.

    Args:
        source: Python source text.

    Returns:
        One ``(method name, line number, passes llm)`` triple per
        ``ast.Call`` whose ``func`` is an attribute named after one of
        :data:`_METHODS`.
    """
    found: list[tuple[str, int, bool]] = []
    for node in ast.walk(ast.parse(source)):
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr in _METHODS
        ):
            passes_llm = any(keyword.arg == "llm" for keyword in node.keywords)
            found.append((node.func.attr, node.lineno, passes_llm))
    return found


def _offending_lines(source: str) -> list[int]:
    """Return the line numbers of calls in ``source`` that pass no ``llm``.

    Args:
        source: Python source text.

    Returns:
        The line number of every call of one of the three methods that
        carries no keyword argument named ``llm``.
    """
    return [line for _name, line, passes_llm in _calls(source) if not passes_llm]


def _runtime_sources() -> list[tuple[str, str]]:
    """Return ``(repo-relative path, source text)`` for every runtime file."""
    sources: list[tuple[str, str]] = []
    for root in _RUNTIME_ROOTS:
        for path in sorted((_REPO_ROOT / root).rglob("*.py")):
            relative = path.relative_to(_REPO_ROOT).as_posix()
            sources.append((relative, path.read_text(encoding="utf-8")))
    return sources


def test_the_core_has_no_stored_credential_state() -> None:
    core = AIServiceCore()

    present = [name for name in (*_REMOVED_METHODS, *_REMOVED_ATTRIBUTES) if hasattr(core, name)]

    assert present == []


def test_connection_status_is_gone() -> None:
    # Built from two parts so a tree-wide search for the name finds no hit here.
    name = "Connection" + "Status"

    assert not hasattr(ai_models, name)


def test_the_three_public_methods_require_a_resolution() -> None:
    for method in _METHODS:
        parameters = inspect.signature(getattr(AIServiceCore, method)).parameters

        assert "llm" in parameters, method
        assert parameters["llm"].kind is inspect.Parameter.KEYWORD_ONLY, method
        assert parameters["llm"].default is inspect.Parameter.empty, method
        assert "model" not in parameters, method


def test_a_call_without_a_resolution_is_a_type_error() -> None:
    messages = [{"role": "user", "content": "x"}]

    with pytest.raises(TypeError):
        AIServiceCore().send_one_shot_extraction(messages)  # type: ignore[call-arg]


def test_every_runtime_call_site_passes_a_resolution() -> None:
    offenders = [
        f"{path}:{line}" for path, source in _runtime_sources() for line in _offending_lines(source)
    ]

    methods = ", ".join(_METHODS)
    assert not offenders, f"every call of {methods} must pass llm= (ADR-0142):\n  " + (
        "\n  ".join(offenders)
    )


def test_the_guard_sees_the_call_sites() -> None:
    seen = {name for _path, source in _runtime_sources() for name, _line, _llm in _calls(source)}

    assert seen == set(_METHODS)


def test_the_guard_flags_a_call_without_a_resolution() -> None:
    without = 'core.run_synthesis(system_prompt="", context_messages=[], tool={})\n'
    with_llm = 'core.run_synthesis(system_prompt="", context_messages=[], tool={}, llm=llm)\n'

    assert _offending_lines(without) == [1]
    assert _offending_lines(with_llm) == []
