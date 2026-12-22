# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (c) 2025-2026 Sönke Pinkernelle

"""HTTP-layer tests for ``AIServiceCore.run_synthesis`` (ADR-0086).

Like the extraction tests, these mock the HTTP layer (httpx via
pytest-httpx), not the method itself — the only way to assert the shape
of the outgoing request body, which is where the Irene synthesis contract
lives: a **non-streaming** call with ``tool_choice="auto"`` offering the
single ``surface_finding`` tool. ``"auto"`` is the default the finding call
relies on; a forced choice a caller passes is forwarded verbatim.

They also guard the concurrency invariant: ``run_synthesis`` must not
enter the turn gate that admits Shirley's streaming turns — the beat is not
a turn, executes no tools and does not count against the ceiling
(ADR-0144 §2.3), so Shirley's path stays unaffected.
"""

from __future__ import annotations

import ast
import inspect
import json
import textwrap
from typing import Any

import pytest

from services.ai_service_core import AIServiceCore, ResolvedLLM, SynthesisResult
from services.irene.synthesis_tool import SURFACE_FINDING_TOOL_V0

_BASE_URL = "https://openrouter.ai/api/v1"
_API_KEY = "sk-test-key"
_MODEL = "irene-test-model"
_COMPLETIONS_URL = f"{_BASE_URL}/chat/completions"
_LLM = ResolvedLLM(base_url=_BASE_URL, api_key=_API_KEY, model=_MODEL)


