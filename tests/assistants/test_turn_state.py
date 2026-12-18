# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (c) 2025-2026 Sönke Pinkernelle

"""The per-turn state lives with the turn (ADR-0144 §5, §6).

Pins :mod:`services.turn_state` and the three seams that read it: the
registry's gating (:meth:`~services.tool_registry.ToolRegistry.execute_tool`),
the tool-execution context and data cache
(:mod:`services.tools._tool_context`) and the async bridge
(:mod:`services.tools._async_bridge`). Also the fail-closed rule outside a
turn and the structural guarantees: no module-level per-turn state, no gating
attributes on the registry, no bracket calls in the core.

No database and no network: the one test that drives the core mocks the
completion endpoint with ``httpx_mock``.
"""

from __future__ import annotations

import asyncio
import gc
import inspect
import logging
import threading
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from typing import Any
from unittest.mock import patch
from uuid import UUID, uuid4

import pytest

from services.ai_models import Conversation, Message, MessageRole
from services.ai_service_core import AIServiceCore, ResolvedLLM
from services.tool_classes import ToolClass
from services.tool_registry import ToolRegistry
from services.turn_gate import get_turn_gate
from services.tools import _tool_context
from services.tools._async_bridge import run_async_in_fresh_loop
from services.tools._tool_context import (
    ToolExecutionContext,
    get_tool_context,
    get_tool_data,
    resolve_tenant_id,
    store_tool_data,
)
from services.turn_state import TurnState, current_turn_state, run_in_turn, turn_scope
from tests.fixtures.openrouter_responses import SINGLE_TOOL_CALL_RESPONSE
from tests.fixtures.sse_helpers import encode_sse_events

_DB_URL = "postgresql+asyncpg://localhost/unused"
_BASE_URL = "https://openrouter.ai/api/v1"
_LLM = ResolvedLLM(base_url=_BASE_URL, api_key="sk-test-key", model="test/model")
_NO_PARAMS: dict[str, Any] = {"type": "object", "properties": {}, "required": []}


def _outside_refusal(name: str, tool_class: ToolClass) -> str:
    return (
        f"Tool '{name}' (class={tool_class.value}) was not executed: "
        "WRITE_INTERNAL / EXTERNAL_EFFECT tools run only inside a turn (ADR-0144)."
    )


class _Calls:
    """Counts how often each tool function ran."""

    def __init__(self) -> None:
        self.counts: dict[str, int] = {}
        self._lock = threading.Lock()

    def tool(self, name: str, result: str) -> Callable[[], str]:
        def _fn() -> str:
            with self._lock:
                self.counts[name] = self.counts.get(name, 0) + 1
            return result

        return _fn


def _registry(calls: _Calls) -> ToolRegistry:
    """A fresh registry with one tool per class."""
    reg = ToolRegistry()
    for name, tool_class, result in (
        ("read_internal", ToolClass.READ_INTERNAL, "internal-ok"),
        ("fetch_untrusted", ToolClass.READ_EXTERNAL_UNTRUSTED, "fetched-content"),
        ("write_internal", ToolClass.WRITE_INTERNAL, "write-ok"),
        ("external_effect", ToolClass.EXTERNAL_EFFECT, "effect-ok"),
    ):
        reg.register_tool(
            name=name,
            function=calls.tool(name, result),
            description=name,
            parameters=_NO_PARAMS,
            tool_class=tool_class,
            wraps_result_as_untrusted=tool_class is ToolClass.READ_EXTERNAL_UNTRUSTED,
        )
    return reg


def _state(tenant_id: UUID | None = None, **kwargs: Any) -> TurnState:
    context = (
        ToolExecutionContext(tenant_id=tenant_id, database_url=_DB_URL)
        if tenant_id is not None
        else None
    )
    return TurnState(tool_context=context, turn_open=True, **kwargs)


def _run_pair(
    states: tuple[TurnState, TurnState], body: Callable[[int], dict[str, Any]]
) -> list[dict[str, Any]]:
    """Run ``body(i)`` inside ``run_in_turn(states[i], ...)`` on two threads at once."""
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(run_in_turn, states[i], body, i) for i in (0, 1)]
        return [future.result(timeout=30) for future in futures]


# ---------------------------------------------------------------------------
# 1, 2 — two turns, side by side
# ---------------------------------------------------------------------------


