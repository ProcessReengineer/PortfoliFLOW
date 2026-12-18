# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (c) 2025-2026 Sönke Pinkernelle

"""Tests for the Shirley-Chat Server-Sent Events endpoint.

The SSE handler reads the user's stashed message, drives
``AIServiceCore.stream_response`` (mocked), and translates each
``StreamEvent`` to an SSE frame. These tests assert the wire shape
without needing a real LLM endpoint:

* The happy-path frame sequence (``message``, …, ``done``).
* The error path (an ``error`` event closes the stream).
* The chart-artefact path — a ``render_chart`` Plotly artefact
  (``chart_format="plotly"``) becomes a ``chart`` event carrying the
  figure spec; a legacy ``generate_chart`` PNG artefact still becomes
  a ``chart`` event carrying the ``data:`` src (ADR-0048).
* The case-write path (P-CS-5b) — a ``case_write`` stream event becomes a
  ``case_write`` SSE event carrying the write's fields, the Undo URL and the
  CSRF field name, never the model's acknowledgement (D-CS-B-114).
* The waiting path (ADR-0144 §4) — a ``turn_waiting`` stream event becomes a
  ``waiting`` SSE event whose data is the reason as plain text; an unknown
  reason yields nothing. The served ``chat.js`` carries the status line's
  listener and copy.
* The disconnect path (D-HS-3-14) — under HTTP spec versions 2.3 and 2.4, a
  client that disconnects stops the turn at its current ``await``: while it
  waits in the real turn gate (the place is given up), while the core streams,
  and before the turn starts. One receiver of the disconnect suffices, and a
  complete turn leaves no task behind.
* The auth gating (a request for someone else's turn returns 404).

The stop-token regression test exercises the ``_StopTokenStripper``
end-to-end: a fake stream that emits ``<|eom|>`` mid-response must not
leak the control token into the rendered SSE chunks.
"""

from __future__ import annotations

import asyncio
import os
import re
from collections.abc import AsyncGenerator, AsyncIterator
from contextlib import AsyncExitStack
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import pytest
import pytest_asyncio
from dotenv import load_dotenv
from httpx import ASGITransport, AsyncClient
from sqlalchemy import NullPool, text
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from core.tenant_constants import SENTINEL_TENANT_ID
from services.ai_models import Message, MessageRole
from services.ai_service_core import AIServiceCore, ResolvedLLM, StreamEvent
from services.turn_gate import GateStats, TurnKey, get_turn_gate
from services.password_hashing import hash_password
import web.routes.chat as chat_routes
from web.main import create_app
from web.routes.chat import _CHART_SPEC_BYTE_CAP
from web.settings import WebSettings

load_dotenv(Path(__file__).resolve().parents[2] / ".env")

DATABASE_URL = os.getenv("DATABASE_URL")
DATABASE_URL_SUPERUSER = os.getenv("DATABASE_URL_SUPERUSER")


def _require_db() -> None:
    if not DATABASE_URL or not DATABASE_URL_SUPERUSER:
        pytest.skip(
            "DATABASE_URL and DATABASE_URL_SUPERUSER must be set; skipping live-DB SSE chat tests.",
            allow_module_level=False,
        )


# ---------------------------------------------------------------------------
# Fake AIServiceCore — yields a scripted event sequence.
# ---------------------------------------------------------------------------


class _FakeCore:
    """Minimal stand-in for :class:`AIServiceCore` used by the SSE handler.

    The handler calls two methods: ``get_system_prompt()`` and
    ``stream_response()``.
    """

    def __init__(self, events: list[StreamEvent]) -> None:
        self._events = list(events)

    def get_system_prompt(self, prompt_name: str = "shirley") -> str:
        return ""

    async def stream_response(
        self,
        conversation: object,
        system_prompt: str = "",
        temperature: float = 0.7,
        tool_context: object = None,
        llm: object = None,
        turn_key: object = None,
    ) -> AsyncIterator[StreamEvent]:
        # The person the route keys the turn on (ADR-0144 §1).
        self.last_turn_key = turn_key
        # Mirror the real signature: the chat route now hands the
        # per-turn context to the core (ADR-0063). Record it so a test
        # can assert the route built it from the session.
        self.last_tool_context = tool_context
        # ADR-0112 §4b: the route resolves per turn and hands the
        # resolution in. Captured so tests can assert what drove it.
        self.last_llm = llm
        for event in self._events:
            yield event


@pytest_asyncio.fixture
async def fresh_superuser_engine() -> AsyncGenerator[AsyncEngine, None]:
    _require_db()
    engine = create_async_engine(DATABASE_URL_SUPERUSER, future=True, poolclass=NullPool)
    try:
        yield engine
    finally:
        await engine.dispose()


