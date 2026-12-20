# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (c) 2025-2026 Sönke Pinkernelle

"""How ``portfoliflow-web`` ends while a reading is in flight (#098, H-4).

Real ``uvicorn`` processes, signalled with SIGTERM as systemd does on a stop.
They establish what a test of the lifespan alone cannot: in which order the
installed uvicorn drains open connections and runs the lifespan's shutdown,
that the graceful-shutdown timeout bounds the drain, and that the process
ends once the lifespan returned even when a reading's thread is still inside
its call (D-HS-4-2, D-HS-4-3).

The child process serves the real application without a database and adds
one probe route that registers a worker on ``app.state.scraper_workers`` the
way ``web.routes.scraper._drive_run`` does: a task around a thread, awaited
through ``asyncio.shield`` when the stream closes.
"""

from __future__ import annotations

import os
import re
import signal
import socket
import subprocess
import sys
import textwrap
import threading
import time
from pathlib import Path

import pytest

_REPO_ROOT = Path(__file__).resolve().parents[2]
_WRITTEN = "PROBE reading written"
_WAITING = "shutdown: waiting up to"
_CUT_OFF = "still in flight after"

_SERVING_PROCESS = textwrap.dedent(
    """
    import asyncio
    import logging
    import sys
    import time

    import uvicorn
    from fastapi import Request
    from fastapi.responses import StreamingResponse

    from web.main import create_app
    from web.routes import scraper
    from web.settings import WebSettings

    logging.basicConfig(level=logging.INFO)
    file_s, drain_s, grace_s = (float(value) for value in sys.argv[1:4])
    scraper.READING_SHUTDOWN_GRACE_SECONDS = grace_s

    app = create_app(
        WebSettings(
            web_host="127.0.0.1",
            web_port=8000,
            database_url=None,
            database_url_superuser=None,
            database_url_platform=None,
            tick_scheduler_enabled=False,
        )
    )


    def _read_one_file() -> None:
        time.sleep(file_s)


    async def _probe(request: Request) -> StreamingResponse:
        async def _work() -> None:
            await asyncio.to_thread(_read_one_file)
            print("PROBE reading written", flush=True)

        async def _frames():
            worker = asyncio.create_task(_work(), name="reading-run-probe")
            workers = scraper._scraper_workers(request)
            workers.add(worker)
            worker.add_done_callback(workers.discard)
            try:
                while not worker.done():
                    yield ": keep-alive\\n\\n"
                    await asyncio.wait({worker}, timeout=0.2)
                yield "event: result\\ndata: done\\n\\n"
            finally:
                if not worker.done():
                    await asyncio.shield(worker)

        return StreamingResponse(_frames(), media_type="text/event-stream")


    app.add_api_route("/_probe/reading", _probe)
    uvicorn.run(
        app,
        host="127.0.0.1",
        port=0,
        log_config=None,
        timeout_graceful_shutdown=int(drain_s),
    )
    """
)

_PORT = re.compile(r"Uvicorn running on http://127\.0\.0\.1:(\d+)")


def _stop_with_a_reading_in_flight(
    *, file_s: float, drain_s: float, grace_s: float, tab_open: bool
) -> tuple[int, float, str]:
    """Start the process, start a reading, send SIGTERM; return code, seconds, output."""
    process = subprocess.Popen(
        [sys.executable, "-u", "-c", _SERVING_PROCESS, str(file_s), str(drain_s), str(grace_s)],
        cwd=_REPO_ROOT,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        env={
            **os.environ,
            "TELEGRAM_BOT_ENABLED": "false",
            "TICK_SCHEDULER_ENABLED": "false",
            "DATABASE_URL": "",
            "DATABASE_URL_SUPERUSER": "",
            "DATABASE_URL_PLATFORM": "",
        },
    )
    lines: list[str] = []
    port_seen = threading.Event()
    port: list[int] = []

    def _pump() -> None:
        assert process.stdout is not None
        for line in process.stdout:
            lines.append(line)
            found = _PORT.search(line)
            if found:
                port.append(int(found.group(1)))
                port_seen.set()

    pump = threading.Thread(target=_pump, daemon=True)
    pump.start()
    try:
        assert port_seen.wait(60), "".join(lines)
        connection = socket.create_connection(("127.0.0.1", port[0]), timeout=10)
        connection.sendall(b"GET /_probe/reading HTTP/1.1\r\nHost: probe\r\n\r\n")
        assert b"200" in connection.recv(4096).split(b"\r\n", 1)[0], "".join(lines)
        if not tab_open:
            connection.close()
            time.sleep(0.5)
        sent = time.monotonic()
        process.send_signal(signal.SIGTERM)
        code = process.wait(timeout=60)
        took = time.monotonic() - sent
        if tab_open:
            connection.close()
    finally:
        if process.poll() is None:
            process.kill()
            process.wait()
    pump.join(10)
    return code, took, "".join(lines)


def _ended_as_a_stop(code: int) -> bool:
    """0, or death by the SIGTERM uvicorn raises again once it has shut down."""
    return code in (0, -signal.SIGTERM)


@pytest.mark.skipif(sys.platform == "win32", reason="SIGTERM handling is POSIX-only")
def test_a_reading_whose_tab_was_closed_is_awaited_by_the_lifespan() -> None:
    """Nothing holds a connection: uvicorn goes straight to the lifespan, which waits."""
    code, took, output = _stop_with_a_reading_in_flight(
        file_s=3, drain_s=1, grace_s=20, tab_open=False
    )
    print(f"exit code {code}, {took:.1f} s after SIGTERM")
    assert _ended_as_a_stop(code), output
    assert _WAITING in output, output
    assert _WRITTEN in output, output
    assert _CUT_OFF not in output, output
    assert took < 15, output


@pytest.mark.skipif(sys.platform == "win32", reason="SIGTERM handling is POSIX-only")
def test_an_open_stream_holds_the_drain_only_for_the_graceful_timeout() -> None:
    """The drain ends after its timeout; the lifespan then finds the reading in flight."""
    code, took, output = _stop_with_a_reading_in_flight(
        file_s=4, drain_s=1, grace_s=20, tab_open=True
    )
    print(f"exit code {code}, {took:.1f} s after SIGTERM")
    assert _ended_as_a_stop(code), output
    # The lifespan's own line proves the order: it ran while the reading was
    # still in flight, so the drain was cut by its timeout and did not wait
    # for the stream to end by itself.
    assert _WAITING in output, output
    assert _WRITTEN in output, output
    assert output.index(_WAITING) < output.index(_WRITTEN), output
    assert took < 15, output


@pytest.mark.skipif(sys.platform == "win32", reason="SIGTERM handling is POSIX-only")
def test_a_reading_that_outlasts_the_grace_does_not_hold_the_process() -> None:
    """The thread is still inside its call; the process ends all the same."""
    code, took, output = _stop_with_a_reading_in_flight(
        file_s=40, drain_s=1, grace_s=1, tab_open=False
    )
    print(f"exit code {code}, {took:.1f} s after SIGTERM")
    assert _ended_as_a_stop(code), output
    assert _CUT_OFF in output, output
    assert _WRITTEN not in output, output
    assert took < 15, output
