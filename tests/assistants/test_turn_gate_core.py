# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (c) 2025-2026 Sönke Pinkernelle

"""The turn gate through :meth:`AIServiceCore.stream_response` (ADR-0144 §1–§4, §9).

Drives real turns of the core against a scripted completion client — the
characterization harness's pattern of patching ``_make_async_client`` — so
each turn can be held inside its completion call while others start. Pins
the ``turn_waiting`` event, per-key order, the ceiling, thread-free waiting
(no executor starvation), abandonment, and isolation at the tool boundary:
two tenants' turns interleaved inside their tools.

No database and no network.
"""

from __future__ import annotations

import asyncio
import gc
import threading
from collections.abc import AsyncIterator, Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import UUID, uuid4

import pytest

from services.ai_models import Conversation, Message, MessageRole
from services.ai_service_core import AIServiceCore, ResolvedLLM, StreamEvent
from services.tool_classes import ToolClass
from services.tool_registry import ToolRegistry
from services.tools._tool_context import (
    ToolExecutionContext,
    get_tool_data,
    resolve_tenant_id,
    store_tool_data,
)
from services.turn_gate import GateStats, TurnKey, configure_turn_gate, get_turn_gate
from services.turn_state import TurnState, current_turn_state

_NO_PARAMS: dict[str, Any] = {"type": "object", "properties": {}, "required": []}
_TENANT = uuid4()

Reply = Callable[[], AsyncIterator[Any]]


def _text(text: str = "ok") -> Reply:
    """A completion that streams ``text`` and stops."""

    async def _stream() -> AsyncIterator[Any]:
        delta = SimpleNamespace(content=text, tool_calls=None)
        yield SimpleNamespace(choices=[SimpleNamespace(delta=delta, finish_reason="stop")])

    return _stream


def _tool_call(name: str) -> Reply:
    """A completion that calls the tool ``name`` with no arguments."""

    async def _stream() -> AsyncIterator[Any]:
        call = SimpleNamespace(
            index=0, id="call_1", function=SimpleNamespace(name=name, arguments="{}")
        )
        delta = SimpleNamespace(content=None, tool_calls=[call])
        yield SimpleNamespace(choices=[SimpleNamespace(delta=delta, finish_reason="tool_calls")])

    return _stream


class _Script:
    """One turn's scripted completions; ``hold`` keeps its first call open."""

    def __init__(self, *replies: Reply, hold: bool = False) -> None:
        self.replies = list(replies)
        self.started = asyncio.Event()
        self.hold = asyncio.Event()
        if not hold:
            self.hold.set()

    def client(self) -> MagicMock:
        async def _create(**_kwargs: Any) -> AsyncIterator[Any]:
            self.started.set()
            await self.hold.wait()
            return self.replies.pop(0)()

        client = MagicMock()
        client.chat.completions.create = _create
        client.close = AsyncMock()
        return client


def _llm(name: str) -> ResolvedLLM:
    """A resolution whose model names the script that answers it."""
    return ResolvedLLM(base_url="https://example.invalid", api_key="k", model=name)


def _conv() -> Conversation:
    conv = Conversation()
    conv.add_message(Message(role=MessageRole.USER, content="go"))
    return conv


def _key() -> TurnKey:
    return TurnKey(tenant_id=_TENANT, user_id=uuid4())


def _types(events: list[StreamEvent]) -> list[str]:
    return [event.event_type for event in events]


@contextmanager
def _scripted(
    core: AIServiceCore,
    scripts: dict[str, _Script],
    registry: ToolRegistry | None = None,
) -> Iterator[None]:
    """Answer each turn from the script its model names, on ``registry``."""
    with (
        patch.object(
            core, "_make_async_client", side_effect=lambda llm: scripts[llm.model].client()
        ),
        patch(
            "services.tool_registry.get_tool_registry",
            return_value=registry if registry is not None else ToolRegistry(),
        ),
    ):
        yield


async def _run(
    core: AIServiceCore, name: str, key: TurnKey | None, sink: list[StreamEvent]
) -> None:
    async for event in core.stream_response(_conv(), "", llm=_llm(name), turn_key=key):
        sink.append(event)