@pytest_asyncio.fixture
async def reset_schema(
    fresh_superuser_engine: AsyncEngine,
) -> AsyncGenerator[None, None]:
    """Truncate every domain table before AND after each test.

    The trailing TRUNCATE prevents ``sse@example.com`` from persisting
    in the dev database after the last test (sub-stream 3a, Task 2
    fix).
    """
    truncate_sql = text(
        "TRUNCATE TABLE data_upload_sheets, data_uploads, "
        "login_audit, sessions, audit_log, "
        "data_store_entries, users, tenants "
        "RESTART IDENTITY CASCADE"
    )
    async with fresh_superuser_engine.begin() as conn:
        await conn.execute(truncate_sql)
    try:
        yield
    finally:
        async with fresh_superuser_engine.begin() as conn:
            await conn.execute(truncate_sql)


@pytest_asyncio.fixture
async def seeded_user(
    fresh_superuser_engine: AsyncEngine,
    reset_schema: None,
) -> tuple[UUID, str, str]:
    plaintext = "correct-horse-battery-staple"
    user_id = uuid4()
    email = "sse@example.com"
    async with fresh_superuser_engine.begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO tenants (id, name, subdomain) VALUES (:id, :name, 'minathena-capital') "
                "ON CONFLICT (id) DO NOTHING"
            ),
            {"id": str(SENTINEL_TENANT_ID), "name": "Sentinel Tenant"},
        )
        await conn.execute(
            text(
                """
                INSERT INTO users
                    (id, tenant_id, email, password_hash,
                     roles, is_active)
                VALUES
                    (:id, :tid, :email, :hash, ARRAY['owner']::text[], TRUE)
                """
            ),
            {
                "id": str(user_id),
                "tid": str(SENTINEL_TENANT_ID),
                "email": email,
                "hash": hash_password(plaintext),
            },
        )
    return user_id, email, plaintext


@pytest_asyncio.fixture
async def web_client_factory(
    seeded_user: tuple[UUID, str, str],
):
    """Factory that yields a configured ``httpx.AsyncClient`` whose
    chat route is wired to a scripted ``_FakeCore``.

    Lifespans are stacked on a single ``AsyncExitStack`` so all
    resources tear down cleanly when the test ends, even when the
    test creates multiple clients.
    """
    settings = WebSettings(
        web_host="127.0.0.1",
        web_port=8000,
        session_cookie_name="portfoliflow_session",
        csrf_cookie_name="portfoliflow_csrf_pre_session",
        database_url=DATABASE_URL,
        database_url_superuser=DATABASE_URL_SUPERUSER,
        session_cookie_secure=False,
    )

    stack = AsyncExitStack()
    await stack.__aenter__()

    async def _make(events: list[StreamEvent]) -> AsyncClient:
        app = create_app(settings)
        await stack.enter_async_context(app.router.lifespan_context(app))
        # Lifespan does not own the fake core — attach the override
        # after startup so the chat route picks it up.
        app.state.ai_core = _FakeCore(events)
        transport = ASGITransport(app=app)
        client = AsyncClient(transport=transport, base_url="http://testserver")
        await stack.enter_async_context(client)
        return client

    try:
        yield _make
    finally:
        await stack.aclose()


async def _login_and_get_csrf(client: AsyncClient, email: str, password: str) -> str:
    get_response = await client.get("/login")
    csrf = get_response.cookies.get("portfoliflow_csrf_pre_session")
    assert csrf is not None
    await client.post(
        "/login",
        data={"email": email, "password": password, "csrf_token": csrf},
        follow_redirects=False,
    )
    # ADR-0051 retired ``GET /chat``; the embedded Shirley section on
    # ``/assistants`` now carries the session CSRF token in its
    # composer form.
    page = await client.get("/assistants", follow_redirects=False)
    match = re.search(r'name="csrf_token"\s+value="([^"]+)"', page.text)
    assert match is not None
    return match.group(1)


def _parse_sse_frames(text: str) -> list[tuple[str, str]]:
    """Decode an SSE response body into ``(event, data)`` pairs."""
    frames: list[tuple[str, str]] = []
    for raw in text.split("\n\n"):
        raw = raw.strip("\n")
        if not raw:
            continue
        event = "message"
        data_lines: list[str] = []
        for line in raw.split("\n"):
            if line.startswith("event: "):
                event = line[len("event: ") :]
            elif line.startswith("data: "):
                data_lines.append(line[len("data: ") :])
        frames.append((event, "\n".join(data_lines)))
    return frames


