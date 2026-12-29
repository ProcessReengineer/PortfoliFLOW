# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (c) 2025-2026 Sönke Pinkernelle

"""Usage is read on the core's two call paths (ADR-0152 §5.3).

The streamed path, :meth:`AIServiceCore.stream_response`: a turn that does
not ask sends the request it always sent and yields no ``call_usage`` —
also when the endpoint reports usage unasked; a turn started with
``report_usage=True`` asks through ``stream_options``, reads the report
from a chunk with a choice (the shape the AG-2 probe recorded on
OpenRouter) and from a chunk without one (the OpenAI wire shape), estimates
a call that reported none or reported nonsense, and yields one event per
completion call.

The one-shot, :meth:`AIServiceCore.run_synthesis`: the result carries the
response's report, or the estimate.

HTTP-layer tests on pytest-httpx, like their neighbours. No database.
"""

from __future__ import annotations

import json
from typing import Any
from unittest.mock import patch

from services.ai_models import Conversation, Message, MessageRole
from services.ai_service_core import AIServiceCore, ResolvedLLM, StreamEvent
from services.ai_usage import CallUsage, estimate_tokens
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
_REPORT: dict[str, Any] = {
    "prompt_tokens": 21,
    "completion_tokens": 5,
    "total_tokens": 26,
    "cost": 4.6e-06,
}
_TOOL: dict[str, Any] = {
    "type": "function",
    "function": {"name": "hand_in", "description": "Hand in.", "parameters": _NO_PARAMS},
}


def _conversation() -> Conversation:
    conv = Conversation()
    conv.add_message(Message(role=MessageRole.USER, content="hi"))
    return conv


def _with_usage_on_last_choice(chunks: list[dict[str, Any]], usage: Any) -> list[dict[str, Any]]:
    """The chunks, the last one carrying ``usage`` beside its choice."""
    return [*chunks[:-1], {**chunks[-1], "usage": usage}]


def _with_usage_chunk(chunks: list[dict[str, Any]], usage: Any) -> list[dict[str, Any]]:
    """The chunks, followed by one that carries ``usage`` and no choice."""
    tail = {key: value for key, value in chunks[-1].items() if key != "choices"}
    return [*chunks, {**tail, "choices": [], "usage": usage}]


def _add_stream(httpx_mock: Any, chunks: list[dict[str, Any]]) -> None:
    httpx_mock.add_response(
        method="POST",
        url=_COMPLETIONS_URL,
        content=encode_sse_events(chunks),
        headers={"content-type": "text/event-stream"},
    )


def _bodies(httpx_mock: Any) -> list[dict[str, Any]]:
    return [json.loads(r.content) for r in httpx_mock.get_requests() if r.method == "POST"]


def _usages(events: list[StreamEvent]) -> list[StreamEvent]:
    return [e for e in events if e.event_type == "call_usage"]


# ---------------------------------------------------------------------------
# The streamed path
# ---------------------------------------------------------------------------


async def test_a_turn_that_does_not_ask_is_what_it_was(httpx_mock: Any) -> None:
    """No ``stream_options`` in the request and no ``call_usage`` — reported or not."""
    core = AIServiceCore()
    _add_stream(httpx_mock, SIMPLE_TEXT_RESPONSE)
    _add_stream(httpx_mock, _with_usage_on_last_choice(SIMPLE_TEXT_RESPONSE, _REPORT))

    plain = [e async for e in core.stream_response(_conversation(), llm=_LLM)]
    unasked = [e async for e in core.stream_response(_conversation(), llm=_LLM)]

    first, second = _bodies(httpx_mock)
    assert "stream_options" not in first
    assert "stream_options" not in second
    assert [e.event_type for e in unasked] == [e.event_type for e in plain]
    assert _usages(plain) == []
    assert _usages(unasked) == []
    assert plain[-1].event_type == "stream_finished"


async def test_asking_sends_stream_options_and_reads_the_last_choice_chunk(
    httpx_mock: Any,
) -> None:
    """The shape the probe recorded: usage beside the finishing choice."""
    core = AIServiceCore()
    _add_stream(httpx_mock, _with_usage_on_last_choice(SIMPLE_TEXT_RESPONSE, _REPORT))

    events = [e async for e in core.stream_response(_conversation(), llm=_LLM, report_usage=True)]

    (body,) = _bodies(httpx_mock)
    assert body["stream_options"] == {"include_usage": True}
    (usage_event,) = _usages(events)
    assert usage_event.payload["usage"] == CallUsage(prompt_tokens=21, completion_tokens=5)
    assert usage_event.payload["model"] == SIMPLE_TEXT_RESPONSE[-1]["model"]
    kinds = [e.event_type for e in events]
    assert kinds.index("call_usage") < kinds.index("stream_finished")
    assert kinds[-1] == "stream_finished"