def test_two_states_do_not_see_each_other() -> None:
    """Tenant, data handles and locked classes stay with their own state."""
    calls = _Calls()
    reg = _registry(calls)
    tenants = (uuid4(), uuid4())
    states = (_state(tenants[0]), _state(tenants[1]))
    barrier = threading.Barrier(2, timeout=10)
    handles: dict[int, str] = {}

    def body(i: int) -> dict[str, Any]:
        seen: dict[str, Any] = {}
        barrier.wait()
        seen["tenant"] = resolve_tenant_id()
        handles[i] = store_tool_data({"turn": i})
        barrier.wait()
        seen["own"] = get_tool_data(handles[i])
        seen["other"] = get_tool_data(handles[1 - i])
        if i == 0:
            seen["fetch"] = reg.execute_tool("fetch_untrusted", {})
        barrier.wait()
        seen["write"] = reg.execute_tool("write_internal", {})
        barrier.wait()
        return seen

    first, second = _run_pair(states, body)

    assert first["tenant"] == tenants[0]
    assert second["tenant"] == tenants[1]
    assert first["own"] == {"turn": 0}
    assert second["own"] == {"turn": 1}
    assert first["other"] is None
    assert second["other"] is None
    assert first["fetch"].startswith("<external_content ")
    assert "locked for the remainder of this turn" in first["write"]
    assert second["write"] == "write-ok"
    assert calls.counts["write_internal"] == 1
    assert states[0].locked_classes == {ToolClass.WRITE_INTERNAL, ToolClass.EXTERNAL_EFFECT}
    assert states[1].locked_classes == set()


def test_the_allowlist_is_per_state() -> None:
    """One state's allowlist refuses a tool the other state runs."""
    calls = _Calls()
    reg = _registry(calls)
    states = (
        _state(uuid4(), allowed_tools=frozenset({"read_internal"})),
        _state(uuid4()),
    )
    barrier = threading.Barrier(2, timeout=10)

    def body(_index: int) -> dict[str, Any]:
        barrier.wait()
        seen = {
            "read": reg.execute_tool("read_internal", {}),
            "write": reg.execute_tool("write_internal", {}),
        }
        barrier.wait()
        return seen

    first, second = _run_pair(states, body)

    assert first["read"] == "internal-ok"
    assert first["write"].startswith("Tool 'write_internal' is not offered on this turn")
    assert second["read"] == "internal-ok"
    assert second["write"] == "write-ok"
    assert calls.counts["write_internal"] == 1


# ---------------------------------------------------------------------------
# 3, 4 — the binding is scoped
# ---------------------------------------------------------------------------


def test_nothing_stays_bound_after_run_in_turn() -> None:
    """After ``run_in_turn`` returns, and after it raises, nothing is bound."""
    state = _state(uuid4())

    assert run_in_turn(state, current_turn_state) is state
    assert current_turn_state() is None

    def boom() -> None:
        assert current_turn_state() is state
        raise RuntimeError("inside the turn")

    with pytest.raises(RuntimeError, match="inside the turn"):
        run_in_turn(state, boom)
    assert current_turn_state() is None


async def test_the_dispatch_path_binds_in_the_worker_only() -> None:
    """``asyncio.to_thread(run_in_turn, ...)`` binds for ``fn``; the awaiting task sees nothing."""
    state = _state(uuid4())

    seen = await asyncio.to_thread(run_in_turn, state, current_turn_state)

    assert seen is state
    assert current_turn_state() is None


# ---------------------------------------------------------------------------
# 5 — an abandoned turn
# ---------------------------------------------------------------------------


async def test_an_abandoned_turn_leaves_nothing_behind(httpx_mock: Any) -> None:
    """A consumer that breaks out of the turn and never closes it leaves no state bound."""
    httpx_mock.add_response(
        method="POST",
        url=f"{_BASE_URL}/chat/completions",
        content=encode_sse_events(SINGLE_TOOL_CALL_RESPONSE),
        headers={"content-type": "text/event-stream"},
    )
    context = ToolExecutionContext(tenant_id=uuid4(), database_url=_DB_URL)
    inside: dict[str, Any] = {}

    def probe() -> str:
        inside["state"] = current_turn_state()
        inside["context"] = get_tool_context()
        return "probed"

    reg = ToolRegistry()
    reg.register_tool(
        name="list_datasets",  # the name SINGLE_TOOL_CALL_RESPONSE calls
        function=probe,
        description="probe",
        parameters=_NO_PARAMS,
        tool_class=ToolClass.READ_INTERNAL,
    )
    core = AIServiceCore()
    conversation = Conversation()
    conversation.add_message(Message(role=MessageRole.USER, content="List them."))

    loop = asyncio.get_running_loop()
    loop_errors: list[dict[str, Any]] = []
    previous_handler = loop.get_exception_handler()
    loop.set_exception_handler(lambda _loop, ctx: loop_errors.append(ctx))
    try:
        with patch("services.tool_registry.get_tool_registry", return_value=reg):
            turn = core.stream_response(conversation, "system", tool_context=context, llm=_LLM)
            async for event in turn:
                if event.event_type == "tool_completed":
                    break
            del turn
        for _ in range(10):
            gc.collect()
            await asyncio.sleep(0)
    finally:
        loop.set_exception_handler(previous_handler)

    assert inside["context"] is context
    assert inside["state"] is not None and inside["state"].turn_open
    assert current_turn_state() is None
    assert get_tool_context() is None
    assert loop_errors == []
    gate = get_turn_gate().stats()
    assert (gate.running, gate.waiting) == (0, 0)