async def _open_turn(client: AsyncClient, csrf: str, message: str) -> str:
    """POST a chat message and return the freshly issued ``turn_id``."""
    response = await client.post(
        "/chat/messages",
        data={"message": message, "csrf_token": csrf},
        follow_redirects=False,
    )
    assert response.status_code == 200
    match = re.search(r'data-pf-sse-url="/chat/stream/([0-9a-f]+)"', response.text)
    assert match is not None, response.text
    return match.group(1)


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------


async def test_sse_happy_path_yields_message_then_done(
    web_client_factory: Any,
    seeded_user: tuple[UUID, str, str],
) -> None:
    _id, email, password = seeded_user
    fake_msg = Message(role=MessageRole.ASSISTANT, content="Hi there")
    events: list[StreamEvent] = [
        StreamEvent("chunk", {"text": "Hi "}),
        StreamEvent("chunk", {"text": "there"}),
        StreamEvent("stream_finished", {"message": fake_msg, "iterations": 0}),
    ]
    client = await web_client_factory(events)
    csrf = await _login_and_get_csrf(client, email, password)
    turn_id = await _open_turn(client, csrf, "hello")
    response = await client.get(f"/chat/stream/{turn_id}")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    frames = _parse_sse_frames(response.text)
    events_seen = [e for e, _ in frames]
    assert events_seen[:2] == ["message", "message"]
    assert "done" in events_seen
    assert "Hi " in response.text
    assert "there" in response.text


async def test_sse_strips_stop_tokens_from_chunks(
    web_client_factory: Any,
    seeded_user: tuple[UUID, str, str],
) -> None:
    """A stream that emits ``<|eom|>`` must not leak the control token
    into rendered SSE chunks (sub-stream 2c, Task 4 — Option A).
    """
    _id, email, password = seeded_user
    fake_msg = Message(role=MessageRole.ASSISTANT, content="hello world")
    events: list[StreamEvent] = [
        StreamEvent("chunk", {"text": "hello"}),
        StreamEvent("chunk", {"text": "<|eom|>"}),
        StreamEvent("chunk", {"text": " world"}),
        StreamEvent("stream_finished", {"message": fake_msg, "iterations": 0}),
    ]
    client = await web_client_factory(events)
    csrf = await _login_and_get_csrf(client, email, password)
    turn_id = await _open_turn(client, csrf, "hello")
    response = await client.get(f"/chat/stream/{turn_id}")
    assert response.status_code == 200
    # Neither the raw nor the html-escaped form may appear.
    assert "<|eom|>" not in response.text
    assert "&lt;|eom|&gt;" not in response.text
    # The benign payload survives.
    assert "hello" in response.text
    assert "world" in response.text


async def test_sse_error_event_closes_stream(
    web_client_factory: Any,
    seeded_user: tuple[UUID, str, str],
) -> None:
    _id, email, password = seeded_user
    events: list[StreamEvent] = [
        StreamEvent("error", {"message": "Boom!"}),
    ]
    client = await web_client_factory(events)
    csrf = await _login_and_get_csrf(client, email, password)
    turn_id = await _open_turn(client, csrf, "hello")
    response = await client.get(f"/chat/stream/{turn_id}")
    assert response.status_code == 200
    frames = _parse_sse_frames(response.text)
    events_seen = [e for e, _ in frames]
    assert "error" in events_seen
    assert events_seen[-1] == "done"
    assert "Boom!" in response.text


async def test_sse_keys_the_turn_on_the_session_and_shows_turn_waiting(
    web_client_factory: Any,
    seeded_user: tuple[UUID, str, str],
) -> None:
    """The turn is keyed on the session's person; ``turn_waiting`` is a ``waiting`` frame.

    ADR-0144 §1: the route passes ``TurnKey(tenant_id, user_id)``. ADR-0144
    §4: each ``turn_waiting`` becomes one ``waiting`` frame whose data is the
    reason as plain text, before the turn's own frames.
    """
    user_id, email, password = seeded_user
    fake_msg = Message(role=MessageRole.ASSISTANT, content="Hi")
    events: list[StreamEvent] = [
        StreamEvent("turn_waiting", {"reason": "own_turn"}),
        StreamEvent("turn_waiting", {"reason": "capacity"}),
        StreamEvent("chunk", {"text": "Hi"}),
        StreamEvent("stream_finished", {"message": fake_msg, "iterations": 0}),
    ]
    client = await web_client_factory(events)
    csrf = await _login_and_get_csrf(client, email, password)
    turn_id = await _open_turn(client, csrf, "hello")
    response = await client.get(f"/chat/stream/{turn_id}")

    assert response.status_code == 200
    frames = _parse_sse_frames(response.text)
    assert frames == [
        ("waiting", "own_turn"),
        ("waiting", "capacity"),
        ("message", "Hi"),
        ("done", fake_msg.id),
    ]
    fake = client._transport.app.state.ai_core  # type: ignore[attr-defined]
    assert fake.last_turn_key == TurnKey(tenant_id=SENTINEL_TENANT_ID, user_id=user_id)


