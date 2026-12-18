# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (c) 2025-2026 Sönke Pinkernelle

"""Regression guard: the turn's generators hold nothing across a ``yield`` (ADR-0144 §5, §7).

:meth:`~services.ai_service_core.AIServiceCore.stream_response` and
:meth:`~services.ai_service_core.AIServiceCore._stream_response_admitted` are
async generators, and their consumers do not step them from one task: the
typed web turn races every step against the client's disconnect, so
consecutive steps — and the final ``aclose()`` — can run in different tasks
and different contexts. Anything that is bound to the task or the context
that entered it therefore breaks when it spans a ``yield``:

* a context variable set before a ``yield`` cannot be reset after it;
* ``asyncio.timeout`` and an anyio cancel scope must be left by the task
  that entered them;
* a lock taken before a ``yield`` is held for as long as the consumer likes,
  and a task-bound one cannot be released from another task.

The scan reads the syntax trees of the two generators and refuses

1. a ``with`` or ``async with`` block that contains a ``yield``, and
2. a call of a method named ``set``, ``reset`` or ``acquire``.

``try`` / ``finally`` around a ``yield`` stays allowed — it is how the turn
leaves the gate and closes its client — and so does ``async for`` over the
completion stream. The turn's state is bound only inside each tool dispatch,
in the worker thread (:func:`~services.turn_state.run_in_turn`).

DB-free and network-free.
"""

from __future__ import annotations

import ast
import textwrap
from pathlib import Path

import pytest

_REPO_ROOT: Path = Path(__file__).resolve().parents[2]
_CORE: str = "services/ai_service_core.py"
_GENERATORS: tuple[str, ...] = ("stream_response", "_stream_response_admitted")
_REFUSED_METHODS: frozenset[str] = frozenset({"set", "reset", "acquire"})
_NESTED_SCOPES = (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda, ast.ClassDef)


def _own_nodes(root: ast.AST) -> list[ast.AST]:
    """Return the nodes below ``root`` that belong to its own scope.

    Nested functions, lambdas and classes are left out: a ``yield`` or a
    call inside them is not the generator's.
    """
    found: list[ast.AST] = []
    stack: list[ast.AST] = list(ast.iter_child_nodes(root))
    while stack:
        node = stack.pop()
        found.append(node)
        if not isinstance(node, _NESTED_SCOPES):
            stack.extend(ast.iter_child_nodes(node))
    return found


def _violations(function: ast.AsyncFunctionDef) -> list[str]:
    """Return one line per construct the guard refuses in ``function``."""
    problems: list[str] = []
    for node in _own_nodes(function):
        if isinstance(node, ast.With | ast.AsyncWith) and any(
            isinstance(inner, ast.Yield | ast.YieldFrom) for inner in _own_nodes(node)
        ):
            kind = "async with" if isinstance(node, ast.AsyncWith) else "with"
            problems.append(f"line {node.lineno}: `{kind}` block contains a yield")
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr in _REFUSED_METHODS
        ):
            problems.append(f"line {node.lineno}: call of `.{node.func.attr}()`")
    return sorted(problems)


def _generators() -> dict[str, ast.AsyncFunctionDef]:
    """Return the two turn generators of ``AIServiceCore`` by name."""
    tree = ast.parse((_REPO_ROOT / _CORE).read_text(encoding="utf-8"), filename=_CORE)
    core_class = next(
        node
        for node in tree.body
        if isinstance(node, ast.ClassDef) and node.name == "AIServiceCore"
    )
    return {
        node.name: node
        for node in core_class.body
        if isinstance(node, ast.AsyncFunctionDef) and node.name in _GENERATORS
    }


def test_both_turn_generators_are_found_and_yield() -> None:
    """The scan looks at the two async generators it names, not at nothing."""
    generators = _generators()
    assert sorted(generators) == sorted(_GENERATORS)
    for name, function in generators.items():
        assert any(isinstance(node, ast.Yield) for node in _own_nodes(function)), name


@pytest.mark.parametrize("name", _GENERATORS)
def test_the_turn_generator_holds_nothing_across_a_yield(name: str) -> None:
    """No context manager spans a ``yield``; nothing is set, reset or acquired."""
    problems = _violations(_generators()[name])
    assert problems == [], f"{_CORE}::{name} (ADR-0144 §5, D-HS-3-14): " + "; ".join(problems)


_REFUSED_SHAPES: dict[str, str] = {
    "context variable set": """
        async def turn():
            token = _STATE.set(object())
            yield 1
            _STATE.reset(token)
        """,
    "timeout across a yield": """
        async def turn():
            async with asyncio.timeout(5):
                yield 1
        """,
    "cancel scope across a yield": """
        async def turn():
            with anyio.CancelScope():
                async for event in inner():
                    yield event
        """,
    "lock across a yield": """
        async def turn():
            async with lock:
                yield 1
        """,
    "lock acquired by hand": """
        async def turn():
            await lock.acquire()
            try:
                yield 1
            finally:
                lock.release()
        """,
}

_ALLOWED_SHAPES: dict[str, str] = {
    "try/finally around a yield": """
        async def turn():
            ticket = gate.enqueue(key)
            try:
                async for event in inner():
                    yield event
            finally:
                ticket.release()
        """,
    "context manager that ends before the yield": """
        async def turn():
            with scope():
                value = compute()
            yield value
        """,
    "yield of a nested function": """
        async def turn():
            with scope():
                def helper():
                    yield 1
            yield 2
        """,
}


@pytest.mark.parametrize("shape", sorted(_REFUSED_SHAPES))
def test_the_scan_refuses(shape: str) -> None:
    """Each construct the guard exists for is reported."""
    function = ast.parse(textwrap.dedent(_REFUSED_SHAPES[shape])).body[0]
    assert isinstance(function, ast.AsyncFunctionDef)
    assert _violations(function) != []


@pytest.mark.parametrize("shape", sorted(_ALLOWED_SHAPES))
def test_the_scan_allows(shape: str) -> None:
    """The shapes the core relies on are not reported."""
    function = ast.parse(textwrap.dedent(_ALLOWED_SHAPES[shape])).body[0]
    assert isinstance(function, ast.AsyncFunctionDef)
    assert _violations(function) == []