# ---------------------------------------------------------------------------
# 6 — the bridge
# ---------------------------------------------------------------------------


async def test_the_bridge_fresh_thread_path_sees_the_bound_state() -> None:
    """With a loop running on the calling thread, the coroutine still resolves the turn's tenant."""
    tenant_id = uuid4()

    async def _workflow() -> UUID:
        return resolve_tenant_id()

    with turn_scope(_state(tenant_id)):
        assert run_async_in_fresh_loop(_workflow) == tenant_id
    assert current_turn_state() is None


def test_the_bridge_direct_path_sees_the_bound_state() -> None:
    """With no loop on the calling thread, the coroutine resolves the turn's tenant too."""
    tenant_id = uuid4()

    async def _workflow() -> UUID:
        return resolve_tenant_id()

    with turn_scope(_state(tenant_id)):
        assert run_async_in_fresh_loop(_workflow) == tenant_id
    assert current_turn_state() is None


# ---------------------------------------------------------------------------
# 7 — outside a turn (ADR-0144 §6)
# ---------------------------------------------------------------------------


def _assert_fails_closed(reg: ToolRegistry, calls: _Calls) -> None:
    assert reg.execute_tool("write_internal", {}) == _outside_refusal(
        "write_internal", ToolClass.WRITE_INTERNAL
    )
    assert reg.execute_tool("external_effect", {}) == _outside_refusal(
        "external_effect", ToolClass.EXTERNAL_EFFECT
    )
    assert "write_internal" not in calls.counts
    assert "external_effect" not in calls.counts

    assert reg.execute_tool("read_internal", {}) == "internal-ok"
    fetched = reg.execute_tool("fetch_untrusted", {})
    assert fetched.startswith("<external_content ")
    assert 'trust="untrusted"' in fetched
    assert "fetched-content" in fetched
    assert calls.counts == {"read_internal": 1, "fetch_untrusted": 1}

    # Nothing was locked: the write tool is still refused as outside a
    # turn, not as locked, and a bound state carries no locked class.
    assert reg.execute_tool("write_internal", {}) == _outside_refusal(
        "write_internal", ToolClass.WRITE_INTERNAL
    )
    state = current_turn_state()
    assert state is None or state.locked_classes == set()


def test_outside_a_turn_writes_are_refused_and_reads_run(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Nothing bound: write and effect tools are refused unrun; reads run; nothing locks."""
    calls = _Calls()
    reg = _registry(calls)
    assert current_turn_state() is None

    with caplog.at_level(logging.WARNING, logger="services.tool_registry"):
        _assert_fails_closed(reg, calls)

    assert current_turn_state() is None
    assert any(
        record.levelno == logging.WARNING and "run only inside a turn" in record.getMessage()
        for record in caplog.records
    )


def test_after_end_turn_writes_are_refused_again() -> None:
    """A state left bound by ``begin_turn()`` / ``end_turn()`` is no open turn."""
    calls = _Calls()
    reg = _registry(calls)
    reg.begin_turn()
    reg.end_turn()

    state = current_turn_state()
    assert state is not None and not state.turn_open
    _assert_fails_closed(reg, calls)


# ---------------------------------------------------------------------------
# 8 — structure
# ---------------------------------------------------------------------------


def test_no_per_turn_state_outside_the_turn_state() -> None:
    """No module-level context or cache, no gating attributes, no brackets in the core."""
    assert not hasattr(_tool_context, "_context")
    assert not hasattr(_tool_context, "_data_cache")
    registry = ToolRegistry()
    assert not hasattr(registry, "_locked_classes")
    assert not hasattr(registry, "_allowed_tools")
    source = inspect.getsource(AIServiceCore._stream_response_admitted)
    assert "begin_turn" not in source
    assert "set_tool_context" not in source
