# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (c) 2025-2026 Sönke Pinkernelle

"""The per-turn state of one AI turn and the context variable that carries it.

A turn's gating state (ADR-0022, ADR-0137 §3.1), its tool-execution context
(ADR-0047) and its data-handle cache (ADR-0048) belong to the turn, not to the
process: :class:`TurnState` holds all three, and the core keeps one as a local
of each turn (ADR-0144 §5).

The state reaches the tools through one :mod:`contextvars` variable. It is
bound only for the duration of a tool dispatch (:func:`run_in_turn`, inside
the worker thread that runs the tool) or of a synchronous scope
(:func:`turn_scope`). It is never set across a ``yield`` of an async
generator, because a generator's teardown may run in another context, where a
reset would fail and the value would outlive the turn in the consumer's
context.

Layering: standard library plus :mod:`services.tool_classes`;
:class:`~services.tools._tool_context.ToolExecutionContext` is imported for
type checking only, so ``services/tools/_tool_context.py`` can import this
module without a cycle.
"""

from __future__ import annotations

from collections import OrderedDict
from collections.abc import Callable, Generator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, TypeVar

from services.tool_classes import ToolClass

if TYPE_CHECKING:
    from services.tools._tool_context import ToolExecutionContext

T = TypeVar("T")


@dataclass
class TurnState:
    """The state of one AI turn (ADR-0144 §5).

    Attributes:
        allowed_tools: The turn's tool allowlist (ADR-0137 §3.1); ``None``
            means every registered tool may run.
        locked_classes: The :class:`~services.tool_classes.ToolClass`
            members locked for the rest of the turn (ADR-0022).
        tool_context: The tool-execution context the Postgres-native tools
            read, or ``None`` when the turn carries none.
        data_cache: The data-handle cache (ADR-0048), handle → envelope, in
            insertion order.
        turn_open: ``True`` while a turn's gating applies. A state bound by
            a synchronous caller outside a turn (``set_tool_context``,
            ``store_tool_data``, or ``ToolRegistry.end_turn``) carries
            ``False``, and the registry treats it as no turn (ADR-0144 §6).
    """

    allowed_tools: frozenset[str] | None = None
    locked_classes: set[ToolClass] = field(default_factory=set)
    tool_context: ToolExecutionContext | None = None
    data_cache: OrderedDict[str, dict] = field(default_factory=OrderedDict)
    turn_open: bool = False


_TURN_STATE: ContextVar[TurnState | None] = ContextVar("turn_state", default=None)


def current_turn_state() -> TurnState | None:
    """Return the turn state bound in the calling context.

    Returns:
        The bound :class:`TurnState`, or ``None`` when nothing is bound.
    """
    return _TURN_STATE.get()


@contextmanager
def turn_scope(state: TurnState) -> Generator[TurnState, None, None]:
    """Bind ``state`` for the duration of a synchronous block.

    The binding is reset with its token when the block exits, normally or by
    an exception, so set and reset always happen in the same context. Do not
    enter it across a ``yield`` of an async generator.

    Args:
        state: The turn state to bind.

    Yields:
        ``state``.
    """
    token = _TURN_STATE.set(state)
    try:
        yield state
    finally:
        _TURN_STATE.reset(token)


def run_in_turn(state: TurnState, fn: Callable[..., T], *args: Any) -> T:
    """Call ``fn(*args)`` with ``state`` bound and return its result.

    This is what the core hands to :func:`asyncio.to_thread` for a tool
    dispatch: the worker thread runs in a copy of the caller's context, and
    the binding lives exactly as long as the call.

    Args:
        state: The turn state to bind.
        fn: The callable to run.
        *args: Positional arguments for ``fn``.

    Returns:
        Whatever ``fn`` returns.
    """
    with turn_scope(state):
        return fn(*args)


def ensure_turn_state() -> TurnState:
    """Return the turn state bound in the calling context, binding a new one if none is.

    For the synchronous wrappers outside the core
    (``ToolRegistry.begin_turn``, ``set_tool_context``, ``store_tool_data``):
    a new state is bound with ``turn_open`` false and stays bound in the
    calling context until :func:`unbind_turn_state`. The core never calls it,
    and it must not be called from inside an async generator.

    Returns:
        The bound :class:`TurnState`.
    """
    state = _TURN_STATE.get()
    if state is None:
        state = TurnState()
        _TURN_STATE.set(state)
    return state


def unbind_turn_state() -> None:
    """Set the context variable to ``None`` in the calling context.

    For synchronous callers and the test fixture only; the core never calls
    it.
    """
    _TURN_STATE.set(None)