def _completion(
    *,
    content: str | None = None,
    tool_calls: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Build a minimal non-streaming chat-completion response body."""
    message: dict[str, Any] = {"role": "assistant", "content": content}
    if tool_calls is not None:
        message["tool_calls"] = tool_calls
    return {
        "id": "chatcmpl-test",
        "object": "chat.completion",
        "created": 1700000000,
        "model": _MODEL,
        "choices": [
            {
                "index": 0,
                "message": message,
                "finish_reason": "tool_calls" if tool_calls else "stop",
            }
        ],
        "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15},
    }


@pytest.fixture
def core() -> AIServiceCore:
    """A fresh :class:`AIServiceCore`; each call carries ``_LLM``."""
    return AIServiceCore()


@pytest.mark.asyncio
async def test_run_synthesis_names_the_model_that_answered(
    core: AIServiceCore, httpx_mock: Any
) -> None:
    """The result carries the response's model; the requested one when it names none."""
    httpx_mock.add_response(
        method="POST",
        url=_COMPLETIONS_URL,
        json=_completion(content="Calm book.") | {"model": "vendor/answered-1"},
    )
    httpx_mock.add_response(
        method="POST",
        url=_COMPLETIONS_URL,
        json=_completion(content="Calm book.") | {"model": ""},
    )
    call = {
        "system_prompt": "You are Irene.",
        "context_messages": [{"role": "user", "content": "beat"}],
        "tool": SURFACE_FINDING_TOOL_V0,
        "llm": _LLM,
    }

    named = await core.run_synthesis(**call)
    unnamed = await core.run_synthesis(**call)

    assert named.model == "vendor/answered-1"
    assert unnamed.model == _MODEL


@pytest.mark.asyncio
async def test_run_synthesis_sends_tool_choice_auto_non_streaming(
    core: AIServiceCore, httpx_mock: Any
) -> None:
    """The request is non-streaming, tool_choice=auto (the default), single tool offered."""
    httpx_mock.add_response(
        method="POST",
        url=_COMPLETIONS_URL,
        json=_completion(content="Calm book."),
    )

    result = await core.run_synthesis(
        system_prompt="You are Irene.",
        context_messages=[{"role": "user", "content": "beat"}],
        tool=SURFACE_FINDING_TOOL_V0,
        llm=_LLM,
    )

    assert isinstance(result, SynthesisResult)

    req = next(r for r in httpx_mock.get_requests() if r.method == "POST")
    body = json.loads(req.content)

    assert body["tool_choice"] == "auto"
    # Streaming must be off (absent is preferred; explicit False also passes).
    assert body.get("stream", False) is False
    assert len(body["tools"]) == 1
    assert body["tools"][0]["function"]["name"] == "surface_finding"
    assert body["model"] == _MODEL
    # System prompt is prepended, then the context turns, in order.
    assert body["messages"][0] == {"role": "system", "content": "You are Irene."}
    assert body["messages"][1] == {"role": "user", "content": "beat"}


def test_run_synthesis_defaults_tool_choice_to_auto() -> None:
    """``tool_choice`` defaults to ``"auto"``, which the finding call relies on."""
    parameter = inspect.signature(AIServiceCore.run_synthesis).parameters["tool_choice"]
    assert parameter.default == "auto"


@pytest.mark.asyncio
async def test_run_synthesis_forwards_a_forced_tool_choice(
    core: AIServiceCore, httpx_mock: Any
) -> None:
    """A named-tool choice reaches the wire verbatim, beside the one tool."""
    httpx_mock.add_response(
        method="POST",
        url=_COMPLETIONS_URL,
        json=_completion(content="Calm book."),
    )
    forced: dict[str, Any] = {"type": "function", "function": {"name": "surface_finding"}}

    await core.run_synthesis(
        system_prompt="You are Irene.",
        context_messages=[{"role": "user", "content": "beat"}],
        tool=SURFACE_FINDING_TOOL_V0,
        tool_choice=forced,
        llm=_LLM,
    )

    req = next(r for r in httpx_mock.get_requests() if r.method == "POST")
    body = json.loads(req.content)

    assert body["tool_choice"] == forced
    assert len(body["tools"]) == 1


@pytest.mark.asyncio
async def test_run_synthesis_zero_tool_calls_is_silence(
    core: AIServiceCore, httpx_mock: Any
) -> None:
    """No tool calls in the response ⇒ empty tool_calls (silence)."""
    httpx_mock.add_response(
        method="POST",
        url=_COMPLETIONS_URL,
        json=_completion(content="Nothing material this beat."),
    )

    result = await core.run_synthesis(
        system_prompt="You are Irene.",
        context_messages=[{"role": "user", "content": "beat"}],
        tool=SURFACE_FINDING_TOOL_V0,
        llm=_LLM,
    )

    assert result.tool_calls == []
    assert result.raw_text == "Nothing material this beat."


@pytest.mark.asyncio
async def test_run_synthesis_parses_tool_calls_with_decoded_arguments(
    core: AIServiceCore, httpx_mock: Any
) -> None:
    """A surface_finding call is returned with JSON-decoded arguments."""
    tool_calls = [
        {
            "index": 0,
            "id": "call_1",
            "type": "function",
            "function": {
                "name": "surface_finding",
                "arguments": json.dumps({"subject_key": "limit:pe", "urgency_suggestion": 2}),
            },
        }
    ]
    httpx_mock.add_response(
        method="POST",
        url=_COMPLETIONS_URL,
        json=_completion(content=None, tool_calls=tool_calls),
    )

    result = await core.run_synthesis(
        system_prompt="You are Irene.",
        context_messages=[{"role": "user", "content": "beat"}],
        tool=SURFACE_FINDING_TOOL_V0,
        llm=_LLM,
    )

    assert len(result.tool_calls) == 1
    call = result.tool_calls[0]
    assert call["name"] == "surface_finding"
    assert call["arguments"] == {"subject_key": "limit:pe", "urgency_suggestion": 2}
    assert call["id"] == "call_1"
    # Null content becomes an empty raw_text.
    assert result.raw_text == ""


def test_run_synthesis_is_not_admitted_by_the_turn_gate() -> None:
    """Structural guard: run_synthesis never enters the turn gate.

    The beat is not a turn: it executes no tools and does not count against
    the ceiling (ADR-0144 §2.3). Asserting the method *code* (docstring
    stripped — it legitimately explains the absence) names neither the gate
    nor its admission keeps the beat out of Shirley's turn accounting.
    """
    source = textwrap.dedent(inspect.getsource(AIServiceCore.run_synthesis))
    func = ast.parse(source).body[0]
    # Drop the leading docstring statement so the explanatory prose (which
    # names the turn gate) does not trip the guard; check only the real code.
    body = func.body
    if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant):
        body = body[1:]
    code = "\n".join(ast.unparse(node) for node in body)
    assert "get_turn_gate" not in code
    assert "enqueue" not in code