async def test_sse_an_unknown_wait_reason_yields_no_frame(
    web_client_factory: Any,
    seeded_user: tuple[UUID, str, str],
) -> None:
    """A ``turn_waiting`` reason other than the two is ignored: no frame at all."""
    _id, email, password = seeded_user
    fake_msg = Message(role=MessageRole.ASSISTANT, content="Hi")
    events: list[StreamEvent] = [
        StreamEvent("turn_waiting", {"reason": "lunch"}),
        StreamEvent("turn_waiting", {}),
        StreamEvent("chunk", {"text": "Hi"}),
        StreamEvent("stream_finished", {"message": fake_msg, "iterations": 0}),
    ]
    client = await web_client_factory(events)
    csrf = await _login_and_get_csrf(client, email, password)
    turn_id = await _open_turn(client, csrf, "hello")
    response = await client.get(f"/chat/stream/{turn_id}")

    assert response.status_code == 200
    assert _parse_sse_frames(response.text) == [("message", "Hi"), ("done", fake_msg.id)]


async def test_the_chat_script_shows_the_waiting_line(
    web_client_factory: Any,
    seeded_user: tuple[UUID, str, str],
) -> None:
    """``chat.js`` is served with the ``waiting`` listener and both sentences (ADR-0144 §4)."""
    _id, email, password = seeded_user
    client = await web_client_factory([])
    await _login_and_get_csrf(client, email, password)

    response = await client.get("/static/js/chat.js")

    assert response.status_code == 200
    script = response.content.decode("utf-8")
    assert 'addEventListener("waiting"' in script
    assert "Shirley is still on your previous request — this one is next." in script
    assert "Shirley is busy with other requests — hold on." in script


# ---------------------------------------------------------------------------
# The disconnect path (D-HS-3-14) — driven at the ASGI level, because httpx's
# ASGI transport cannot disconnect mid-stream.
# ---------------------------------------------------------------------------


class _Wire:
    """The ASGI ``receive``/``send`` pair of one streamed GET whose client disconnects on demand.

    ``receive`` hands out the empty request body first. After
    :meth:`disconnect` every pending and every later call returns
    ``http.disconnect``, as uvicorn's does; with ``one_receiver`` the
    message goes to one caller only and every other call waits for good.
    """

    def __init__(self, *, one_receiver: bool = False) -> None:
        self._one_receiver = one_receiver
        self._inbox: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
        self._inbox.put_nowait({"type": "http.request", "body": b"", "more_body": False})
        self._gone = asyncio.Event()
        self.disconnects_delivered = 0
        self.bodies: list[bytes] = []
        self.frame_sent = asyncio.Event()

    async def receive(self) -> dict[str, Any]:
        if self._one_receiver or not self._inbox.empty():
            message = await self._inbox.get()
        else:
            await self._gone.wait()
            message = {"type": "http.disconnect"}
        if message["type"] == "http.disconnect":
            self.disconnects_delivered += 1
        return message

    async def send(self, message: dict[str, Any]) -> None:
        if message["type"] == "http.response.body":
            body = message.get("body", b"")
            self.bodies.append(body)
            if body:
                self.frame_sent.set()

    def disconnect(self) -> None:
        if self._one_receiver:
            self._inbox.put_nowait({"type": "http.disconnect"})
        else:
            self._gone.set()

    def frames(self) -> list[tuple[str, str]]:
        return _parse_sse_frames(b"".join(self.bodies).decode())


def _stream_scope(client: AsyncClient, turn_id: str, spec_version: str) -> dict[str, Any]:
    """The ASGI scope of ``GET /chat/stream/<turn_id>`` under ``spec_version``."""
    cookie = "; ".join(f"{c.name}={c.value}" for c in client.cookies.jar)
    path = f"/chat/stream/{turn_id}"
    return {
        "type": "http",
        "asgi": {"version": "3.0", "spec_version": spec_version},
        "http_version": "1.1",
        "method": "GET",
        "scheme": "http",
        "path": path,
        "raw_path": path.encode(),
        "root_path": "",
        "query_string": b"",
        "headers": [
            (b"host", b"testserver"),
            (b"accept", b"text/event-stream"),
            (b"cookie", cookie.encode()),
        ],
        "client": ("127.0.0.1", 50000),
        "server": ("testserver", 80),
    }


