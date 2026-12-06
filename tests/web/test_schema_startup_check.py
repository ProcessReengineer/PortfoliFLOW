# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (c) 2025-2026 Sönke Pinkernelle

"""The web lifespan refuses to start on a schema behind the shipped head (#099).

D-HS-1-4: a database behind the migration head this release ships — or one
that answers and was never migrated — stops ``portfoliflow-web`` at start-up
with one ERROR that names the upgrade command. The check runs first in the
lifespan, so a refusal leaves no engine, no bot and no tick scheduler
behind. A schema at head must still serve: the guard against a check that
refuses everything.

The last test runs a real ``uvicorn`` process to establish how the process
ends — the exit code the service unit's restart policy is written against.
"""

from __future__ import annotations

import importlib
import logging
import os
import subprocess
import sys
import textwrap
from pathlib import Path
from typing import Any

import pytest

from bot import telegram_bot
from services import schema_revision
from services.schema_revision import (
    UPGRADE_COMMAND,
    DatabaseRevision,
    MigrationTree,
    SchemaBehindError,
)
from web.main import create_app
from web.settings import WebSettings

_REPO_ROOT = Path(__file__).resolve().parents[2]
_UNCONNECTED_APP_URL = "postgresql+asyncpg://nobody:nobody@127.0.0.1:1/absent"
_NEXT_RELEASE = "zz_next_release"


def _settings(database_url: str | None) -> WebSettings:
    return WebSettings(
        web_host="127.0.0.1",
        web_port=8000,
        session_cookie_name="portfoliflow_session",
        database_url=database_url,
        database_url_superuser=None,
        tick_scheduler_enabled=False,
    )


def _require_database_url() -> str:
    url = os.getenv("DATABASE_URL")
    if not url:
        pytest.skip("DATABASE_URL not set; skipping live-DB start-up check.")
    return url


def _record_bot_starts(monkeypatch: pytest.MonkeyPatch) -> list[Any]:
    """Replace the bot's start with a recorder; a refusal must not reach it."""
    calls: list[Any] = []

    async def _start_bot(*args: Any, **kwargs: Any) -> None:
        calls.append((args, kwargs))

    monkeypatch.setattr(telegram_bot, "start_bot", _start_bot)
    return calls


def _web_errors(caplog: pytest.LogCaptureFixture) -> list[logging.LogRecord]:
    return [
        r for r in caplog.records if r.name == "portfoliflow.web" and r.levelno == logging.ERROR
    ]


async def test_a_schema_behind_the_shipped_head_refuses_to_start(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """The real database at head, a tree with one newer head: the lifespan refuses."""
    database_url = _require_database_url()
    real = schema_revision.load_migration_tree()
    assert real is not None
    newer = MigrationTree(head=_NEXT_RELEASE, revisions=real.revisions | {_NEXT_RELEASE})
    monkeypatch.setattr(schema_revision, "load_migration_tree", lambda: newer)
    bot_starts = _record_bot_starts(monkeypatch)
    caplog.set_level(logging.WARNING)

    app = create_app(_settings(database_url))
    with pytest.raises(SchemaBehindError) as info:
        async with app.router.lifespan_context(app):
            pytest.fail("the lifespan must not enter on a schema that is behind")

    message = info.value.message
    assert UPGRADE_COMMAND in message
    assert real.head in message
    assert _NEXT_RELEASE in message
    assert len(_web_errors(caplog)) == 1
    assert bot_starts == []
    assert not hasattr(app.state, "engine")


async def test_a_never_migrated_database_refuses_to_start(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """A database that answers with no ``alembic_version`` is behind (D-HS-1-4)."""

    async def _reader(engine: object) -> DatabaseRevision:
        return DatabaseRevision(kind="never_migrated")

    monkeypatch.setattr(schema_revision, "read_database_revision", _reader)
    bot_starts = _record_bot_starts(monkeypatch)
    caplog.set_level(logging.WARNING)

    app = create_app(_settings(_UNCONNECTED_APP_URL))
    with pytest.raises(SchemaBehindError) as info:
        async with app.router.lifespan_context(app):
            pytest.fail("the lifespan must not enter on a never-migrated database")

    assert UPGRADE_COMMAND in info.value.message
    assert "no revision (never migrated)" in info.value.message
    assert len(_web_errors(caplog)) == 1
    assert bot_starts == []
    assert not hasattr(app.state, "engine")


async def test_a_schema_at_the_shipped_head_serves() -> None:
    """Guards against a check that refuses everything."""
    app = create_app(_settings(_require_database_url()))
    async with app.router.lifespan_context(app):
        assert app.state.schema_state == "ok"
        assert app.state.schema_revision == app.state.schema_head


_REFUSING_PROCESS = textwrap.dedent(
    """
    import logging

    import uvicorn

    from services import schema_revision
    from services.schema_revision import DatabaseRevision
    from web.main import create_app
    from web.settings import WebSettings

    # INFO on the root logger, so uvicorn's own start-up lines (and the
    # "running on" line a bound socket would announce) are visible.
    logging.basicConfig(level=logging.INFO)


    async def _never_migrated(engine):
        return DatabaseRevision(kind="never_migrated")


    schema_revision.read_database_revision = _never_migrated
    app = create_app(
        WebSettings(
            web_host="127.0.0.1",
            web_port=8000,
            database_url="postgresql+asyncpg://portfoliflow_app:nobody@127.0.0.1:1/absent",
            database_url_superuser=None,
            tick_scheduler_enabled=False,
        )
    )
    uvicorn.run(app, host="127.0.0.1", port=0, log_config=None)
    """
)


def test_the_refusing_process_ends_with_uvicorns_startup_failure_code() -> None:
    """A real process: how ``portfoliflow-web`` ends when it refuses.

    ``uvicorn.main`` as an attribute of the package is the re-exported
    ``main`` *function*, so the module is looked up by name.
    """
    startup_failure = importlib.import_module("uvicorn.main").STARTUP_FAILURE
    completed = subprocess.run(
        [sys.executable, "-c", _REFUSING_PROCESS],
        cwd=_REPO_ROOT,
        capture_output=True,
        text=True,
        timeout=120,
        env={**os.environ, "TELEGRAM_BOT_ENABLED": "false", "TICK_SCHEDULER_ENABLED": "false"},
        check=False,
    )
    output = completed.stdout + completed.stderr

    assert completed.returncode != 0, output
    assert completed.returncode == startup_failure, output
    assert UPGRADE_COMMAND in output
    assert "Waiting for application startup." in output  # INFO lines are visible ...
    assert "Uvicorn running on" not in output  # ... and no socket was announced