async def test_usage_in_a_chunk_without_a_choice_is_read(httpx_mock: Any) -> None:
    """The OpenAI wire shape: a last chunk with ``choices: []`` and the usage."""
    core = AIServiceCore()
    _add_stream(httpx_mock, _with_usage_chunk(SIMPLE_TEXT_RESPONSE, _REPORT))

    events = [e async for e in core.stream_response(_conversation(), llm=_LLM, report_usage=True)]

    (usage_event,) = _usages(events)
    assert usage_event.payload["usage"] == CallUsage(prompt_tokens=21, completion_tokens=5)
    finished = events[-1]
    assert finished.event_type == "stream_finished"
    assert finished.payload["message"].content == "Hello from Shirley."


async def test_a_call_that_reports_none_is_estimated(httpx_mock: Any) -> None:
    core = AIServiceCore()
    _add_stream(httpx_mock, SIMPLE_TEXT_RESPONSE)

    events = [e async for e in core.stream_response(_conversation(), llm=_LLM, report_usage=True)]

    (usage_event,) = _usages(events)
    usage = usage_event.payload["usage"]
    assert usage.estimated is True
    assert usage.prompt_tokens > 0
    assert usage.completion_tokens >= estimate_tokens("Hello from Shirley.")
    assert usage_event.payload["model"] == SIMPLE_TEXT_RESPONSE[-1]["model"]


async def test_a_malformed_report_is_estimated_and_the_turn_finishes(httpx_mock: Any) -> None:
    core = AIServiceCore()
    _add_stream(
        httpx_mock, _with_usage_on_last_choice(SIMPLE_TEXT_RESPONSE, {"total_tokens": "many"})
    )

    events = [e async for e in core.stream_response(_conversation(), llm=_LLM, report_usage=True)]

    (usage_event,) = _usages(events)
    assert usage_event.payload["usage"].estimated is True
    assert events[-1].event_type == "stream_finished"


async def test_a_turn_with_a_tool_round_yields_one_usage_per_call(httpx_mock: Any) -> None:
    """Two completion calls, two events, each before the call's own outcome."""
    first = {"prompt_tokens": 300, "completion_tokens": 12, "total_tokens": 312}
    second = {"prompt_tokens": 340, "completion_tokens": 4, "total_tokens": 344}
    _add_stream(httpx_mock, _with_usage_on_last_choice(SINGLE_TOOL_CALL_RESPONSE, first))
    _add_stream(httpx_mock, _with_usage_on_last_choice(TOOL_CALL_THEN_TEXT_RESPONSE, second))
    reg = ToolRegistry()
    reg.register_tool(
        name="stand_in_tool",  # the name SINGLE_TOOL_CALL_RESPONSE calls
        function=lambda: "done",
        description="stand-in",
        parameters=_NO_PARAMS,
        tool_class=ToolClass.READ_INTERNAL,
    )
    core = AIServiceCore()

    with patch("services.tool_registry.get_tool_registry", return_value=reg):
        events = [
            e async for e in core.stream_response(_conversation(), llm=_LLM, report_usage=True)
        ]

    assert [e.payload["usage"] for e in _usages(events)] == [
        CallUsage(prompt_tokens=300, completion_tokens=12),
        CallUsage(prompt_tokens=340, completion_tokens=4),
    ]
    kinds = [e.event_type for e in events]
    assert kinds.index("call_usage") < kinds.index("tool_called")
    assert kinds[-2:] == ["call_usage", "stream_finished"]
    assert all("stream_options" in body for body in _bodies(httpx_mock))


# ---------------------------------------------------------------------------
# The one-shot
# ---------------------------------------------------------------------------


def _completion(usage: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "id": "chatcmpl-test",
        "object": "chat.completion",
        "created": 1700000000,
        "model": "vendor/answered-1",
        "choices": [
            {
                "index": 0,
                "message": {"role": "assistant", "content": "Calm book."},
                "finish_reason": "stop",
            }
        ],
    }
    if usage is not None:
        body["usage"] = usage
    return body


async def _synthesise(core: AIServiceCore) -> Any:
    return await core.run_synthesis(
        system_prompt="You hand in.",
        context_messages=[{"role": "user", "content": "go"}],
        tool=_TOOL,
        llm=_LLM,
    )


async def test_one_shot_carries_the_reported_usage(httpx_mock: Any) -> None:
    httpx_mock.add_response(method="POST", url=_COMPLETIONS_URL, json=_completion(_REPORT))

    result = await _synthesise(AIServiceCore())

    assert result.usage == CallUsage(prompt_tokens=21, completion_tokens=5)
    (body,) = _bodies(httpx_mock)
    assert "stream_options" not in body


async def test_one_shot_without_a_report_is_estimated(httpx_mock: Any) -> None:
    httpx_mock.add_response(method="POST", url=_COMPLETIONS_URL, json=_completion(None))
    httpx_mock.add_response(
        method="POST", url=_COMPLETIONS_URL, json=_completion({"prompt_tokens": "x"})
    )
    core = AIServiceCore()

    absent = await _synthesise(core)
    malformed = await _synthesise(core)

    for result in (absent, malformed):
        assert result.usage is not None
        assert result.usage.estimated is True
        assert result.usage.prompt_tokens > 0
        assert result.usage.completion_tokens >= estimate_tokens("Calm book.")
        assert result.raw_text == "Calm book."
