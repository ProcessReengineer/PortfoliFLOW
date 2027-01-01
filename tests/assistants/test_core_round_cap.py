# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (c) 2025-2026 Sönke Pinkernelle

"""A turn at its round cap, with and without a closing call (ADR-0152 §2.3).

:meth:`AIServiceCore.stream_response` ends a turn after
``_MAX_TOOL_ITERATIONS`` tool rounds. A turn that passes no
``closing_instruction`` ends there as it always did: the fixed sentence as
its last chunk, and the text of its last completion as its answer. A turn
that passes one — an agent's work step — makes one closing completion call:
the instruction goes out as a user message, the request carries the same
``tools`` as every call before it and ``tool_choice`` ``"none"`` — an
endpoint may refuse a history with tool calls in a request that defines no
tools — the text that comes back is the turn's answer, its usage is
reported like any call's, and the turn still says how many rounds it used.
A turn that ends below the cap never makes that call, and no other call of
any turn carries a ``tool_choice``.

HTTP-layer tests on pytest-httpx, like their neighbours. No database.
"""

from __future__ import annotations

import json
from typing import Any
from unittest.mock import patch

from services.ai_models import Conversation, Message, MessageRole
from services.ai_service_core import (
    _MAX_TOOL_ITERATIONS,
    AIServiceCore,
    ResolvedLLM,
    StreamEvent,
)
from services.ai_usage import CallUsage
from services.tool_classes import ToolClass
from services.tool_registry import ToolRegistry
from tests.fixtures.openrouter_responses import (
    SIMPLE_TEXT_RESPONSE,
    SINGLE_TOOL_CALL_RESPONSE,
    TOOL_CALL_THEN_TEXT_RESPONSE,
)
from tests.fixtures.sse_helpers import encode_sse_events

_BASE_URL = "https://openrouter.ai/api/v1"
_COMPLETIONS_URL = f"{_BASE_URL}/chat/completions"
_LLM = ResolvedLLM(base_url=_BASE_URL, api_key="sk-test-key", model="test/model")
_NO_PARAMS: dict[str, Any] = {"type": "object", "properties": {}, "required": []}
_INSTRUCTION = "Call no further tool and write down what you found."
_CAP_SENTENCE = "[Tool call limit reached."


def _conversation() -> Conversation:
    conv = Conversation()
    conv.add_message(Message(role=MessageRole.USER, content="hi"))
    return conv


def _registry() -> ToolRegistry:
    reg = ToolRegistry()
    reg.register_tool(
        name="stand_in_tool",  # the name SINGLE_TOOL_CALL_RESPONSE calls
        function=lambda: "done",
        description="stand-in",
        parameters=_NO_PARAMS,
        tool_class=ToolClass.READ_INTERNAL,
    )
    return reg


def _add_stream(httpx_mock: Any, chunks: list[dict[str, Any]], usage: Any = None) -> None:
    """Queue one streamed answer; with ``usage``, its last chunk reports it."""
    if usage is not None:
        chunks = [*chunks[:-1], {**chunks[-1], "usage": usage}]
    httpx_mock.add_response(
        method="POST",
        url=_COMPLETIONS_URL,
        content=encode_sse_events(chunks),
        headers={"content-type": "text/event-stream"},
    )


def _bodies(httpx_mock: Any) -> list[dict[str, Any]]:
    return [json.loads(r.content) for r in httpx_mock.get_requests() if r.method == "POST"]


def _text(events: list[StreamEvent]) -> str:
    return "".join(e.payload["text"] for e in events if e.event_type == "chunk")


async def _turn(core: AIServiceCore, **kwargs: Any) -> list[StreamEvent]:
    with patch("services.tool_registry.get_tool_registry", return_value=_registry()):
        return [e async for e in core.stream_response(_conversation(), llm=_LLM, **kwargs)]


async def test_a_turn_at_the_cap_that_asks_for_no_closing_call_ends_as_it_did(
    httpx_mock: Any,
) -> None:
    """As many calls as rounds, each free to call the tool; the fixed sentence; no answer text."""
    for _ in range(_MAX_TOOL_ITERATIONS):
        _add_stream(httpx_mock, SINGLE_TOOL_CALL_RESPONSE)

    events = await _turn(AIServiceCore())

    bodies = _bodies(httpx_mock)
    assert len(bodies) == _MAX_TOOL_ITERATIONS
    assert all("tools" in body for body in bodies)
    assert all("tool_choice" not in body for body in bodies)
    assert _CAP_SENTENCE in _text(events)
    finished = events[-1]
    assert finished.event_type == "stream_finished"
    assert finished.payload["iterations"] == _MAX_TOOL_ITERATIONS
    assert finished.payload["message"].content == ""