def _assert_gate_empty() -> None:
    stats = get_turn_gate().stats()
    assert (stats.running, stats.waiting, stats.keys) == (0, 0, 0)
    assert current_turn_state() is None


@pytest.fixture
def core() -> AIServiceCore:
    """Built before any registry patch: the first core imports the tool modules."""
    return AIServiceCore()


# ---------------------------------------------------------------------------
# An unobstructed turn
# ---------------------------------------------------------------------------


async def test_an_unobstructed_turn_yields_no_turn_waiting(core: AIServiceCore) -> None:
    """Admitted at once: the event sequence is what it was before the gate."""
    events: list[StreamEvent] = []
    with _scripted(core, {"t": _Script(_text("hi"))}):
        await _run(core, "t", _key(), events)

    assert _types(events) == ["chunk", "stream_finished"]
    _assert_gate_empty()


# ---------------------------------------------------------------------------
# Order
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("keyed", [True, False], ids=["same-key", "keyless"])
async def test_turns_of_one_key_do_not_overlap(core: AIServiceCore, keyed: bool) -> None:
    """The second turn waits as ``own_turn`` and starts only after the first ended.

    Keyless turns share one key (ADR-0144 §1.3), so they behave alike.
    """
    key = _key() if keyed else None
    first, second = _Script(_text("a"), hold=True), _Script(_text("b"))
    first_events: list[StreamEvent] = []
    with _scripted(core, {"first": first, "second": second}):
        first_task = asyncio.create_task(_run(core, "first", key, first_events))
        await asyncio.wait_for(first.started.wait(), timeout=1)

        turn = core.stream_response(_conv(), "", llm=_llm("second"), turn_key=key)
        waiting = await anext(turn)
        assert (waiting.event_type, waiting.payload) == ("turn_waiting", {"reason": "own_turn"})
        assert not second.started.is_set()

        first.hold.set()
        await asyncio.wait_for(first_task, timeout=1)
        rest = [event async for event in turn]

    assert _types(first_events) == ["chunk", "stream_finished"]
    assert _types(rest) == ["chunk", "stream_finished"]
    _assert_gate_empty()


async def test_turns_of_different_keys_overlap(core: AIServiceCore) -> None:
    """A second person's turn runs to its end while the first is still running."""
    first, second = _Script(_text("a"), hold=True), _Script(_text("b"))
    first_events: list[StreamEvent] = []
    second_events: list[StreamEvent] = []
    with _scripted(core, {"first": first, "second": second}):
        first_task = asyncio.create_task(_run(core, "first", _key(), first_events))
        await asyncio.wait_for(first.started.wait(), timeout=1)

        await asyncio.wait_for(_run(core, "second", _key(), second_events), timeout=1)
        assert not first_task.done()

        first.hold.set()
        await asyncio.wait_for(first_task, timeout=1)

    assert _types(second_events) == ["chunk", "stream_finished"]
    assert _types(first_events) == ["chunk", "stream_finished"]
    _assert_gate_empty()


# ---------------------------------------------------------------------------
# The ceiling
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("limit", [1, 2, 3])
async def test_turn_n_plus_one_waits_for_capacity(core: AIServiceCore, limit: int) -> None:
    """With ``limit`` turns running, the next person's turn waits for a slot."""
    configure_turn_gate(limit)
    running = {f"r{i}": _Script(_text(), hold=True) for i in range(limit)}
    extra = _Script(_text("late"))
    sinks: dict[str, list[StreamEvent]] = {name: [] for name in running}
    with _scripted(core, {**running, "extra": extra}):
        tasks = {
            name: asyncio.create_task(_run(core, name, _key(), sinks[name])) for name in running
        }
        for script in running.values():
            await asyncio.wait_for(script.started.wait(), timeout=1)

        turn = core.stream_response(_conv(), "", llm=_llm("extra"), turn_key=_key())
        waiting = await anext(turn)
        assert (waiting.event_type, waiting.payload) == ("turn_waiting", {"reason": "capacity"})
        assert not extra.started.is_set()
        assert get_turn_gate().stats() == GateStats(
            limit=limit, running=limit, waiting=1, keys=limit + 1
        )

        running["r0"].hold.set()
        await asyncio.wait_for(tasks["r0"], timeout=1)
        rest = [event async for event in turn]
        for script in running.values():
            script.hold.set()
        await asyncio.wait_for(asyncio.gather(*tasks.values()), timeout=1)

    assert _types(rest) == ["chunk", "stream_finished"]
    _assert_gate_empty()