async def _open_streamed_turn(
    stack: AsyncExitStack,
    email: str,
    password: str,
    *,
    core: object = None,
) -> tuple[Any, AsyncClient, str]:
    """Start the app on a one-slot gate, sign in, open a turn; ``core`` replaces the real core."""
    settings = WebSettings(
        web_host="127.0.0.1",
        web_port=8000,
        session_cookie_name="portfoliflow_session",
        csrf_cookie_name="portfoliflow_csrf_pre_session",
        database_url=DATABASE_URL,
        database_url_superuser=DATABASE_URL_SUPERUSER,
        session_cookie_secure=False,
        ai_turn_concurrency_limit=1,
    )
    app = create_app(settings)
    await stack.enter_async_context(app.router.lifespan_context(app))
    if core is not None:
        app.state.ai_core = core
    client = AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver")
    await stack.enter_async_context(client)
    csrf = await _login_and_get_csrf(client, email, password)
    turn_id = await _open_turn(client, csrf, "hello")
    return app, client, turn_id


async def _finish(stream: asyncio.Task[None]) -> None:
    """Cancel ``stream`` if it still runs and wait for it."""
    if not stream.done():
        stream.cancel()
    await asyncio.gather(stream, return_exceptions=True)


class _BlockingCore:
    """A core stand-in whose turn streams ``first`` and then waits for good.

    Records whether its generator has ended.
    """

    def __init__(self) -> None:
        self.ended = asyncio.Event()

    def get_system_prompt(self, prompt_name: str = "shirley") -> str:
        return ""

    async def stream_response(
        self,
        conversation: object,
        system_prompt: str = "",
        temperature: float = 0.7,
        tool_context: object = None,
        llm: object = None,
        turn_key: object = None,
    ) -> AsyncIterator[StreamEvent]:
        try:
            yield StreamEvent("chunk", {"text": "first"})
            await asyncio.Event().wait()
            yield StreamEvent("chunk", {"text": "never"})
        finally:
            self.ended.set()


async def _assert_a_waiting_turn_is_released(
    email: str,
    password: str,
    monkeypatch: pytest.MonkeyPatch,
    spec_version: str,
    wire: _Wire,
) -> None:
    """Hold the one-slot gate, let the session's turn wait, disconnect, assert the release."""
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-env-openrouter")
    monkeypatch.setenv("SHIRLEY_MODEL", "anthropic/claude-sonnet-4.5")
    model_calls: list[ResolvedLLM] = []

    def _no_model(self: AIServiceCore, llm: ResolvedLLM) -> Any:
        model_calls.append(llm)
        raise AssertionError("the model call was reached")

    monkeypatch.setattr(AIServiceCore, "_make_async_client", _no_model)

    async with AsyncExitStack() as stack:
        app, client, turn_id = await _open_streamed_turn(stack, email, password)
        assert isinstance(app.state.ai_core, AIServiceCore)  # the real core, no fake
        gate = get_turn_gate()
        holder = gate.enqueue(TurnKey(tenant_id=SENTINEL_TENANT_ID, user_id=uuid4()))
        assert holder.admitted
        scope = _stream_scope(client, turn_id, spec_version)
        stream = asyncio.create_task(app(scope, wire.receive, wire.send))
        try:
            await asyncio.wait_for(wire.frame_sent.wait(), timeout=5)
            assert gate.stats() == GateStats(limit=1, running=1, waiting=1, keys=2)

            wire.disconnect()
            for _ in range(250):
                if gate.stats().waiting == 0:
                    break
                await asyncio.sleep(0.02)

            assert gate.stats() == GateStats(limit=1, running=1, waiting=0, keys=1)
            await asyncio.wait_for(stream, timeout=5)
            assert model_calls == []
            assert wire.frames() == [("waiting", "capacity")]
        finally:
            holder.release()
            await _finish(stream)


