# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (c) 2025-2026 Sönke Pinkernelle

"""Regression guard: every runtime turn names the person it runs for (ADR-0144 §1.3, §9).

:meth:`~services.ai_service_core.AIServiceCore.stream_response` runs a turn
that passes no ``turn_key`` under the one shared key, serial with every other
keyless turn. That default exists for tests and for callers that have no
person; a runtime consumer that forgets the key would silently serialise its
users behind each other. The scan walks the syntax trees of ``web/``, ``bot/``
and ``services/`` and requires a ``turn_key=`` keyword on every call of an
attribute named ``stream_response``.

The four call sites — the typed web turn and the voice call's job in
``web/routes/chat.py``, the Telegram turn in ``bot/telegram_bot.py``, and an
agent's work step in ``services/agents/job.py``, which keys on its job
(ADR-0152 §3.1) — are pinned by count, so a new consumer is a deliberate
change to this guard.
"""

from __future__ import annotations

import ast
from pathlib import Path

_REPO_ROOT: Path = Path(__file__).resolve().parents[2]
_SCANNED: tuple[str, ...] = ("web", "bot", "services")
_EXPECTED_SITES: dict[str, int] = {
    "web/routes/chat.py": 2,
    "bot/telegram_bot.py": 1,
    "services/agents/job.py": 1,
}


def _call_sites() -> list[tuple[str, int, bool]]:
    """Return ``(path, line, passes_turn_key)`` for each ``*.stream_response(...)`` call."""
    sites: list[tuple[str, int, bool]] = []
    for package in _SCANNED:
        for path in sorted((_REPO_ROOT / package).rglob("*.py")):
            label = path.relative_to(_REPO_ROOT).as_posix()
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=label)
            for node in ast.walk(tree):
                if (
                    isinstance(node, ast.Call)
                    and isinstance(node.func, ast.Attribute)
                    and node.func.attr == "stream_response"
                ):
                    keyed = any(keyword.arg == "turn_key" for keyword in node.keywords)
                    sites.append((label, node.lineno, keyed))
    return sites


def test_every_runtime_stream_response_call_passes_a_turn_key() -> None:
    """No runtime call of ``stream_response`` leaves the key to the default."""
    unkeyed = [f"{path}:{line}" for path, line, keyed in _call_sites() if not keyed]
    assert unkeyed == [], "stream_response called without turn_key= (ADR-0144 §1.3): " + ", ".join(
        unkeyed
    )


def test_the_runtime_call_sites_are_the_four_known_ones() -> None:
    """Exactly the typed turn, the call job, the Telegram turn and a work step drive a turn."""
    counts: dict[str, int] = {}
    for path, _line, _keyed in _call_sites():
        counts[path] = counts.get(path, 0) + 1
    assert counts == _EXPECTED_SITES, [f"{path}:{line}" for path, line, _ in _call_sites()]
