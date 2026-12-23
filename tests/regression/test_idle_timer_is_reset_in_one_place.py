# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (c) 2025-2026 Sönke Pinkernelle

"""Regression: the idle timer is reset in one place (ADR-0148 §1 and §2).

``web/auth.py::require_session`` performs the throttled touch for every
request a person makes. No route module and no loader repeats it. The
rule is more than tidiness: the Overview's poll re-enters the section's
render helper, so a touch inside that helper would let a request the page
sends by itself keep a session alive — the thing ADR-0148 §2 rules out.

A source read, not an import: the guard needs neither the application nor
a database.
"""

from __future__ import annotations

from pathlib import Path

_ROOT = Path(__file__).resolve().parents[2]
_THE_ONE_PLACE = "web/auth.py"
_TOUCH_CALLS = (".touch_throttled(", ".touch(")


def test_only_the_session_dependency_resets_the_idle_timer() -> None:
    """Under ``web/``, the session touch is called in ``web/auth.py`` only."""
    offenders = []
    for path in sorted((_ROOT / "web").rglob("*.py")):
        relative = path.relative_to(_ROOT).as_posix()
        source = path.read_text(encoding="utf-8")
        calls = sum(source.count(call) for call in _TOUCH_CALLS)
        if relative == _THE_ONE_PLACE:
            assert calls == 1, (
                f"{relative} calls the session touch {calls} times; "
                "require_session performs it once (ADR-0148 §1)."
            )
        elif calls:
            offenders.append(relative)
    assert not offenders, (
        "These modules reset the idle timer themselves: "
        + ", ".join(offenders)
        + ". The reset belongs to web/auth.py::require_session (ADR-0148 §1); "
        "a loader that repeats it can be re-entered by a background poll (§2)."
    )
