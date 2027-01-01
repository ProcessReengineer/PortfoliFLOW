# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (c) 2025-2026 Sönke Pinkernelle

"""Qt-free asyncio core of the AIService.

This module owns the OpenAI / OpenRouter client construction, the
tool-execution loop, soul-identity injection, and the
:class:`~services.tool_registry.ToolRegistry` integration: the core keeps
one turn-state object per turn, which carries ADR-0022's per-turn gating
state (ADR-0144 §5).
It must not import from :mod:`PyQt6` in any form. It stores no endpoint,
credential, model or connection state: every call carries its own
:class:`ResolvedLLM` (ADR-0112 §4b, ADR-0142).

ADR-0038 named this module as the resolution of ADR-0011's follow-up;
since ADR-0094 it is the whole AI service. Its consumers are the web
chat route (:mod:`web.routes.chat`, via :func:`get_ai_service_core`),
the Telegram bot (its own instance, see :mod:`bot.telegram_bot`),
Irene's beat (:meth:`AIServiceCore.run_synthesis` with
``get_system_prompt("irene")`` for its findings and
:meth:`AIServiceCore.get_briefing_prompt` for its briefing, driven by the
scheduler tick runner),
and the Report Scraper and web research services
(:meth:`AIServiceCore.send_one_shot_extraction`).

The streaming surface is :meth:`AIServiceCore.stream_response`, an
async generator yielding :class:`StreamEvent` records. Its two
consumers, the web chat route's SSE handler and the Telegram bot,
translate those events into their respective wire shapes.

Concurrency:
    Every :meth:`AIServiceCore.stream_response` turn is admitted by the
    turn gate (:mod:`services.turn_gate`, ADR-0144 §1–§3) before it runs.
    A turn carries a key naming the person driving it, or one of that
    person's agent jobs (:class:`~services.turn_gate.TurnKey`, ADR-0152
    §3.1); turns of one key run one after
    the other in arrival order, turns of different keys run at the same
    time, and a turn that passes no key runs under the one shared key, so
    keyless turns serialise with each other. At most *N* turns run at once
    in the process — ``AI_TURN_CONCURRENCY_LIMIT``, configured once by the
    web lifespan; 1 is the operator's fallback to serial turns.

    The gate works across event loops (the uvicorn loop and the Telegram
    bot's daemon-thread loop). A waiting turn awaits a future on its own
    loop: it holds no executor thread, so waiting turns cannot starve the
    running turn's tool calls, and the wait can be cancelled. A turn that
    cannot start at once yields a ``turn_waiting`` event first, once per
    reason; an unobstructed turn's events are unchanged. The turn leaves
    the gate in a ``finally`` — at its end, on error, when it is closed or
    cancelled, or when its generator is finalised.

    The turn's gating state, tool context and data cache live in its own
    :class:`~services.turn_state.TurnState`, bound only inside each tool
    dispatch (ADR-0144 §5), so concurrent turns cannot see each other's.
    Each synchronous ``ToolRegistry.execute_tool`` call is dispatched via
    ``asyncio.to_thread`` (a tool may block on a DB workflow).

Singleton:
    :func:`get_ai_service_core` returns the application-wide instance,
    mirroring the singleton pattern from ADR-0010.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import threading
from collections.abc import AsyncGenerator, Mapping
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

import openai
from openai.types.chat import ChatCompletionToolChoiceOptionParam

from core.exceptions import PortfoliFlowError
from services import tool_registry
from services.ai_models import (
    Conversation,
    Message,
    MessageRole,
    ToolCall,
)
from services.ai_usage import CallUsage, estimate_usage, usage_from_report
from services.turn_gate import SHARED_KEY, TurnKey, get_turn_gate
from services.turn_state import TurnState, run_in_turn

if TYPE_CHECKING:
    from services.tools._tool_context import ToolExecutionContext

logger = logging.getLogger(__name__)

# Repo root — services/ai_service_core.py → repo root is two levels up.
_REPO_ROOT = Path(__file__).resolve().parents[1]

# Runtime prompts (the Soul files and Shirley's context files) live in
# ``prompts/`` beside ``config/``; tests point this seam at a temp dir.
_PROMPT_DIR = _REPO_ROOT / "prompts"

# Persona fallbacks for a missing or malformed Soul file. Every persona
# other than Irene — unknown names included — falls back to Shirley.
_SHIRLEY_FALLBACK = "You are Shirley, an AI assistant for institutional portfolio management."
_IRENE_FALLBACK = (
    "You are Irene, the Watch Desk's background analyst for institutional portfolio management."
)

# The H2 heading in ``Soul_Irene.md`` whose fenced block is the briefing
# prompt (ADR-0133 §1.6, D-WD-16). Located by heading, never by fence
# position: the file carries two fences with identical inner headings.
_BRIEFING_HEADING_RE = re.compile(r"^## Briefing Prompt[ \t]*$", re.MULTILINE)
_FENCE_LINE_RE = re.compile(r"^```", re.MULTILINE)
_H2_LINE_RE = re.compile(r"^## ", re.MULTILINE)

# Maximum number of tool-call iterations per user message. Mirrored
# verbatim from the legacy _MAX_TOOL_ITERATIONS in services/ai_service.py.
_MAX_TOOL_ITERATIONS = 10


class OutputBudgetExceeded(PortfoliFlowError, RuntimeError):
    """A one-shot call stopped at its output budget (``finish_reason == "length"``)."""


def _temporal_grounding_block() -> str:
    """Return the current-date grounding block (ADR-0127 T1).

    Generated fresh at every prompt assembly so the date can never
    go stale within a long-lived process. Server-local date by
    design — per-tenant timezones are out of scope (ADR-0127).

    Returns:
        The two-line grounding block, without a trailing separator.
    """
    today = date.today()
    return (
        f"Current date: {today.isoformat()} ({today.strftime('%A')}).\n"
        "Treat any data dated after this as plan/forecast data, "
        "not observed fact."
    )


# Control tokens that some non-default models leak verbatim into the
# stream. The default Anthropic models the project ships with do not
# emit these, but Llama-family and a few others do, and the bug is
# only visible once the web variant exposes the model picker. See
# sub-stream 2c, Task 4 (Option A): strip server-side so every consumer
# (web SSE, bot) inherits the fix.
_STOP_TOKENS: tuple[str, ...] = (
    "<|eom|>",
    "<|eot_id|>",
    "<|im_end|>",
    "<|im_start|>",
    "<|endoftext|>",
    "<|end|>",
)


class _StopTokenStripper:
    """Stateful filter that removes known control tokens from a stream.

    Tokens may span ``delta.content`` chunk boundaries, so a naive
    ``str.replace`` on each chunk would let a split token slip through.
    This filter buffers the smallest tail that *could* be the start of
    a known token, emits everything before it, and only releases the
    tail when the next chunk either completes the token (whole match
    deleted) or proves it benign (released to the consumer).
    """

    def __init__(self) -> None:
        """Initialise with an empty pending tail."""
        self._tail = ""

    def process(self, chunk: str) -> str:
        """Strip stop tokens from ``chunk`` and return the safe prefix.

        Any suffix that might be the start of a stop token is held
        back internally and re-emitted by the next ``process`` call
        (or by :meth:`flush`).

        Args:
            chunk: The text delta from the streaming API.

        Returns:
            The stop-token-free portion of the buffered text.
        """
        text = self._tail + chunk
        for tok in _STOP_TOKENS:
            if tok in text:
                text = text.replace(tok, "")

        hold = 0
        for tok in _STOP_TOKENS:
            longest = min(len(tok) - 1, len(text))
            for i in range(longest, 0, -1):
                if text.endswith(tok[:i]):
                    hold = max(hold, i)
                    break

        if hold:
            self._tail = text[-hold:]
            return text[:-hold]
        self._tail = ""
        return text

    def flush(self) -> str:
        """Release any pending tail at end-of-stream.

        Returns:
            The remaining buffered text after one final stop-token
            scrub. Empty when nothing was held back.
        """
        text = self._tail
        self._tail = ""
        for tok in _STOP_TOKENS:
            if tok in text:
                text = text.replace(tok, "")
        return text


EventType = Literal[
    "turn_waiting",
    "chunk",
    "tool_called",
    "tool_completed",
    "chart_artifact",
    "case_write",
    "call_usage",
    "stream_finished",
    "error",
]


@dataclass(frozen=True)
class StreamEvent:
    """One event yielded by :meth:`AIServiceCore.stream_response`.

    The event vocabulary covers all observable transitions of one
    Shirley turn. Adapters map each ``event_type`` onto their channel's
    wire shape (SSE frames, Telegram message edits).

    Attributes:
        event_type: The discrete kind of event. See :data:`EventType`.
        payload: Event-specific data. Keys depend on ``event_type``:

            * ``turn_waiting`` — ``{"reason": "own_turn" | "capacity"}``:
              the turn cannot start yet, behind an earlier turn of its
              key — the same person's, or the same agent job's — or
              behind the process-wide ceiling (ADR-0144 §4). Yielded before
              any other event, at most once per reason, and never by a turn
              that is admitted at once.
            * ``chunk`` — ``{"text": str}``.
            * ``tool_called`` — ``{"name": str, "arguments": str,
              "tool_call_id": str}``. ``arguments`` is the raw JSON
              string the model produced.
            * ``tool_completed`` — ``{"name": str, "result": str,
              "tool_call_id": str}``. ``result`` is the
              LLM-bound text (post-artefact-stripping).
            * ``chart_artifact`` — ``{"chart_format": str,
              "image_base64": str, "spec": dict | None,
              "caption": str}``. ``chart_format`` is ``"png"`` (legacy
              matplotlib path — ``image_base64`` carries the image) or
              ``"plotly"`` (``spec`` carries the figure spec). Both
              keys are always present; the unused one is empty / None.
            * ``case_write`` — ``{"case_id": str, "badge": str,
              "kind": str, "summary": str, "href": str, "undo": dict}``:
              one row ``case_add`` wrote to a case's working file (ADR-0138
              §10, D-CS-B-114). ``undo`` names what takes it out again
              (``kind``, ``row_id``, ``case_id``; ``appended`` for a prose
              paragraph). The model saw only the acknowledgement.
            * ``call_usage`` — ``{"usage": CallUsage, "model": str}``: what
              one completion call of the turn consumed (ADR-0152 §5.3) and
              the model the provider named for it (ADR-0146). Yielded only
              by a turn started with ``report_usage=True``, once per
              completion call that ended without an error — a turn of three
              tool rounds yields four. ``usage`` is the endpoint's report,
              or an estimate from the call's text marked ``estimated``.
            * ``stream_finished`` — ``{"message": Message,
              "iterations": int}``. ``message`` carries the final
              assembled assistant reply.
            * ``error`` — ``{"message": str}``.
    """

    event_type: EventType
    payload: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class ResolvedLLM:
    """One turn's endpoint, credential and model, resolved for one tenant.

    The value object that ends the process-global "configure once, serve
    everyone" posture (ADR-0112 §4b). The web chat route resolves one of these
    per turn, the Irene tick one per tenant per beat, and the Telegram handler
    one per turn — each through
    :class:`~services.investments.credential_resolver.CredentialResolver`,
    inside that tenant's context — and hands it to :meth:`stream_response`,
    :meth:`send_one_shot_extraction` or :meth:`run_synthesis` as ``llm=``, a
    required argument of all three (ADR-0142). Nothing is cached and nothing
    is stashed: the object lives for exactly one call, and the core has no
    slot to keep it in, so a tenant's key can never be held where another
    tenant's turn could reach it.

    Deliberately **inert in logs**: :func:`repr` (hence :func:`str`, hence any
    f-string, log line or traceback that renders it) masks the key, mirroring
    :class:`~services.investments.credential_resolver.ProviderCredential`.

    Attributes:
        base_url: The OpenAI-compatible endpoint for this turn.
        api_key: The plain API key. Never logged, never stashed.
        model: The model id this turn runs on.
    """

    base_url: str
    api_key: str
    model: str

    def __repr__(self) -> str:
        # Never leak the key. Applies to str() too.
        return (
            f"ResolvedLLM(base_url={self.base_url!r}, "
            f"api_key=<{'set' if self.api_key else 'unset'}; masked>, "
            f"model={self.model!r})"
        )

    __str__ = __repr__

    def make_client(self) -> openai.AsyncOpenAI:
        """Construct a fresh ``AsyncOpenAI`` client bound to this resolution.

        Short-lived and bound to the calling loop, exactly like
        :meth:`AIServiceCore._make_async_client` — see that method's docstring
        for why a client is never shared across loops. Being a zero-argument
        bound method, this doubles as the client factory
        :class:`~services.irene.embedding.OpenRouterEmbedder` takes.

        Returns:
            A new ``openai.AsyncOpenAI`` instance.
        """
        return openai.AsyncOpenAI(base_url=self.base_url, api_key=self.api_key)


@dataclass(frozen=True)
class SynthesisResult:
    """The parsed outcome of one non-streaming Irene synthesis call.

    Returned by :meth:`AIServiceCore.run_synthesis` (ADR-0086). Unlike
    the streaming turn, ``run_synthesis`` does not *execute* the tool
    calls — it hands the parsed ``surface_finding`` invocations back to
    the caller (the Irene beat handler), which decides what to persist.

    Attributes:
        tool_calls: One entry per tool call the model made, each a dict
            ``{"name": str, "arguments": dict, "id": str}`` with
            ``arguments`` already JSON-decoded (an empty dict on a
            malformed argument string). An **empty list means silence** —
            the "nothing material" outcome ``tool_choice="auto"`` yields
            natively.
        raw_text: The assistant message's text content (``""`` when the
            model returned only tool calls or null content).
        model: The model the provider names in its response — with an alias
            the model the alias resolved to (ADR-0146). ``""`` when a caller
            builds the result without one; a consumer then falls back to
            the model it asked for.
        usage: What the call consumed (ADR-0152 §5.3): the endpoint's
            report, or an estimate from the call's text marked
            ``estimated``. ``None`` only when a caller builds the result
            without one; :meth:`AIServiceCore.run_synthesis` always sets it.
    """

    tool_calls: list[dict[str, Any]]
    raw_text: str
    model: str = ""
    usage: CallUsage | None = None


@dataclass(frozen=True)
class OneShotResult:
    """The outcome of one one-shot call, with the model that answered (ADR-0146).

    Returned by :meth:`AIServiceCore.send_one_shot_extraction_result`.

    Attributes:
        content: The assistant's response content; ``""`` when the API
            returns null content.
        model: The model the provider names in its response — with an alias
            the model the alias resolved to; the requested model when the
            response names none.
    """

    content: str
    model: str


def _answering_model(response: Any, requested: str) -> str:
    """Return the model a response names, or ``requested`` when it names none.

    The name is taken as the provider gives it: not mapped, not shortened,
    not compared with the request (ADR-0146 §2.3).
    """
    named = getattr(response, "model", None)
    return named if isinstance(named, str) and named.strip() else requested


_instance: AIServiceCore | None = None


class AIServiceCore:
    """Qt-free asyncio core of the AIService.

    Responsibilities:

    * OpenAI / OpenRouter client construction (``openai.AsyncOpenAI``).
    * The full tool-execution loop (:meth:`stream_response`), shared by
      the web chat's SSE route and the Telegram bot's message handler.
    * Soul-identity injection from ``prompts/Soul_Shirley.md`` (see
      :meth:`get_system_prompt`).
    * ``ToolRegistry`` integration: one turn-state object per turn carries
      the ADR-0022 gating state (ADR-0144 §5).
    * Synchronous one-shot extraction (:meth:`send_one_shot_extraction`)
      for callers that want a complete response without streaming, on
      the caller's per-tenant :class:`ResolvedLLM` (the Report Scraper
      since ADR-0112 §4b / ADR-0123, the web research tool since
      ADR-0132).

    What this class does *not* do:

    * No Qt code.
    * No credential state and no persistence. Credentials arrive per
      call as a :class:`ResolvedLLM`; the core stores none and never
      reads or writes a credential store (ADR-0142).
    * No event delivery. Each consumer is responsible for delivering
      events to its own event loop.

    Singleton:
        Use :func:`get_ai_service_core` to obtain the
        application-wide instance. Direct instantiation is permitted
        for tests but contradicts the ADR-0010 pattern in
        application code.
    """

    def __init__(self) -> None:
        """Initialise the core and register default tools.

        Default tools are imported lazily here (their ``register_tool``
        calls run at import time). Importing the tool modules
        transitively pulls in :mod:`services.web_research`, whose
        ``service.py`` imports :func:`get_ai_service_core` from this
        module; importing the tools here rather than at module level
        keeps that pair from forming an import cycle at module load.

        The ``openai.AsyncOpenAI`` client is constructed *per call*
        inside each async method, from that call's :class:`ResolvedLLM`.
        That avoids the cross-thread / cross-loop
        sharing hazard that would otherwise arise when one instance is
        used from several event loops (the uvicorn loop, the Telegram
        bot's daemon-thread loop, the per-call loops of the synchronous
        one-shot extraction): an ``httpx.AsyncClient`` is bound to the
        loop in which it was created, so handing one across threads is
        undefined behaviour.
        """
        self._register_default_tools()

    # ------------------------------------------------------------------
    # Per-call client
    # ------------------------------------------------------------------

    def _make_async_client(self, llm: ResolvedLLM) -> openai.AsyncOpenAI:
        """Construct a fresh ``AsyncOpenAI`` client for this call.

        Called once per async method invocation, with that call's
        resolution (ADR-0112 §4b, ADR-0142); the client is built from its
        endpoint and key by :meth:`ResolvedLLM.make_client`. The client is
        short-lived and bound to the current asyncio loop. ``httpx``
        intercepts at the transport layer, so ``pytest-httpx`` mocks work
        transparently with this pattern. Kept as a one-line factory: it is
        the seam tests patch to observe client construction.

        Args:
            llm: The call's resolved endpoint, credential and model.

        Returns:
            A new ``openai.AsyncOpenAI`` instance.
        """
        return llm.make_client()

    # ------------------------------------------------------------------
    # Streaming
    # ------------------------------------------------------------------

    async def stream_response(
        self,
        conversation: Conversation,
        system_prompt: str = "",
        temperature: float = 0.7,
        tool_context: ToolExecutionContext | None = None,
        *,
        llm: ResolvedLLM,
        tool_names: frozenset[str] | None = None,
        turn_key: TurnKey | None = None,
        report_usage: bool = False,
        closing_instruction: str | None = None,
    ) -> AsyncGenerator[StreamEvent, None]:
        """Drive one Shirley turn end-to-end, yielding :class:`StreamEvent`.

        The control flow (ADR-0038):

        * Wait for admission by the turn gate (ADR-0144 §1–§3): behind
          earlier turns of ``turn_key``, then for a process-wide slot. While
          the turn waits it yields ``turn_waiting`` with the reason, at most
          once per reason; a turn admitted at once yields none.
        * Keep the turn's gating state, tool context and data cache in a
          turn-state object bound per tool dispatch (ADR-0022, ADR-0144 §5).
        * Stream a chat completion; accumulate text deltas and tool
          calls indexed by ``tc_delta.index``.
        * On ``finish_reason == "tool_calls"``, dispatch each tool
          call sequentially (in declared index order — ADR-0038 §3),
          detect chart-artefact envelopes, append the LLM-bound
          tool-result message, and continue the loop.
        * On ``stop`` / other finish reasons, yield ``stream_finished``
          with the assembled :class:`Message` and return.
        * Honour the iteration cap (:data:`_MAX_TOOL_ITERATIONS`): after
          the last tool round the turn ends with a fixed sentence — or,
          with ``closing_instruction``, with one more completion that may
          call no tool.

        Errors are surfaced as ``error`` events; the generator returns
        without yielding ``stream_finished`` when an error path is
        taken.

        Args:
            conversation: The full conversation, serialised through
                :meth:`Conversation.to_openai_messages`.
            system_prompt: Optional system prompt prepended to the
                outgoing message list. Empty string means no system
                message is added.
            temperature: Sampling temperature.
            tool_context: Optional per-turn tool-execution context. It is
                carried in the turn's own
                :class:`~services.turn_state.TurnState` together with the
                turn-scoped data cache and bound only while a tool of this
                turn runs (ADR-0144 §5) — so the Postgres-native tools
                resolve this turn's tenant and no other turn can see it.
                ``None`` (the web chat route when
                ``DATABASE_URL`` is unset; the Telegram bot when the chat
                has no tenant binding or no database URL) leaves the
                context unset and the tools degrade gracefully.
            llm: This turn's resolved endpoint, credential and model
                (ADR-0112 §4b, ADR-0142). Required: the client and the
                model come from it, which is what lets one process serve
                many tenants with no configure-once global.
            tool_names: Offer only these registered tools on this turn and
                refuse every other name in ``execute_tool`` (ADR-0137 §3.1).
                ``None`` offers the whole registry. An unknown name raises
                :class:`~services.tool_registry.ToolRegistryError` before the
                turn enters the turn gate.
            turn_key: The person driving the turn, or the agent job the
                turn is a work step of (ADR-0144 §1, ADR-0152 §3.1): the
                session's user on the web, the paired user — or, on the
                whitelist path, the chat — in Telegram. Turns of one key run
                one after the other; turns of different keys run at the same
                time, up to ``AI_TURN_CONCURRENCY_LIMIT``. ``None`` runs the
                turn under :data:`~services.turn_gate.SHARED_KEY`, serial with
                every other keyless turn. Every runtime consumer passes one.
            report_usage: Ask the endpoint for the usage of each completion
                call of this turn and yield it as ``call_usage`` (ADR-0152
                §5.3). ``False`` (the default) sends the request exactly as
                before and yields no such event: the live turns do not ask.
                An agent's work step does.
            closing_instruction: What a turn that has used all its tool
                rounds is told in one closing completion call (ADR-0152
                §2.3). The call may call no tool; its text is the turn's
                answer, and its usage is reported like any call's. ``None``
                (the default) ends such a turn as before, with the fixed
                sentence and the text of its last completion: the live
                turns pass none. An agent's work step does.

        Yields:
            :class:`StreamEvent` records describing the turn.
        """
        if not llm.model:
            # A resolution carrying no model cannot drive a turn. Every
            # consumer's model chain ends at the built-in default
            # (ADR-0145), so none builds one; this is the backstop that
            # keeps a malformed resolution from reaching the API as
            # ``model=""``.
            yield StreamEvent(
                "error",
                {"message": "No model resolved for this turn."},
            )
            return

        if tool_names is not None:
            registry = tool_registry.get_tool_registry()
            unknown = tool_names - set(registry.list_tools())
            if unknown:
                raise tool_registry.ToolRegistryError(
                    f"tool_names names unregistered tools: {sorted(unknown)}"
                )
        # Admission by the turn gate (ADR-0144 §1–§3). Waiting awaits a
        # future on this loop and holds no thread; ``release()`` is
        # synchronous and idempotent, so the ``finally`` frees the place on a
        # normal end, on error, on ``aclose()``, on cancellation of the wait
        # and from the generator finaliser alike.
        ticket = get_turn_gate().enqueue(turn_key or SHARED_KEY)
        try:
            reported: set[str] = set()
            while not ticket.admitted:
                reason = ticket.reason
                if reason is not None and reason not in reported:
                    reported.add(reason)
                    yield StreamEvent("turn_waiting", {"reason": reason})
                await ticket.wait_for_change()
            async for event in self._stream_response_admitted(
                conversation,
                system_prompt,
                temperature,
                tool_registry.get_tool_registry(),
                tool_context,
                llm=llm,
                tool_names=tool_names,
                report_usage=report_usage,
                closing_instruction=closing_instruction,
            ):
                yield event
        finally:
            ticket.release()

    async def _stream_response_admitted(
        self,
        conversation: Conversation,
        system_prompt: str,
        temperature: float,
        tool_reg: Any,
        tool_context: ToolExecutionContext | None = None,
        *,
        llm: ResolvedLLM,
        tool_names: frozenset[str] | None = None,
        report_usage: bool = False,
        closing_instruction: str | None = None,
    ) -> AsyncGenerator[StreamEvent, None]:
        """Body of :meth:`stream_response` assuming the turn has been admitted by the turn gate.

        Split out so the admission site stays small and easy to
        audit: :meth:`stream_response` holds the turn's place in the gate
        and releases it in its ``finally``; everything the turn does
        happens here.

        Owns the turn's state (ADR-0144 §5): a
        :class:`~services.turn_state.TurnState` created as a local at the
        start of the turn, carrying the tool allowlist, the classes
        locked for the rest of the turn, ``tool_context`` and the
        turn-scoped data cache. It is bound only inside each tool
        dispatch, through :func:`~services.turn_state.run_in_turn` in the
        worker thread, never across a ``yield``; it ends with the turn
        and needs no teardown, so a turn that is abandoned or finalised
        in another context leaves nothing behind.

        ``llm`` is this turn's resolution (ADR-0112 §4b, ADR-0142): it
        supplies both the client and the model.

        ``tool_names`` is this turn's tool allowlist (ADR-0137 §3.1): only
        those definitions are offered, and the registry refuses every other
        name for the rest of the turn. ``None`` offers the whole registry.

        ``report_usage`` asks the endpoint for each completion call's usage
        (ADR-0152 §5.3): the request then carries ``stream_options`` with
        ``include_usage``, the usage is read from whichever chunk carries
        it — an endpoint may send it with the last choice or in a chunk of
        its own without one — and one ``call_usage`` event follows each
        call that ended without an error. A call that reported none is
        estimated from what was sent and what came back. Without it the
        request and the events are what they were.

        ``closing_instruction`` gives a turn that has used all its tool
        rounds one closing completion (ADR-0152 §2.3): the instruction is
        appended as a user message, the request carries the turn's ``tools``
        with ``tool_choice`` ``"none"``, and what comes back is the turn's
        answer whatever the call names. The tools stay in the request
        because its history holds tool calls: an endpoint may refuse such a
        history in a request that defines none. The turn still reports the
        rounds it used. Without it the turn ends at the cap as it always did.
        """
        # The turn's state is a local of the turn (ADR-0144 §5): it is
        # bound only for the duration of each tool dispatch below, never
        # across a ``yield``, and ends with the turn without teardown.
        turn_state = TurnState(
            allowed_tools=tool_names,
            tool_context=tool_context,
            turn_open=True,
        )
        active_model = llm.model
        client = self._make_async_client(llm)
        try:
            tool_defs = tool_reg.get_tool_definitions(names=tool_names) or None
            messages: list[dict[str, Any]] = conversation.to_openai_messages()
            if system_prompt:
                messages = [{"role": "system", "content": system_prompt}, *messages]
            iteration = 0
            accumulated = ""
            # Set once the tool rounds are used up and the turn was given a
            # closing instruction: the pass that follows may call no tool
            # and is the turn's last.
            closing = False

            while iteration < _MAX_TOOL_ITERATIONS or closing:
                accumulated = ""
                tool_calls_raw: list[dict[str, Any]] = []
                finish_reason: str | None = None
                stripper = _StopTokenStripper()
                call_usage: CallUsage | None = None
                call_model = ""

                try:
                    kwargs: dict[str, Any] = {
                        "model": active_model,
                        "messages": messages,
                        "temperature": temperature,
                        "stream": True,
                    }
                    if tool_defs:
                        kwargs["tools"] = tool_defs
                        if closing:
                            # The history holds tool calls, so the request
                            # still defines the tools; it forbids calling one.
                            kwargs["tool_choice"] = "none"
                    if report_usage:
                        kwargs["stream_options"] = {"include_usage": True}

                    stream = await client.chat.completions.create(**kwargs)
                    async for delta_chunk in stream:
                        if report_usage:
                            # Before the choice is looked at: an endpoint may
                            # report usage in a chunk that carries no choice.
                            reported = usage_from_report(getattr(delta_chunk, "usage", None))
                            if reported is not None:
                                call_usage = reported
                            call_model = _answering_model(delta_chunk, call_model)
                        choice = delta_chunk.choices[0] if delta_chunk.choices else None
                        if choice is None:
                            continue
                        delta = choice.delta

                        if delta.content:
                            safe = stripper.process(delta.content)
                            if safe:
                                accumulated += safe
                                yield StreamEvent("chunk", {"text": safe})

                        if delta.tool_calls:
                            for tc_delta in delta.tool_calls:
                                idx = tc_delta.index
                                while len(tool_calls_raw) <= idx:
                                    tool_calls_raw.append({"id": "", "name": "", "arguments": ""})
                                if tc_delta.id:
                                    tool_calls_raw[idx]["id"] += tc_delta.id
                                if tc_delta.function and tc_delta.function.name:
                                    tool_calls_raw[idx]["name"] += tc_delta.function.name
                                if tc_delta.function and tc_delta.function.arguments:
                                    tool_calls_raw[idx]["arguments"] += tc_delta.function.arguments

                        if choice.finish_reason:
                            finish_reason = choice.finish_reason

                except openai.AuthenticationError as exc:
                    yield StreamEvent(
                        "error",
                        {"message": (f"Authentication failed — check your API key. ({exc})")},
                    )
                    return
                except openai.RateLimitError as exc:
                    detail = getattr(exc, "message", str(exc))
                    yield StreamEvent(
                        "error",
                        {
                            "message": (
                                "Rate limit exceeded — try a different model or "
                                f"wait a moment. ({detail})"
                            )
                        },
                    )
                    return
                except openai.APIConnectionError as exc:
                    yield StreamEvent(
                        "error",
                        {"message": f"Connection lost during streaming: {exc}"},
                    )
                    return
                except openai.APIStatusError as exc:
                    detail = getattr(exc, "message", str(exc))
                    yield StreamEvent(
                        "error",
                        {"message": f"API error {exc.status_code}: {detail}"},
                    )
                    return
                except Exception as exc:  # noqa: BLE001 — surface unexpected errors
                    yield StreamEvent(
                        "error",
                        {"message": f"Unexpected error during streaming: {exc}"},
                    )
                    return

                # Flush any pending stop-token tail. If a partial token
                # was being held back at end-of-stream, the buffered
                # tail turned out to be benign tail-text — release it
                # so the consumer sees the full final word.
                tail = stripper.flush()
                if tail:
                    accumulated += tail
                    yield StreamEvent("chunk", {"text": tail})

                # What this completion call consumed (ADR-0152 §5.3), before
                # ``messages`` grows by its answer: the estimate counts what
                # was sent.
                if report_usage:
                    yield StreamEvent(
                        "call_usage",
                        {
                            "usage": call_usage
                            or estimate_usage(
                                prompt=[messages, tool_defs],
                                completion=[accumulated, tool_calls_raw or None],
                            ),
                            "model": call_model or active_model,
                        },
                    )

                # --- Tool-call branch ---------------------------------
                if closing:
                    # The closing call may call no tool: whatever it
                    # names all the same is neither run nor kept.
                    tool_calls_raw = []
                if finish_reason == "tool_calls" and tool_calls_raw:
                    assistant_msg: dict[str, Any] = {
                        "role": "assistant",
                        "content": accumulated or None,
                        "tool_calls": [
                            {
                                "id": tc["id"],
                                "type": "function",
                                "function": {
                                    "name": tc["name"],
                                    "arguments": tc["arguments"],
                                },
                            }
                            for tc in tool_calls_raw
                        ],
                    }
                    messages.append(assistant_msg)

                    for tc in tool_calls_raw:
                        yield StreamEvent(
                            "tool_called",
                            {
                                "name": tc["name"],
                                "arguments": tc["arguments"],
                                "tool_call_id": tc["id"],
                            },
                        )
                        try:
                            args = json.loads(tc["arguments"]) if tc["arguments"] else {}
                        except json.JSONDecodeError:
                            args = {}

                        # Run the tool off the event loop.
                        # ``execute_tool`` is synchronous and may block:
                        # the Postgres-native tools drive a DB workflow
                        # via ``run_async_in_fresh_loop``, whose
                        # internal ``Thread.join`` would otherwise
                        # freeze the uvicorn loop for the workflow's
                        # whole duration. ``asyncio.to_thread`` keeps
                        # the loop free to service other SSE turns (and
                        # signal handling) while the tool runs.
                        # ``run_in_turn`` binds this turn's state inside
                        # the worker thread for the call alone, so the
                        # registry's gating and the tools' context and
                        # data cache are this turn's (ADR-0144 §5).
                        result = await asyncio.to_thread(
                            run_in_turn, turn_state, tool_reg.execute_tool, tc["name"], args
                        )

                        # Chart-artefact detection — envelope shape
                        # produced by ``services.tools.chart_tools``.
                        # Two formats coexist: ``generate_chart`` emits
                        # ``chart_format="png"`` with ``image_base64``;
                        # ``render_chart`` emits ``chart_format="plotly"``
                        # with ``spec`` (ADR-0048) plus a best-effort
                        # ``image_base64`` for Telegram. Both keys are always
                        # forwarded so every adapter can branch cleanly;
                        # a missing ``chart_format`` is treated as png.
                        # The large payload (image or spec) is stripped
                        # here — the LLM only ever sees ``llm_response``.
                        llm_text = result
                        try:
                            parsed = json.loads(result)
                            if isinstance(parsed, dict) and parsed.get("__artifact__") == "chart":
                                yield StreamEvent(
                                    "chart_artifact",
                                    {
                                        "chart_format": parsed.get("chart_format", "png"),
                                        "image_base64": parsed.get("image_base64", ""),
                                        "spec": parsed.get("spec"),
                                        "caption": parsed.get("caption", ""),
                                    },
                                )
                                llm_text = parsed.get("llm_response", "Chart generated.")
                            elif (
                                isinstance(parsed, dict)
                                and parsed.get("__artifact__") == "case_write"
                            ):
                                # A case_add write (ADR-0138 §10, D-CS-B-114):
                                # the web chat renders it as a dock line with
                                # Undo; the model sees only the fixed
                                # acknowledgement it repeats to the PM.
                                yield StreamEvent(
                                    "case_write",
                                    {
                                        key: value
                                        for key, value in parsed.items()
                                        if key not in ("__artifact__", "llm_response")
                                    },
                                )
                                llm_text = parsed.get("llm_response", "Added to the case.")
                        except (json.JSONDecodeError, KeyError, TypeError):
                            pass

                        yield StreamEvent(
                            "tool_completed",
                            {
                                "name": tc["name"],
                                "result": llm_text,
                                "tool_call_id": tc["id"],
                            },
                        )
                        messages.append(
                            {
                                "role": "tool",
                                "tool_call_id": tc["id"],
                                "content": llm_text,
                            }
                        )

                    iteration += 1
                    if iteration >= _MAX_TOOL_ITERATIONS and closing_instruction:
                        messages.append({"role": "user", "content": closing_instruction})
                        closing = True
                        continue
                    if iteration >= _MAX_TOOL_ITERATIONS:
                        yield StreamEvent(
                            "chunk",
                            {
                                "text": (
                                    "\n\n[Tool call limit reached. Please rephrase "
                                    "or break into smaller steps.]"
                                )
                            },
                        )
                        # fall through to emit final stream_finished
                    else:
                        continue

                # --- Final response -----------------------------------
                tool_calls: list[ToolCall] = []
                for raw in tool_calls_raw:
                    try:
                        args = json.loads(raw["arguments"]) if raw["arguments"] else {}
                    except json.JSONDecodeError:
                        args = {"_raw": raw["arguments"]}
                    tool_calls.append(ToolCall(id=raw["id"], name=raw["name"], arguments=args))

                msg = Message(
                    role=MessageRole.ASSISTANT,
                    content=accumulated,
                    model=active_model,
                    tool_calls=tool_calls,
                )
                logger.debug(
                    "AIServiceCore.stream_response: complete — %d chars, "
                    "%d tool calls, %d iterations.",
                    len(accumulated),
                    len(tool_calls),
                    iteration,
                )
                yield StreamEvent(
                    "stream_finished",
                    {"message": msg, "iterations": iteration},
                )
                return

            # Safety net — only reachable if the iteration cap is the
            # exit path *and* the loop hits the while-condition check
            # before yielding the final message above.
            msg = Message(
                role=MessageRole.ASSISTANT,
                content=accumulated,
                model=active_model,
            )
            yield StreamEvent(
                "stream_finished",
                {"message": msg, "iterations": iteration},
            )
        finally:
            await client.close()

    # ------------------------------------------------------------------
    # Synchronous one-shot extraction
    # ------------------------------------------------------------------

    def send_one_shot_extraction(
        self,
        messages: list[dict[str, Any]],
        *,
        llm: ResolvedLLM,
        temperature: float = 0.0,
        timeout: float = 120.0,
        max_tokens: int | None = None,
        max_retries: int | None = None,
    ) -> str:
        """Synchronous, non-streaming, no-tools extraction call.

        The request body never
        carries a ``tools`` key, the ``ToolRegistry`` is never queried,
        the response content is returned as a string. Internally this
        wraps the async path in :func:`asyncio.run`, so the request
        traverses ``openai.AsyncOpenAI`` but the public contract stays
        synchronous for the existing scraper / web-research consumers.

        When the calling thread already has a live asyncio event loop
        (a FastAPI request handler, the Telegram bot's loop, any other
        async-driven consumer), the coroutine is dispatched
        to a fresh daemon thread that runs its own ``asyncio.run`` and
        the calling thread blocks on the join. This preserves the
        synchronous contract without colliding with the caller's loop.

        The client comes from :meth:`ResolvedLLM.make_client` and the
        model from ``llm.model`` (ADR-0112 §4b, ADR-0123, ADR-0142) — that
        is what lets the Report Scraper extract on the requesting tenant's
        own credential. Every argument after ``messages`` is keyword-only.

        Args:
            messages: OpenAI-format message list. Sent verbatim.
            llm: This call's resolved endpoint, credential and model
                (ADR-0112 §4b, ADR-0123). Required: the client **and** the
                model come from it.
            temperature: Sampling temperature (default ``0.0``).
            timeout: Per-request timeout in seconds (default ``120``).
            max_tokens: Output budget for this call, at least 1 (ADR-0139 §3).
                With the default the request is unchanged (the web-research
                callers rely on that).
            max_retries: How often the SDK may send this call again after a
                timeout, a connection error, a 429 or a 5xx; at least 0
                (ADR-0139 §3). With the default the SDK's own count stands
                (the web-research callers rely on that). The Reading Desk
                passes ``0``: one file is one request.

        Returns:
            The assistant's response content; empty string when the
            API returns null content.

        Raises:
            ValueError: If ``max_tokens`` is below 1 or ``max_retries`` is
                below 0.
            OutputBudgetExceeded: If ``max_tokens`` is given and the call
                stopped at it.
            openai.OpenAIError: Any error class the SDK raises.
        """
        return self.send_one_shot_extraction_result(
            messages,
            llm=llm,
            temperature=temperature,
            timeout=timeout,
            max_tokens=max_tokens,
            max_retries=max_retries,
        ).content

    def send_one_shot_extraction_result(
        self,
        messages: list[dict[str, Any]],
        *,
        llm: ResolvedLLM,
        temperature: float = 0.0,
        timeout: float = 120.0,
        max_tokens: int | None = None,
        max_retries: int | None = None,
    ) -> OneShotResult:
        """Run the call of :meth:`send_one_shot_extraction` and name the model.

        The same request, the same arguments and the same errors. The result
        carries the response content and the model the provider names in its
        response (ADR-0146) — with an alias, such as the built-in default,
        the model the alias resolved to. The Reading Desk records that name
        with each reading.

        Args:
            messages: OpenAI-format message list. Sent verbatim.
            llm: This call's resolved endpoint, credential and model.
            temperature: Sampling temperature (default ``0.0``).
            timeout: Per-request timeout in seconds (default ``120``).
            max_tokens: Output budget for this call, at least 1.
            max_retries: How often the SDK may send this call again, at
                least 0.

        Returns:
            The response content and the model that answered.

        Raises:
            ValueError: If ``max_tokens`` is below 1 or ``max_retries`` is
                below 0.
            OutputBudgetExceeded: If ``max_tokens`` is given and the call
                stopped at it.
            openai.OpenAIError: Any error class the SDK raises.
        """
        if max_tokens is not None and max_tokens < 1:
            raise ValueError(
                "AIServiceCore.send_one_shot_extraction: `max_tokens` must be at least 1."
            )
        if max_retries is not None and max_retries < 0:
            raise ValueError(
                "AIServiceCore.send_one_shot_extraction: `max_retries` must be at least 0."
            )

        def _run_in_new_loop() -> OneShotResult:
            return asyncio.run(
                self._send_one_shot_extraction_async(
                    messages, llm, temperature, timeout, max_tokens, max_retries
                )
            )

        try:
            asyncio.get_running_loop()
        except RuntimeError:
            # No live loop on this thread — direct path.
            return _run_in_new_loop()

        # A live loop is running on this thread. Scheduling back onto it
        # while we synchronously join would deadlock, so spawn a fresh
        # daemon thread that owns its own loop, capture the result or
        # any raised exception, and re-raise on the caller's thread so
        # callers (WebResearchService, scraper) see the SDK error class
        # verbatim.
        container: dict[str, Any] = {}

        def _runner() -> None:
            try:
                container["result"] = _run_in_new_loop()
            except BaseException as exc:  # noqa: BLE001 — re-raised below
                container["error"] = exc

        worker = threading.Thread(
            target=_runner,
            name="AIServiceCore.one-shot-extraction",
            daemon=True,
        )
        worker.start()
        worker.join()

        if "error" in container:
            raise container["error"]
        return container["result"]

    async def _send_one_shot_extraction_async(
        self,
        messages: list[dict[str, Any]],
        llm: ResolvedLLM,
        temperature: float,
        timeout: float,
        max_tokens: int | None = None,
        max_retries: int | None = None,
    ) -> OneShotResult:
        """Async implementation of :meth:`send_one_shot_extraction_result`.

        ``llm`` is this call's resolution (ADR-0112 §4b, ADR-0123,
        ADR-0142): it supplies both the client and the model.

        ``max_tokens`` is the output budget; a call that stops at it raises
        :class:`OutputBudgetExceeded`. With the default the request is
        unchanged (the web-research callers rely on that).

        ``max_retries`` is how often the SDK may send the call again; ``0``
        sends it once. With the default the client is used as it was built,
        with the SDK's own count (the web-research callers rely on that).
        """
        active_model = llm.model
        client = self._make_async_client(llm)
        try:
            # The retry count belongs to the client, not to the request: a copy
            # of the client carries it. The copy shares the HTTP client that
            # ``client.close()`` closes below.
            sender = client if max_retries is None else client.with_options(max_retries=max_retries)
            kwargs: dict[str, Any] = {
                "model": active_model,
                "messages": messages,
                "temperature": temperature,
                "timeout": timeout,
            }
            if max_tokens is not None:
                kwargs["max_tokens"] = max_tokens
            logger.debug(
                "AIServiceCore.send_one_shot_extraction: model=%s, %d messages",
                active_model,
                len(messages),
            )
            response = await sender.chat.completions.create(**kwargs)
        finally:
            await client.close()
        if max_tokens is not None and response.choices[0].finish_reason == "length":
            # The content is document text: it stays out of the message.
            raise OutputBudgetExceeded(
                f"The one-shot call stopped at its output budget of {max_tokens} tokens."
            )
        content = response.choices[0].message.content
        result = content if content is not None else ""
        logger.debug(
            "AIServiceCore.send_one_shot_extraction: returned %d chars",
            len(result),
        )
        return OneShotResult(content=result, model=_answering_model(response, active_model))

    # ------------------------------------------------------------------
    # Non-streaming structured synthesis (Irene / ADR-0086)
    # ------------------------------------------------------------------

    async def run_synthesis(
        self,
        *,
        system_prompt: str,
        context_messages: list[dict[str, Any]],
        tool: dict[str, Any],
        llm: ResolvedLLM,
        tool_choice: ChatCompletionToolChoiceOptionParam = "auto",
        temperature: float = 0.0,
        timeout: float = 120.0,
    ) -> SynthesisResult:
        """Issue one non-streaming, structured synthesis call (ADR-0086).

        Irene's heartbeat is structurally unlike Shirley's turn: it needs
        a **single, non-streaming** completion offering exactly one tool.
        The finding call (``surface_finding``) leaves ``tool_choice`` at
        its default ``"auto"``, so zero tool calls falls out natively as
        *silence*. A caller that needs the tool called every time forces
        it, as the briefing call does (ADR-0133 §1.3). This method is that
        entry point.

        It deliberately does **not** reuse :meth:`stream_response`:

        * **Not admitted by the turn gate.** The beat is not a turn: it
          executes no tools and does not count against the ceiling
          (ADR-0144 §2.3).
        * **No** iteration loop and **no** tool *execution*. The parsed
          ``surface_finding`` invocations are returned to the caller; the
          Irene beat persists findings itself (they are not a tool
          side-effect).

        Message assembly mirrors :meth:`_stream_response_admitted`: the
        system prompt (when non-empty) is prepended to the context turns.

        Args:
            system_prompt: The Irene system prompt. Prepended as the first
                ``system`` message when non-empty.
            context_messages: The world-state turns to synthesise over, in
                OpenAI message shape. Sent verbatim after the system
                message.
            tool: The OpenAI function-tool dict to offer — for Irene, the
                ``surface_finding`` schema. Passed as the sole entry of
                the request ``tools`` array.
            llm: This beat's resolved endpoint, credential and model
                (ADR-0112 §4b, ADR-0142). Required: the client **and** the
                model (Irene's, which need not equal Shirley's — see
                ``IRENE_MODEL``) come from it, which is what lets one tick
                beat many tenants on their own credentials.
            tool_choice: ``"auto"`` (default) lets the model decide whether
                to call the tool. A named-tool choice
                (``{"type": "function", "function": {"name": …}}``)
                requires that call.
            temperature: Sampling temperature (default ``0.0`` — synthesis
                is deterministic).
            timeout: Per-request timeout in seconds.

        Returns:
            A :class:`SynthesisResult`; an empty ``tool_calls`` list is
            the silence outcome. Its ``usage`` is what the call consumed
            (ADR-0152 §5.3): the response's report, or an estimate from
            what was sent and what came back when it reports none.

        Raises:
            openai.OpenAIError: Any error class the SDK raises on
                connection / auth / status failure. The caller (the beat
                handler) catches these so one tenant's LLM failure does
                not abort the whole tick.
        """
        active_model = llm.model

        messages: list[dict[str, Any]] = list(context_messages)
        if system_prompt:
            messages = [{"role": "system", "content": system_prompt}, *messages]

        client = self._make_async_client(llm)
        try:
            logger.debug(
                "AIServiceCore.run_synthesis: model=%s, %d context messages",
                active_model,
                len(context_messages),
            )
            response = await client.chat.completions.create(
                model=active_model,
                messages=messages,
                tools=[tool],
                tool_choice=tool_choice,
                temperature=temperature,
                timeout=timeout,
                stream=False,
            )
        finally:
            await client.close()

        message = response.choices[0].message
        parsed: list[dict[str, Any]] = []
        for tc in message.tool_calls or []:
            raw_args = tc.function.arguments
            try:
                args = json.loads(raw_args) if raw_args else {}
            except json.JSONDecodeError:
                args = {}
            parsed.append({"name": tc.function.name, "arguments": args, "id": tc.id})

        logger.debug(
            "AIServiceCore.run_synthesis: %d tool call(s) returned.",
            len(parsed),
        )
        return SynthesisResult(
            tool_calls=parsed,
            raw_text=message.content or "",
            model=_answering_model(response, active_model),
            usage=usage_from_report(getattr(response, "usage", None))
            or estimate_usage(
                prompt=[messages, tool],
                completion=[message.content, parsed or None],
            ),
        )

    # ------------------------------------------------------------------
    # System prompt
    # ------------------------------------------------------------------

    def get_system_prompt(self, prompt_name: str = "shirley") -> str:
        """Load a system prompt from ``prompts/Soul_<Name>.md``.

        Parsing rules: extract the content between
        the first triple-backtick fence pair, then append any
        companion context files. Falls back to a minimal default if
        the soul file is missing or malformed.

        Composition is split by persona (ADR-0133 §1.6, D-WD-22). Irene
        (any spelling that resolves to ``Soul_Irene.md``) receives only
        the grounding block and her System Prompt block — her finding
        prompt — and her own fallback. Every other name, unknown ones
        included, takes Shirley's composition: Soul block, generated tool
        inventory and the two ``Shirley_*_Context.md`` files, with
        Shirley's fallback.

        Every return path — the composed prompt and each fallback
        alike — is prefixed with the current-date grounding block
        (:func:`_temporal_grounding_block`, ADR-0127 T1), generated
        fresh here so the date cannot go stale in a long-lived
        process. Temporal grounding must not depend on the soul file
        being intact, hence its presence on the fallbacks too.

        Args:
            prompt_name: Base name of the soul file. Default
                ``"shirley"`` resolves to ``prompts/Soul_Shirley.md``.

        Returns:
            The composed system prompt string, beginning with the
            grounding block.
        """
        persona = prompt_name.capitalize()
        is_irene = persona == "Irene"
        soul_path = _PROMPT_DIR / f"Soul_{persona}.md"
        fallback = _IRENE_FALLBACK if is_irene else _SHIRLEY_FALLBACK
        grounded_fallback = _temporal_grounding_block() + "\n\n" + fallback
        if not soul_path.exists():
            logger.warning(
                "AIServiceCore.get_system_prompt: '%s' not found, using fallback.",
                soul_path,
            )
            return grounded_fallback

        try:
            text = soul_path.read_text(encoding="utf-8")
            first = text.find("```")
            if first == -1:
                logger.warning(
                    "AIServiceCore.get_system_prompt: no ``` fence in '%s', using fallback.",
                    soul_path,
                )
                return grounded_fallback
            start = text.find("\n", first) + 1
            end = text.find("```", start)
            if end == -1:
                logger.warning(
                    "AIServiceCore.get_system_prompt: unclosed ``` fence in '%s', using fallback.",
                    soul_path,
                )
                return grounded_fallback
            prompt = text[start:end].strip()
            if not prompt:
                logger.warning(
                    "AIServiceCore.get_system_prompt: empty fence block in '%s', using fallback.",
                    soul_path,
                )
                return grounded_fallback

            # Irene's finding prompt carries none of Shirley's appended
            # material (ADR-0133 §1.6, D-WD-22).
            if is_irene:
                return _temporal_grounding_block() + "\n\n" + prompt

            # Ground the prompt in the live ToolRegistry: inject the generated
            # tool inventory after the Soul content and before the hand-authored
            # orchestration context that references the tools — "here are your
            # tools" first, then the heuristics for using them (ADR-0012, B8).
            # A registry failure degrades to the un-grounded prompt;
            # ``_render_tool_inventory`` never raises.
            inventory = self._render_tool_inventory()
            if inventory:
                prompt = prompt + "\n\n" + inventory

            context_files = [
                _PROMPT_DIR / "Shirley_ReadingDesk_Context.md",
                _PROMPT_DIR / "Shirley_ToolOrchestration_Context.md",
            ]
            for ctx_path in context_files:
                if ctx_path.exists():
                    try:
                        ctx_text = ctx_path.read_text(encoding="utf-8").strip()
                        if ctx_text:
                            prompt = prompt + "\n\n" + ctx_text
                    except OSError as exc:
                        logger.warning(
                            "AIServiceCore.get_system_prompt: could not read context file '%s': %s",
                            ctx_path,
                            exc,
                        )

            # Prepended last so the grounding block is unconditionally the
            # first content of the prompt — ahead of the Soul, the generated
            # inventory and the orchestration context. Date salience must not
            # compete with them for positional attention (ADR-0127 T1).
            return _temporal_grounding_block() + "\n\n" + prompt
        except OSError as exc:
            logger.error(
                "AIServiceCore.get_system_prompt: could not read '%s': %s",
                soul_path,
                exc,
            )
            return grounded_fallback

    def get_briefing_prompt(self) -> str:
        """Load Irene's briefing prompt from ``prompts/Soul_Irene.md``.

        Returns the fenced block under the H2 heading ``## Briefing
        Prompt`` (ADR-0133 §1.6, D-WD-16), found by heading and never by
        fence position: the file holds two fences, both carrying the same
        inner headings. The block must open before the next H2 heading.
        Like Irene's finding prompt, it carries no tool inventory and no
        context files.

        Every return path is prefixed with the current-date grounding
        block (:func:`_temporal_grounding_block`, ADR-0127 T1). A missing
        file, a missing heading, or a missing, unclosed or empty fence
        returns Irene's grounded fallback.

        Returns:
            The briefing prompt, beginning with the grounding block.
        """
        soul_path = _PROMPT_DIR / "Soul_Irene.md"
        grounded_fallback = _temporal_grounding_block() + "\n\n" + _IRENE_FALLBACK
        if not soul_path.exists():
            logger.warning(
                "AIServiceCore.get_briefing_prompt: '%s' not found, using fallback.",
                soul_path,
            )
            return grounded_fallback

        try:
            text = soul_path.read_text(encoding="utf-8")
        except OSError as exc:
            logger.error(
                "AIServiceCore.get_briefing_prompt: could not read '%s': %s",
                soul_path,
                exc,
            )
            return grounded_fallback

        heading = _BRIEFING_HEADING_RE.search(text)
        if heading is None:
            logger.warning(
                "AIServiceCore.get_briefing_prompt: no '## Briefing Prompt' heading in '%s', "
                "using fallback.",
                soul_path,
            )
            return grounded_fallback

        next_h2 = _H2_LINE_RE.search(text, heading.end())
        section_end = next_h2.start() if next_h2 is not None else len(text)
        opening = _FENCE_LINE_RE.search(text, heading.end(), section_end)
        if opening is None:
            logger.warning(
                "AIServiceCore.get_briefing_prompt: no ``` fence under '## Briefing Prompt' "
                "in '%s', using fallback.",
                soul_path,
            )
            return grounded_fallback

        start = text.find("\n", opening.start()) + 1
        closing = _FENCE_LINE_RE.search(text, start) if start > 0 else None
        if closing is None:
            logger.warning(
                "AIServiceCore.get_briefing_prompt: unclosed ``` fence in '%s', using fallback.",
                soul_path,
            )
            return grounded_fallback

        prompt = text[start : closing.start()].strip()
        if not prompt:
            logger.warning(
                "AIServiceCore.get_briefing_prompt: empty fence block in '%s', using fallback.",
                soul_path,
            )
            return grounded_fallback

        return _temporal_grounding_block() + "\n\n" + prompt

    # ------------------------------------------------------------------
    # Private helpers
    # ------------------------------------------------------------------

    def _render_tool_inventory(self) -> str:
        """Render a Markdown inventory of the currently registered tools.

        The :class:`~services.tool_registry.ToolRegistry` is the single
        source of truth for which tools exist and what they do (ADR-0012).
        This block is generated at prompt-assembly time and injected into the
        system prompt so the prompt's tool list can never drift from the tools
        actually exposed to the model via the API ``tools`` field — the very
        drift B8 removes by construction.

        Each line carries the tool name, the first sentence of its description
        (kept short — the full description still reaches the model through the
        API ``tools`` field), and its declared
        :class:`~services.tool_classes.ToolClass`. Ordering follows registry
        insertion order, which is deterministic.

        Returns:
            A Markdown section headed ``## Your currently available tools``,
            or an empty string if the registry is empty or cannot be read.
            Never raises — a registry failure degrades the prompt to its
            un-grounded form.
        """
        try:
            registry = tool_registry.get_tool_registry()
            tool_defs = registry.get_tool_definitions()
        except Exception as exc:  # noqa: BLE001 — grounding must never break prompt assembly
            logger.warning(
                "AIServiceCore._render_tool_inventory: could not read the tool "
                "registry; system prompt will be un-grounded: %s",
                exc,
            )
            return ""

        if not tool_defs:
            return ""

        lines = ["## Your currently available tools", ""]
        for tool_def in tool_defs:
            fn = tool_def.get("function", {})
            name = fn.get("name")
            if not name:
                continue
            first_sentence = self._first_sentence(fn.get("description") or "")
            try:
                trust_suffix = f" _({registry.get_tool_class(name).value})_"
            except Exception:  # noqa: BLE001 — trust annotation is best-effort
                trust_suffix = ""
            if first_sentence:
                lines.append(f"- **{name}** — {first_sentence}{trust_suffix}")
            else:
                lines.append(f"- **{name}**{trust_suffix}")
        return "\n".join(lines)

    @staticmethod
    def _first_sentence(description: str) -> str:
        """Return the leading sentence of a tool description.

        Collapses internal whitespace (descriptions may span several lines)
        and returns the text up to and including the first sentence-final
        period. Keeps the inventory block compact while the full description
        still reaches the model via the API ``tools`` field.

        Args:
            description: The full tool description.

        Returns:
            The first sentence, or the whole collapsed string (with a trailing
            period appended) if it contains no sentence break. Empty string for
            empty input.
        """
        flat = " ".join(description.split())
        if not flat:
            return ""
        idx = flat.find(". ")
        if idx != -1:
            return flat[: idx + 1]
        return flat if flat.endswith(".") else flat + "."

    def _register_default_tools(self) -> None:
        """Import tool modules to trigger their registry.register_tool calls.

        Six tool modules: the chart and web research
        modules, plus ``investment_tools`` (the Postgres-native
        investment read tools for the web chat surface, ADR-0047) and
        ``analysis_tools`` (the back-office analysis tools —
        limit coverage, the SAA-hypothetical comparison, and portfolio
        statistics, ADR-0069). Both Postgres-native modules are imported
        here but only become *reachable* once a consumer populates
        the tool-execution context — when no context is set they degrade
        gracefully (see ``services/tools/investment_tools.py`` and
        ``services/tools/analysis_tools.py``). The fifth, ``case_tools``,
        registers the three case reads — ``list_cases``, ``get_case`` and
        ``search_cases`` — and the one write, ``case_add`` (ADR-0138 §10),
        and degrades the same way. The sixth, ``reading_tools``,
        registers the three reading reads — ``list_readings``,
        ``get_reading`` and ``search_readings`` (ADR-0139 §8) — as
        untrusted external reads, and degrades the same way.

        Imports happen at first instance construction; Python's import
        cache prevents re-registration on subsequent instantiations.

        These are the project's one sanctioned function-level imports
        (``AGENTS.md``, "Dependency rules"): the web-research tool imports
        this module through :mod:`services.web_research`, so the core can
        load the tool modules only once it exists itself. Registering the
        tools from the composition root instead is a roadmap item.
        """
        # The order below is the order the tools are registered in, and so the
        # order in which the model is offered them. Do not sort it.
        # isort: off
        import services.tools.chart_tools  # noqa: PLC0415 - see docstring
        import services.tools.web_research_tool  # noqa: PLC0415 - see docstring
        import services.tools.investment_tools  # noqa: PLC0415 - see docstring
        import services.tools.analysis_tools  # noqa: PLC0415 - see docstring
        import services.tools.case_tools  # noqa: PLC0415 - see docstring
        import services.tools.reading_tools  # noqa: F401, PLC0415 - see docstring
        # isort: on

        logger.info("AIServiceCore: default tools registered with ToolRegistry.")


def get_ai_service_core() -> AIServiceCore:
    """Return the application-wide :class:`AIServiceCore` singleton.

    Lazy on first call; thereafter every call returns the same
    instance (ADR-0010).

    Returns:
        The shared :class:`AIServiceCore` instance.
    """
    global _instance
    if _instance is None:
        _instance = AIServiceCore()
        logger.debug("AIServiceCore singleton created.")
    return _instance


__all__ = [
    "AIServiceCore",
    "EventType",
    "OneShotResult",
    "ResolvedLLM",
    "StreamEvent",
    "SynthesisResult",
    "get_ai_service_core",
]
