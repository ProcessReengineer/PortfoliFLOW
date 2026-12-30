# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (c) 2025-2026 Sönke Pinkernelle

"""The limits module of the agents (ADR-0152 §3.3, §4.4, §5.1).

The numbers are operating facts, settled only under real load, so no test
here writes one: what is pinned is that each limit has its one name, that
the module holds names and nothing else, and the two relations between
numbers the decision of record states. No database, no network.
"""

from __future__ import annotations

import ast
from pathlib import Path

import services.agents.limits as limits

_REPO_ROOT: Path = Path(__file__).resolve().parents[3]
_LIMITS_SOURCE: Path = _REPO_ROOT / "services" / "agents" / "limits.py"
_AI_CORE_SOURCE: Path = _REPO_ROOT / "services" / "ai_service_core.py"

_NAMES: frozenset[str] = frozenset(
    {
        "JOB_GRACE_SECONDS",
        "JOB_TIME_LIMIT_SECONDS",
        "JOB_TOKEN_BUDGET",
        "MAX_PRESS_QUERIES",
        "MAX_RUNNING_JOBS_PER_PERSON",
        "MAX_TOOL_ROUNDS_PER_STEP",
        "MAX_UNFINISHED_JOBS_PER_PERSON",
        "MAX_WORK_STEPS",
    }
)


def _module_level_int(source: Path, name: str) -> int:
    """Return the integer a module assigns to ``name`` at its top level."""
    tree = ast.parse(source.read_text(encoding="utf-8"), filename=source.name)
    for node in tree.body:
        if isinstance(node, ast.Assign):
            targets = [t.id for t in node.targets if isinstance(t, ast.Name)]
            value = node.value
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            targets = [node.target.id]
            value = node.value
        else:
            continue
        if name in targets and value is not None:
            found = ast.literal_eval(value)
            assert isinstance(found, int), f"{name} in {source.name} is not an integer."
            return found
    raise AssertionError(f"{source.name} assigns no module-level {name}.")


def test_every_limit_has_its_name_and_the_module_exports_no_other() -> None:
    """``__all__`` is the set of limits, each of them present."""
    assert set(limits.__all__) == _NAMES
    assert len(limits.__all__) == len(_NAMES)
    for name in _NAMES:
        assert hasattr(limits, name), f"services.agents.limits lacks {name}."


def test_every_limit_is_a_positive_whole_number() -> None:
    """A limit of zero or less would end every job before it began."""
    for name in sorted(_NAMES):
        value = getattr(limits, name)
        assert type(value) is int, f"{name} is {type(value).__name__}, not int."
        assert value > 0, f"{name} must be positive (got {value})."


def test_the_module_holds_constants_and_nothing_else() -> None:
    """No function, no class, no application import: names, their notes, ``__all__``."""
    tree = ast.parse(_LIMITS_SOURCE.read_text(encoding="utf-8"), filename="limits.py")
    assigned: set[str] = set()
    for node in tree.body:
        if isinstance(node, ast.Expr):
            # The module docstring, and the note under each constant.
            assert isinstance(node.value, ast.Constant)
            assert isinstance(node.value.value, str)
        elif isinstance(node, ast.ImportFrom):
            assert node.module in {"__future__", "typing"}, (
                f"services.agents.limits imports from {node.module}; it is standard library "
                "only and imports nothing of the application."
            )
        elif isinstance(node, ast.AnnAssign):
            assert isinstance(node.target, ast.Name)
            assigned.add(node.target.id)
        elif isinstance(node, ast.Assign):
            names = [t.id for t in node.targets if isinstance(t, ast.Name)]
            assert names == ["__all__"], f"Unexpected assignment to {names}."
        else:
            raise AssertionError(
                f"services.agents.limits holds a {type(node).__name__} at line {node.lineno}; "
                "the module is constants and nothing else (ADR-0152 §5.1)."
            )
    assert assigned == _NAMES


def test_a_person_can_hold_more_jobs_than_may_run() -> None:
    """ADR-0152 §4.4: a job that may not run yet is queued, so the queue has room."""
    assert limits.MAX_UNFINISHED_JOBS_PER_PERSON > limits.MAX_RUNNING_JOBS_PER_PERSON


def test_a_steps_round_cap_is_the_turns() -> None:
    """ADR-0152 §2.3: "The ten-round cap of a turn applies to each step"."""
    turn_cap = _module_level_int(_AI_CORE_SOURCE, "_MAX_TOOL_ITERATIONS")
    assert turn_cap == limits.MAX_TOOL_ROUNDS_PER_STEP