async def test_each_reason_is_reported_once(core: AIServiceCore) -> None:
    """Behind its own turn, then behind the ceiling: one event per reason, in order."""
    configure_turn_gate(1)
    key = _key()
    own, other, late = (
        _Script(_text(), hold=True),
        _Script(_text(), hold=True),
        _Script(_text()),
    )
    with _scripted(core, {"own": own, "other": other, "late": late}):
        own_task = asyncio.create_task(_run(core, "own", key, []))
        await asyncio.wait_for(own.started.wait(), timeout=1)
        other_task = asyncio.create_task(_run(core, "other", _key(), []))
        for _ in range(10):
            await asyncio.sleep(0)

        late_events: list[StreamEvent] = []
        late_task = asyncio.create_task(_run(core, "late", key, late_events))
        for _ in range(10):
            await asyncio.sleep(0)
        own.hold.set()  # "late" now heads its key, behind "other" for the slot
        await asyncio.wait_for(own_task, timeout=1)
        for _ in range(10):
            await asyncio.sleep(0)
        other.hold.set()
        await asyncio.wait_for(asyncio.gather(other_task, late_task), timeout=1)

    assert [event.payload for event in late_events[:2]] == [
        {"reason": "own_turn"},
        {"reason": "capacity"},
    ]
    assert _types(late_events) == ["turn_waiting", "turn_waiting", "chunk", "stream_finished"]
    _assert_gate_empty()


# ---------------------------------------------------------------------------
# No starvation (ADR-0144, finding 4)
# ---------------------------------------------------------------------------


def test_waiting_turns_hold_no_executor_thread(core: AIServiceCore) -> None:
    """More waiting turns than executor workers do not block the running turn's tool.

    With two workers and four waiting turns, a wait that parked a thread
    would leave no worker for the running turn's ``asyncio.to_thread`` tool
    call, and nothing would ever finish.
    """
    configure_turn_gate(1)
    tool_ran = threading.Event()

    def probe() -> str:
        tool_ran.set()
        return "ok"

    registry = ToolRegistry()
    registry.register_tool(
        name="probe",
        function=probe,
        description="probe",
        parameters=_NO_PARAMS,
        tool_class=ToolClass.READ_INTERNAL,
    )
    running = _Script(_tool_call("probe"), _text("done"), hold=True)
    waiters = {f"w{i}": _Script(_text()) for i in range(4)}
    sinks: dict[str, list[StreamEvent]] = {name: [] for name in ["running", *waiters]}

    async def _scenario() -> GateStats:
        executor = ThreadPoolExecutor(max_workers=2)
        asyncio.get_running_loop().set_default_executor(executor)
        tasks = [asyncio.create_task(_run(core, "running", _key(), sinks["running"]))]
        await asyncio.wait_for(running.started.wait(), timeout=1)
        tasks += [asyncio.create_task(_run(core, name, _key(), sinks[name])) for name in waiters]
        for _ in range(50):
            if get_turn_gate().stats().waiting == len(waiters):
                break
            await asyncio.sleep(0)
        stats = get_turn_gate().stats()
        running.hold.set()
        await asyncio.wait_for(asyncio.gather(*tasks), timeout=10)
        return stats

    with _scripted(core, {"running": running, **waiters}, registry):
        before = asyncio.run(_scenario())

    assert before == GateStats(limit=1, running=1, waiting=4, keys=5)
    assert tool_ran.is_set()
    assert "tool_completed" in _types(sinks["running"])
    assert all(events[-1].event_type == "stream_finished" for events in sinks.values())
    _assert_gate_empty()


# ---------------------------------------------------------------------------
# Abandonment
# ---------------------------------------------------------------------------