@pytest.mark.parametrize("spec_version", ["2.3", "2.4"])
async def test_a_waiting_turn_gives_up_its_gate_place_when_the_client_disconnects(
    seeded_user: tuple[UUID, str, str],
    monkeypatch: pytest.MonkeyPatch,
    spec_version: str,
) -> None:
    """F-2, D-HS-3-14: the real core, the real gate — a disconnect while waiting releases the place.

    The gate has one slot, and the test holds it with a ticket of its own
    under another person's key, so the session's turn waits for capacity and
    the model is never reached (its client factory would fail the test).
    The route's own disconnect waiter cancels the turn's step, and the
    cancellation reaches the core's wait in the gate, whose ``finally``
    releases the ticket. Under 2.4 that waiter is the only listener; under
    2.3 Starlette's ``StreamingResponse`` listens too, and either suffices.
    """
    _id, email, password = seeded_user
    await _assert_a_waiting_turn_is_released(email, password, monkeypatch, spec_version, _Wire())


async def test_one_receiver_of_the_disconnect_suffices(
    seeded_user: tuple[UUID, str, str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """D-HS-3-14: the disconnect handed to one ``receive`` caller only still releases the place.

    Under 2.3 Starlette's listener and the route's waiter both await
    ``receive``; the message reaches exactly one of them, and the turn stops
    either way — the route's comment at ``_watch_disconnect`` claims it.
    """
    _id, email, password = seeded_user
    wire = _Wire(one_receiver=True)
    await _assert_a_waiting_turn_is_released(email, password, monkeypatch, "2.3", wire)
    assert wire.disconnects_delivered == 1


@pytest.mark.parametrize("spec_version", ["2.3", "2.4"])
async def test_a_running_turn_stops_when_the_client_disconnects(
    seeded_user: tuple[UUID, str, str],
    monkeypatch: pytest.MonkeyPatch,
    spec_version: str,
) -> None:
    """D-HS-3-14: a disconnect while the core streams ends its generator, sends nothing more.

    No assistant or tool message of the turn reaches the session's history;
    the user message the POST appended stays.
    """
    _id, email, password = seeded_user
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-env-openrouter")
    monkeypatch.setenv("SHIRLEY_MODEL", "anthropic/claude-sonnet-4.5")
    core = _BlockingCore()
    wire = _Wire()

    async with AsyncExitStack() as stack:
        app, client, turn_id = await _open_streamed_turn(stack, email, password, core=core)
        stream = asyncio.create_task(
            app(_stream_scope(client, turn_id, spec_version), wire.receive, wire.send)
        )
        try:
            await asyncio.wait_for(wire.frame_sent.wait(), timeout=5)
            assert not core.ended.is_set()

            wire.disconnect()
            await asyncio.wait_for(stream, timeout=5)

            assert core.ended.is_set()
            assert wire.frames() == [("message", "first")]
            (conversation,) = app.state.chat_histories.values()
            assert [(m.role, m.content) for m in conversation.messages] == [
                (MessageRole.USER, "hello")
            ]
        finally:
            await _finish(stream)


@pytest.mark.parametrize("spec_version", ["2.3", "2.4"])
async def test_a_disconnect_before_the_turn_starts_never_reaches_the_core(
    seeded_user: tuple[UUID, str, str],
    monkeypatch: pytest.MonkeyPatch,
    spec_version: str,
) -> None:
    """D-HS-3-14: a disconnect while the brief is composed cancels it; no turn is enqueued.

    The real core: its ``stream_response`` is spied on, so a call would be
    recorded and a ticket would show in the gate's stats.
    """
    _id, email, password = seeded_user
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-env-openrouter")
    monkeypatch.setenv("SHIRLEY_MODEL", "anthropic/claude-sonnet-4.5")
    stream_calls: list[object] = []
    stream_response = AIServiceCore.stream_response

    def _spy(self: AIServiceCore, *args: Any, **kwargs: Any) -> Any:
        stream_calls.append(kwargs.get("turn_key"))
        return stream_response(self, *args, **kwargs)

    monkeypatch.setattr(AIServiceCore, "stream_response", _spy)
    reached = asyncio.Event()
    brief_cancelled: list[bool] = []

    async def _blocking_brief(request: object, session: object, base_prompt: str) -> str:
        reached.set()
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            brief_cancelled.append(True)
            raise
        return base_prompt

    monkeypatch.setattr(chat_routes, "_briefed_system_prompt", _blocking_brief)
    wire = _Wire()

    async with AsyncExitStack() as stack:
        app, client, turn_id = await _open_streamed_turn(stack, email, password)
        assert isinstance(app.state.ai_core, AIServiceCore)  # the real core, no fake
        before = get_turn_gate().stats()
        stream = asyncio.create_task(
            app(_stream_scope(client, turn_id, spec_version), wire.receive, wire.send)
        )
        try:
            await asyncio.wait_for(reached.wait(), timeout=5)

            wire.disconnect()
            await asyncio.wait_for(stream, timeout=5)

            assert brief_cancelled == [True]
            assert stream_calls == []
            assert get_turn_gate().stats() == before
            assert wire.frames() == []
        finally:
            await _finish(stream)


async def test_a_complete_turn_leaves_no_task_behind(
    web_client_factory: Any,
    seeded_user: tuple[UUID, str, str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """D-HS-3-14: the disconnect waiter and every step task end with the response."""
    _id, email, password = seeded_user
    waiters: list[str] = []
    watch = chat_routes._watch_disconnect

    async def _spy(request: Any) -> None:
        waiters.append("started")
        try:
            await watch(request)
        except asyncio.CancelledError:
            waiters.append("cancelled")
            raise

    monkeypatch.setattr(chat_routes, "_watch_disconnect", _spy)
    fake_msg = Message(role=MessageRole.ASSISTANT, content="Hi there")
    events: list[StreamEvent] = [
        StreamEvent("chunk", {"text": "Hi "}),
        StreamEvent("chunk", {"text": "there"}),
        StreamEvent("stream_finished", {"message": fake_msg, "iterations": 0}),
    ]
    client = await web_client_factory(events)
    csrf = await _login_and_get_csrf(client, email, password)
    turn_id = await _open_turn(client, csrf, "hello")
    before = asyncio.all_tasks()

    response = await client.get(f"/chat/stream/{turn_id}")

    assert response.status_code == 200
    assert _parse_sse_frames(response.text)[-1] == ("done", fake_msg.id)
    assert waiters == ["started", "cancelled"]
    assert asyncio.all_tasks() - before - {asyncio.current_task()} == set()


async def test_sse_plotly_chart_artifact_yields_chart_event(
    web_client_factory: Any,
    seeded_user: tuple[UUID, str, str],
) -> None:
    """A ``render_chart`` Plotly artefact streams the figure spec (ADR-0048)."""
    import json as _json

    _id, email, password = seeded_user
    fake_msg = Message(role=MessageRole.ASSISTANT, content="Done")
    spec = {
        "data": [{"type": "scatter", "x": [1], "y": [2]}],
        "layout": {"title": {"text": "NAV"}},
        "config": {"responsive": True},
    }
    events: list[StreamEvent] = [
        StreamEvent(
            "chart_artifact",
            {
                "chart_format": "plotly",
                "image_base64": "",
                "spec": spec,
                "caption": "NAV chart",
            },
        ),
        StreamEvent("stream_finished", {"message": fake_msg, "iterations": 0}),
    ]
    client = await web_client_factory(events)
    csrf = await _login_and_get_csrf(client, email, password)
    turn_id = await _open_turn(client, csrf, "chart please")
    response = await client.get(f"/chat/stream/{turn_id}")
    assert response.status_code == 200
    frames = _parse_sse_frames(response.text)
    chart_frames = [f for f in frames if f[0] == "chart"]
    assert len(chart_frames) == 1
    payload = _json.loads(chart_frames[0][1])
    assert payload["chart_format"] == "plotly"
    assert payload["spec"] == spec
    assert payload["caption"] == "NAV chart"
    # The interactive spec never reaches the wire as a PNG data URI.
    assert "data:image/png" not in chart_frames[0][1]
    # ADR-0114: the archived spec's handle rides along, so the live figure can
    # offer Keep. Same ``chart`` event — one additive payload key.
    assert len(payload["artifact_id"]) == 12


async def test_sse_case_write_yields_a_case_write_event(
    web_client_factory: Any,
    seeded_user: tuple[UUID, str, str],
) -> None:
    """CS5b-01 (D-CS-B-114): the write's fields plus undo_url; no llm_response on the wire."""
    import json as _json

    _id, email, password = seeded_user
    fake_msg = Message(role=MessageRole.ASSISTANT, content="Added.")
    write = {
        "case_id": "8f1c3c1e-0000-4000-8000-000000000031",
        "badge": "CASE-0031",
        "kind": "point",
        "summary": "Ask the GP for the gate terms",
        "href": "/cases/8f1c3c1e-0000-4000-8000-000000000031#cs-points",
        "undo": {
            "kind": "point",
            "row_id": "8f1c3c1e-0000-4000-8000-0000000000a1",
            "case_id": "8f1c3c1e-0000-4000-8000-000000000031",
        },
    }
    events: list[StreamEvent] = [
        StreamEvent("tool_called", {"name": "case_add", "arguments": "{}", "tool_call_id": "c1"}),
        StreamEvent("case_write", write),
        StreamEvent("tool_completed", {"name": "case_add", "result": "ok", "tool_call_id": "c1"}),
        StreamEvent("stream_finished", {"message": fake_msg, "iterations": 1}),
    ]
    client = await web_client_factory(events)
    csrf = await _login_and_get_csrf(client, email, password)
    turn_id = await _open_turn(client, csrf, "add a point")
    response = await client.get(f"/chat/stream/{turn_id}")
    assert response.status_code == 200
    frames = _parse_sse_frames(response.text)
    names = [name for name, _ in frames]
    assert names.index("tool_called") < names.index("case_write") < names.index("tool_completed")
    (data,) = [data for name, data in frames if name == "case_write"]
    payload = _json.loads(data)
    assert payload == {**write, "undo_url": "/api/chat/case-write/undo", "csrf_field": "csrf_token"}
    assert "llm_response" not in payload
    assert "__artifact__" not in payload


async def test_sse_png_chart_artifact_still_yields_chart_event(
    web_client_factory: Any,
    seeded_user: tuple[UUID, str, str],
) -> None:
    """A legacy ``generate_chart`` PNG artefact still streams a ``data:`` src.

    Defensive coexistence path: the web assistant uses ``render_chart``,
    but a ``generate_chart`` PNG envelope must never silently break the stream.
    """
    import json as _json

    _id, email, password = seeded_user
    fake_msg = Message(role=MessageRole.ASSISTANT, content="Done")
    events: list[StreamEvent] = [
        StreamEvent(
            "chart_artifact",
            {
                "chart_format": "png",
                "image_base64": "AAAA",
                "spec": None,
                "caption": "Test chart",
            },
        ),
        StreamEvent("stream_finished", {"message": fake_msg, "iterations": 0}),
    ]
    client = await web_client_factory(events)
    csrf = await _login_and_get_csrf(client, email, password)
    turn_id = await _open_turn(client, csrf, "chart please")
    response = await client.get(f"/chat/stream/{turn_id}")
    assert response.status_code == 200
    frames = _parse_sse_frames(response.text)
    chart_frames = [f for f in frames if f[0] == "chart"]
    assert len(chart_frames) == 1
    payload = _json.loads(chart_frames[0][1])
    assert payload["chart_format"] == "png"
    assert payload["src"] == "data:image/png;base64,AAAA"
    assert payload["caption"] == "Test chart"
    # The PNG branch is not archived (ADR-0114 §Follow-ups), so it carries no
    # handle and the browser offers no pin for it.
    assert "artifact_id" not in payload


async def test_sse_oversized_plotly_spec_streams_without_a_pin_handle(
    web_client_factory: Any,
    seeded_user: tuple[UUID, str, str],
) -> None:
    """Over the archival cap: the figure still streams, but carries no handle.

    ADR-0114 §3 — degrade, never refuse the live render. The empty
    ``artifact_id`` is what suppresses the pin affordance client-side.
    """
    import json as _json

    _id, email, password = seeded_user
    fake_msg = Message(role=MessageRole.ASSISTANT, content="A big one.")
    spec = {"data": [], "layout": {"title": "x" * (_CHART_SPEC_BYTE_CAP + 10)}}
    events: list[StreamEvent] = [
        StreamEvent(
            "chart_artifact",
            {
                "chart_format": "plotly",
                "image_base64": "",
                "spec": spec,
                "caption": "Everything, all at once",
            },
        ),
        StreamEvent("stream_finished", {"message": fake_msg, "iterations": 0}),
    ]
    client = await web_client_factory(events)
    csrf = await _login_and_get_csrf(client, email, password)
    turn_id = await _open_turn(client, csrf, "the whole book please")
    response = await client.get(f"/chat/stream/{turn_id}")
    assert response.status_code == 200
    frames = _parse_sse_frames(response.text)
    chart_frames = [f for f in frames if f[0] == "chart"]
    assert len(chart_frames) == 1
    payload = _json.loads(chart_frames[0][1])
    assert payload["spec"] == spec  # unchanged on the wire
    assert payload["artifact_id"] == ""


async def test_sse_unknown_turn_returns_404(
    web_client_factory: Any,
    seeded_user: tuple[UUID, str, str],
) -> None:
    _id, email, password = seeded_user
    client = await web_client_factory([])
    await _login_and_get_csrf(client, email, password)
    response = await client.get("/chat/stream/" + "0" * 32)
    assert response.status_code == 404


async def test_sse_unauthenticated_redirects(
    web_client_factory: Any,
) -> None:
    client = await web_client_factory([])
    response = await client.get("/chat/stream/" + "0" * 32, follow_redirects=False)
    assert response.status_code == 303
    assert response.headers["location"] == "/login"
