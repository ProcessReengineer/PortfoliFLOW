# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (c) 2025-2026 Sönke Pinkernelle

"""The hosted web unit's stop timeout covers the process's stop budget (D-HS-4-4).

systemd kills ``portfoliflow-web`` once ``TimeoutStopSec`` has passed after
SIGTERM. Every bounded wait of a stop must fit inside it, or a reading the
lifespan is still waiting for is killed half-way. The budget, in the order
the stop runs:

* ``SHUTDOWN_DRAIN_SECONDS`` — uvicorn's wait for open connections
  (``web/main.py``, D-HS-4-3);
* ``AGENT_RUNNER_CLOSE_SECONDS`` — the end of the agents' runner
  (``web/agent_runner.py``, ADR-0152 §8.5);
* 5 s — the Telegram bot thread's join timeout (a literal in
  ``bot/telegram_bot.py``);
* ``web.tick_scheduler.SHUTDOWN_GRACE_SECONDS`` — the tick in flight;
* ``READING_SHUTDOWN_GRACE_SECONDS`` — the reading runs in flight
  (``web/routes/scraper.py``, D-HS-4-2);
* 1 s — the settle wait for reading runs cancelled after that grace;
* 20 s — reserve.

The unit file is read from the tree (``docs/deploy/hosted/``), which is the
file an operator installs.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import pytest
import uvicorn

import web.main
from web.agent_runner import AGENT_RUNNER_CLOSE_SECONDS
from web.main import SHUTDOWN_DRAIN_SECONDS
from web.routes.scraper import READING_SHUTDOWN_GRACE_SECONDS
from web.tick_scheduler import SHUTDOWN_GRACE_SECONDS as TICK_SCHEDULER_GRACE_SECONDS

_UNIT_FILE = (
    Path(__file__).resolve().parents[2] / "docs" / "deploy" / "hosted" / "portfoliflow-web.service"
)
_TIMEOUT_STOP = re.compile(r"^TimeoutStopSec=(.*)$", re.MULTILINE)

#: The Telegram bot thread's join timeout in ``bot/telegram_bot.py``.
_BOT_JOIN_SECONDS = 5.0
#: How long cancelled reading runs get to settle after the grace.
_READING_SETTLE_SECONDS = 1.0
#: What the budget leaves for everything not listed.
_RESERVE_SECONDS = 20.0


def _timeout_stop_seconds() -> int:
    """Return the unit's ``TimeoutStopSec`` as a plain integer, or fail."""
    found = _TIMEOUT_STOP.findall(_UNIT_FILE.read_text(encoding="utf-8"))
    assert len(found) == 1, f"expected one TimeoutStopSec line in {_UNIT_FILE}, found {found}"
    value = found[0].strip()
    assert value.isdigit(), f"TimeoutStopSec is not a plain integer of seconds: {value!r}"
    return int(value)


def test_the_stop_budget_fits_the_units_stop_timeout() -> None:
    """Every bounded wait of a stop, plus the reserve, fits in ``TimeoutStopSec``."""
    budget = (
        SHUTDOWN_DRAIN_SECONDS
        + AGENT_RUNNER_CLOSE_SECONDS
        + _BOT_JOIN_SECONDS
        + TICK_SCHEDULER_GRACE_SECONDS
        + READING_SHUTDOWN_GRACE_SECONDS
        + _READING_SETTLE_SECONDS
        + _RESERVE_SECONDS
    )
    assert budget <= _timeout_stop_seconds()


def test_the_console_script_bounds_uvicorns_graceful_shutdown(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """``portfoliflow-web`` passes ``SHUTDOWN_DRAIN_SECONDS`` to uvicorn (D-HS-4-3)."""
    calls: list[dict[str, Any]] = []

    def fake_run(app: Any, **kwargs: Any) -> None:
        calls.append(kwargs)

    monkeypatch.setattr(uvicorn, "run", fake_run)
    # The real call would configure this test process's logging.
    monkeypatch.setattr(web.main, "configure_logging", lambda level: None)

    web.main.run()

    assert len(calls) == 1
    assert calls[0]["timeout_graceful_shutdown"] == SHUTDOWN_DRAIN_SECONDS