async def test_a_closing_instruction_buys_one_call_that_may_call_no_tool_at_the_cap(
    httpx_mock: Any,
) -> None:
    """The instruction goes out last, the tools are defined and forbidden, the text is the answer."""
    round_usage = {"prompt_tokens": 300, "completion_tokens": 12, "total_tokens": 312}
    closing_usage = {"prompt_tokens": 900, "completion_tokens": 40, "total_tokens": 940}
    for _ in range(_MAX_TOOL_ITERATIONS):
        _add_stream(httpx_mock, SINGLE_TOOL_CALL_RESPONSE, round_usage)
    _add_stream(httpx_mock, SIMPLE_TEXT_RESPONSE, closing_usage)

    events = await _turn(AIServiceCore(), report_usage=True, closing_instruction=_INSTRUCTION)

    bodies = _bodies(httpx_mock)
    assert len(bodies) == _MAX_TOOL_ITERATIONS + 1
    assert all("tools" in body for body in bodies[:-1])
    assert all("tool_choice" not in body for body in bodies[:-1])
    closing = bodies[-1]
    assert closing["tools"] == bodies[0]["tools"]
    assert closing["tool_choice"] == "none"
    assert closing["messages"][-1] == {"role": "user", "content": _INSTRUCTION}
    assert closing["messages"][-2]["role"] == "tool"
    assert all(_INSTRUCTION not in json.dumps(body) for body in bodies[:-1])

    assert _CAP_SENTENCE not in _text(events)
    finished = events[-1]
    assert finished.event_type == "stream_finished"
    assert finished.payload["iterations"] == _MAX_TOOL_ITERATIONS
    assert finished.payload["message"].content == "Hello from Shirley."
    assert finished.payload["message"].tool_calls == []
    usages = [e.payload["usage"] for e in events if e.event_type == "call_usage"]
    assert len(usages) == _MAX_TOOL_ITERATIONS + 1
    assert usages[-1] == CallUsage(prompt_tokens=900, completion_tokens=40)
    assert [e.event_type for e in events][-2:] == ["call_usage", "stream_finished"]
    called = [e for e in events if e.event_type == "tool_called"]
    assert len(called) == _MAX_TOOL_ITERATIONS


async def test_a_closing_call_that_names_a_tool_runs_none(httpx_mock: Any) -> None:
    """What a call that may call no tool names all the same is neither run nor kept."""
    for _ in range(_MAX_TOOL_ITERATIONS + 1):
        _add_stream(httpx_mock, SINGLE_TOOL_CALL_RESPONSE)

    events = await _turn(AIServiceCore(), closing_instruction=_INSTRUCTION)

    assert len(_bodies(httpx_mock)) == _MAX_TOOL_ITERATIONS + 1
    assert len([e for e in events if e.event_type == "tool_called"]) == _MAX_TOOL_ITERATIONS
    finished = events[-1]
    assert finished.event_type == "stream_finished"
    assert finished.payload["message"].tool_calls == []
    assert finished.payload["message"].content == ""


async def test_a_turn_below_the_cap_never_makes_the_closing_call(httpx_mock: Any) -> None:
    _add_stream(httpx_mock, SINGLE_TOOL_CALL_RESPONSE)
    _add_stream(httpx_mock, TOOL_CALL_THEN_TEXT_RESPONSE)

    events = await _turn(AIServiceCore(), closing_instruction=_INSTRUCTION)

    bodies = _bodies(httpx_mock)
    assert len(bodies) == 2
    assert all("tools" in body for body in bodies)
    assert all("tool_choice" not in body for body in bodies)
    assert all(_INSTRUCTION not in json.dumps(body) for body in bodies)
    finished = events[-1]
    assert finished.event_type == "stream_finished"
    assert finished.payload["iterations"] == 1
    assert finished.payload["message"].content == "Final answer."