async def test_aclose_on_a_waiting_turn_leaves_the_gate(core: AIServiceCore) -> None:
    """A consumer that closes a waiting turn takes its place out of the queue."""
    key = _key()
    holder = get_turn_gate().enqueue(key)
    script = _Script(_text())
    with _scripted(core, {"t": script}):
        turn = core.stream_response(_conv(), "", llm=_llm("t"), turn_key=key)
        assert (await anext(turn)).event_type == "turn_waiting"
        await turn.aclose()

    assert get_turn_gate().stats() == GateStats(limit=4, running=1, waiting=0, keys=1)
    holder.release()
    assert not script.started.is_set()
    _assert_gate_empty()


async def test_cancelling_a_waiting_turn_leaves_the_gate(core: AIServiceCore) -> None:
    """A task cancelled while its turn awaits admission releases the place."""
    key = _key()
    holder = get_turn_gate().enqueue(key)
    script = _Script(_text())
    seen = asyncio.Event()

    async def _consume() -> None:
        async for _event in core.stream_response(_conv(), "", llm=_llm("t"), turn_key=key):
            seen.set()

    with _scripted(core, {"t": script}):
        task = asyncio.create_task(_consume())
        await asyncio.wait_for(seen.wait(), timeout=1)
        await asyncio.sleep(0)  # the task now awaits the gate
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    assert get_turn_gate().stats() == GateStats(limit=4, running=1, waiting=0, keys=1)
    holder.release()
    assert not script.started.is_set()
    _assert_gate_empty()


async def test_a_dropped_waiting_turn_leaves_the_gate(core: AIServiceCore) -> None:
    """An unclosed generator is finalised by the loop, and its place is released."""
    key = _key()
    holder = get_turn_gate().enqueue(key)
    script = _Script(_text())
    loop = asyncio.get_running_loop()
    loop_errors: list[dict[str, Any]] = []
    previous_handler = loop.get_exception_handler()
    loop.set_exception_handler(lambda _loop, ctx: loop_errors.append(ctx))
    try:
        with _scripted(core, {"t": script}):
            turn = core.stream_response(_conv(), "", llm=_llm("t"), turn_key=key)
            assert (await anext(turn)).event_type == "turn_waiting"
            del turn
            for _ in range(10):
                gc.collect()
                await asyncio.sleep(0)
    finally:
        loop.set_exception_handler(previous_handler)

    assert loop_errors == []
    assert get_turn_gate().stats() == GateStats(limit=4, running=1, waiting=0, keys=1)
    holder.release()
    assert not script.started.is_set()
    _assert_gate_empty()


# ---------------------------------------------------------------------------
# Isolation at the tool boundary (ADR-0144 §9, first bullet)
# ---------------------------------------------------------------------------


