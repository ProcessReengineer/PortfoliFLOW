# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (c) 2025-2026 Sönke Pinkernelle

"""The per-call ``llm=`` seam on :class:`AIServiceCore` (ADR-0112 §4b, ADR-0142).

F4 ended the process-global "configure once, serve everyone" posture for the
LLM turn consumers; ADR-0142 removed the stored-credential path altogether.
The mechanism is one required keyword argument on the entry points —
:meth:`AIServiceCore.stream_response` and :meth:`AIServiceCore.run_synthesis`
among them — carrying a :class:`ResolvedLLM`.

These tests pin the property the whole strand rests on: the client a call
builds carries the resolution's own ``base_url`` / ``api_key`` / ``model``,
on a bare core that holds no credentials of its own. That is what lets one
process serve many tenants. The absence of any stored state is pinned in
``tests/regression/test_ai_core_holds_no_credentials.py``.

Plus the security property: :class:`ResolvedLLM` never renders its key, so a
log line, an f-string or a traceback that touches one cannot leak it.

The client is captured by monkeypatching ``openai.AsyncOpenAI`` — the single
construction site every call funnels through — so the assertions are on what
the SDK would actually have been handed.
"""

from __future__ import annotations

from typing import Any, ClassVar

import openai
import pytest

from services.ai_models import Conversation, Message, MessageRole
from services.ai_service_core import AIServiceCore, ResolvedLLM

_RESOLVED = ResolvedLLM(
    base_url="https://tenant.example/api/v1",
    api_key="sk-tenant-secret",
    model="tenant/model",
)


class _FakeStream:
    """Minimal async-iterable stand-in for a streaming completion."""

    def __init__(self) -> None:
        self._chunks = [
            type(
                "Chunk",
                (),
                {
                    "choices": [
                        type(
                            "Choice",
                            (),
                            {
                                "delta": type("Delta", (), {"content": "hi", "tool_calls": None})(),
                                "finish_reason": "stop",
                            },
                        )()
                    ]
                },
            )()
        ]

    def __aiter__(self) -> Any:
        async def _gen() -> Any:
            for chunk in self._chunks:
                yield chunk

        return _gen()


class _FakeCompletions:
    def __init__(self, recorder: dict[str, Any]) -> None:
        self._recorder = recorder

    async def create(self, **kwargs: Any) -> Any:
        self._recorder["kwargs"] = kwargs
        if kwargs.get("stream"):
            return _FakeStream()
        # Non-streaming (run_synthesis) shape.
        message = type("Msg", (), {"content": "", "tool_calls": []})()
        choice = type("Choice", (), {"message": message})()
        return type("Response", (), {"choices": [choice]})()


class _FakeClient:
    def __init__(self, recorder: dict[str, Any], **kwargs: Any) -> None:
        recorder["client_kwargs"] = kwargs
        self.chat = type("Chat", (), {"completions": _FakeCompletions(recorder)})()

    async def close(self) -> None:
        return None


@pytest.fixture
def captured(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    """Capture the kwargs of every ``openai.AsyncOpenAI`` construction."""
    recorder: dict[str, Any] = {}
    monkeypatch.setattr(openai, "AsyncOpenAI", lambda **kwargs: _FakeClient(recorder, **kwargs))
    return recorder


def _conversation() -> Conversation:
    conv = Conversation()
    conv.add_message(Message(role=MessageRole.USER, content="hello"))
    return conv


# ---------------------------------------------------------------------------
# ResolvedLLM masks its key
# ---------------------------------------------------------------------------


class TestMasking:
    def test_repr_never_shows_the_key(self) -> None:
        assert "sk-tenant-secret" not in repr(_RESOLVED)
        assert "sk-tenant-secret" not in str(_RESOLVED)
        assert "sk-tenant-secret" not in f"{_RESOLVED}"

    def test_repr_still_identifies_the_endpoint_and_model(self) -> None:
        # Masked, not useless: an operator must be able to tell *which*
        # resolution a log line is about.
        text = repr(_RESOLVED)
        assert "tenant.example" in text
        assert "tenant/model" in text
        assert "masked" in text

    def test_an_absent_key_is_distinguishable_from_a_present_one(self) -> None:
        assert "unset" in repr(ResolvedLLM(base_url="u", api_key="", model="m"))
        assert "set;" in repr(_RESOLVED)


# ---------------------------------------------------------------------------
# stream_response
# ---------------------------------------------------------------------------


class TestStreamResponse:
    async def test_llm_drives_the_turn(self, captured: dict[str, Any]) -> None:
        # A bare core holds no credentials; the turn runs on its resolution.
        core = AIServiceCore()

        events = [e async for e in core.stream_response(_conversation(), llm=_RESOLVED)]

        assert [e.event_type for e in events] == ["chunk", "stream_finished"]
        assert captured["client_kwargs"] == {
            "base_url": "https://tenant.example/api/v1",
            "api_key": "sk-tenant-secret",
        }
        assert captured["kwargs"]["model"] == "tenant/model"

    async def test_the_final_message_carries_the_resolved_model(
        self, captured: dict[str, Any]
    ) -> None:
        core = AIServiceCore()
        events = [e async for e in core.stream_response(_conversation(), llm=_RESOLVED)]
        final = events[-1].payload["message"]
        assert final.model == "tenant/model"

    async def test_a_resolution_without_a_model_is_refused(self, captured: dict[str, Any]) -> None:
        core = AIServiceCore()
        empty = ResolvedLLM(base_url="u", api_key="k", model="")

        events = [e async for e in core.stream_response(_conversation(), llm=empty)]

        assert [e.event_type for e in events] == ["error"]
        assert "client_kwargs" not in captured


# ---------------------------------------------------------------------------
# run_synthesis
# ---------------------------------------------------------------------------


class TestRunSynthesis:
    _TOOL: ClassVar[dict[str, Any]] = {
        "type": "function",
        "function": {"name": "surface_finding"},
    }

    async def test_llm_drives_the_call(self, captured: dict[str, Any]) -> None:
        core = AIServiceCore()

        await core.run_synthesis(
            system_prompt="You are Irene.",
            context_messages=[{"role": "user", "content": "state"}],
            tool=self._TOOL,
            llm=_RESOLVED,
        )

        assert captured["client_kwargs"] == {
            "base_url": "https://tenant.example/api/v1",
            "api_key": "sk-tenant-secret",
        }
        assert captured["kwargs"]["model"] == "tenant/model"
        assert captured["kwargs"]["stream"] is False


# ---------------------------------------------------------------------------
# make_client — the factory the per-tenant embedder is handed
# ---------------------------------------------------------------------------


class TestMakeClient:
    def test_make_client_builds_from_the_resolution(self, captured: dict[str, Any]) -> None:
        _RESOLVED.make_client()
        assert captured["client_kwargs"] == {
            "base_url": "https://tenant.example/api/v1",
            "api_key": "sk-tenant-secret",
        }

    def test_two_resolutions_never_share_a_client(self, monkeypatch: pytest.MonkeyPatch) -> None:
        # The Irene isolation property at its source: each resolution's
        # factory builds a client on its own key and no other.
        seen: list[dict[str, Any]] = []
        monkeypatch.setattr(openai, "AsyncOpenAI", lambda **kw: seen.append(kw))

        a = ResolvedLLM(base_url="https://a.example", api_key="sk-a", model="m")
        b = ResolvedLLM(base_url="https://b.example", api_key="sk-b", model="m")
        a.make_client()
        b.make_client()

        assert [k["api_key"] for k in seen] == ["sk-a", "sk-b"]