async def test_two_tenants_turns_interleaved_inside_tools_stay_isolated(
    core: AIServiceCore,
) -> None:
    """Two tenants' turns, each inside a tool while the other runs, share nothing.

    Turn A has no allowlist and calls ``probe``, ``fetch_untrusted``,
    ``write_internal``. Turn B is limited to ``probe`` and ``write_internal``
    and calls ``probe``, ``write_internal``, ``fetch_untrusted``. Both sit in
    ``probe`` at the same time; B's ``write_internal`` then stays inside the
    tool until A's untrusted fetch has run and locked A's turn. Neither turn
    resolves the other's tenant, sees the other's data handle, or inherits the
    other's locked classes or allowlist.
    """
    tenant_a, tenant_b = uuid4(), uuid4()
    other = {tenant_a: tenant_b, tenant_b: tenant_a}
    entered = {tenant_a: threading.Event(), tenant_b: threading.Event()}
    go = threading.Event()
    fetched = threading.Event()
    record_lock = threading.Lock()
    handles: dict[UUID, str] = {}
    states: dict[UUID, TurnState | None] = {}
    seen: dict[UUID, dict[str, Any]] = {}
    fetch_tenants: list[UUID] = []
    write_tenants: list[UUID] = []

    def probe() -> str:
        tenant = resolve_tenant_id()
        handle = store_tool_data({"tenant": str(tenant)})
        with record_lock:
            handles[tenant] = handle
            states[tenant] = current_turn_state()
        entered[tenant].set()
        if not go.wait(timeout=10):
            raise TimeoutError("probe was never released")
        with record_lock:
            other_handle = handles[other[tenant]]
        seen[tenant] = {
            "tenant_after_wait": resolve_tenant_id(),
            "own": get_tool_data(handle),
            "other": get_tool_data(other_handle),
        }
        return f"probe-{tenant}"

    def fetch_untrusted() -> str:
        fetch_tenants.append(resolve_tenant_id())
        fetched.set()
        return "fetched-content"

    def write_internal() -> str:
        if not fetched.wait(timeout=10):
            raise TimeoutError("the untrusted fetch never ran")
        write_tenants.append(resolve_tenant_id())
        return "write-ok"

    registry = ToolRegistry()
    for name, function, tool_class in (
        ("probe", probe, ToolClass.READ_INTERNAL),
        ("fetch_untrusted", fetch_untrusted, ToolClass.READ_EXTERNAL_UNTRUSTED),
        ("write_internal", write_internal, ToolClass.WRITE_INTERNAL),
    ):
        registry.register_tool(
            name=name,
            function=function,
            description=name,
            parameters=_NO_PARAMS,
            tool_class=tool_class,
            wraps_result_as_untrusted=tool_class is ToolClass.READ_EXTERNAL_UNTRUSTED,
        )

    scripts = {
        "a": _Script(
            _tool_call("probe"),
            _tool_call("fetch_untrusted"),
            _tool_call("write_internal"),
            _text("a"),
        ),
        "b": _Script(
            _tool_call("probe"),
            _tool_call("write_internal"),
            _tool_call("fetch_untrusted"),
            _text("b"),
        ),
    }
    allowlists: dict[str, frozenset[str] | None] = {
        "a": None,
        "b": frozenset({"probe", "write_internal"}),
    }
    tenants = {"a": tenant_a, "b": tenant_b}
    sinks: dict[str, list[StreamEvent]] = {"a": [], "b": []}

    async def _turn(name: str) -> None:
        tenant = tenants[name]
        async for event in core.stream_response(
            _conv(),
            "",
            tool_context=ToolExecutionContext(
                tenant_id=tenant, database_url="postgresql+asyncpg://localhost/unused"
            ),
            llm=_llm(name),
            tool_names=allowlists[name],
            turn_key=TurnKey(tenant_id=tenant, user_id=uuid4()),
        ):
            sinks[name].append(event)

    with _scripted(core, scripts, registry):
        tasks = [asyncio.create_task(_turn(name)) for name in ("a", "b")]
        try:
            for tenant in (tenant_a, tenant_b):
                assert await asyncio.to_thread(entered[tenant].wait, 5)
            # Both turns are inside ``probe`` now, each with its own state bound.
            assert get_turn_gate().stats() == GateStats(limit=4, running=2, waiting=0, keys=2)
        finally:
            go.set()
        await asyncio.wait_for(asyncio.gather(*tasks), timeout=10)

    def _results(name: str) -> list[str]:
        return [e.payload["result"] for e in sinks[name] if e.event_type == "tool_completed"]

    for name in ("a", "b"):
        assert "turn_waiting" not in _types(sinks[name])
        assert _types(sinks[name])[-1] == "stream_finished"

    # Tenant and data handles: each turn's own, before and after the other ran.
    assert states[tenant_a] is not None
    assert states[tenant_a] is not states[tenant_b]
    for tenant in (tenant_a, tenant_b):
        assert seen[tenant]["tenant_after_wait"] == tenant
        assert seen[tenant]["own"] == {"tenant": str(tenant)}
        assert seen[tenant]["other"] is None

    # Locked classes: A's fetch locks A's write and leaves B's write alone.
    results_a, results_b = _results("a"), _results("b")
    assert results_a[0] == f"probe-{tenant_a}"
    assert results_a[1].startswith("<external_content ")
    assert "locked for the remainder of this turn" in results_a[2]
    assert results_b[0] == f"probe-{tenant_b}"
    assert results_b[1] == "write-ok"
    assert write_tenants == [tenant_b]

    # Allowlist: B's refuses the fetch that A, with none, ran.
    assert results_b[2].startswith("Tool 'fetch_untrusted' is not offered on this turn")
    assert fetch_tenants == [tenant_a]
    _assert_gate_empty()
