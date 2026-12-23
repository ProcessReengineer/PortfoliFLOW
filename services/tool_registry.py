# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (c) 2025-2026 Sönke Pinkernelle

"""Central registry for AI-callable tools.

Tools are plain Python functions registered with their OpenAI function-calling
schema. The AIService queries this registry to build the ``tools`` parameter
for API calls, and dispatches tool calls through it for execution.

Adding a new tool requires only:

1. Write the tool function in ``services/tools/``.
2. Call ``registry.register_tool(...)`` — typically at module import time.
   The call must declare a :class:`~services.tool_classes.ToolClass`; silent
   defaults are not permitted (ADR-0022).

No changes to AIServiceCore or ToolRegistry code are needed.

Usage::

    from services.tool_classes import ToolClass
    from services.tool_registry import get_tool_registry

    reg = get_tool_registry()
    reg.register_tool(
        name="list_investments",
        function=list_investments,
        description="List every investment of the active tenant.",
        parameters={"type": "object", "properties": {}, "required": []},
        tool_class=ToolClass.READ_INTERNAL,
    )

    tool_defs = reg.get_tool_definitions()
    result = reg.execute_tool("list_investments", {})

Per-turn gating (ADR-0022)
--------------------------

A "user turn" is scoped to a single ``AIServiceCore.stream_response()`` invocation
together with its complete tool-execution loop. The turn's gating state — its
tool allowlist and its locked classes — is not held by the registry: it lives
in the turn's :class:`~services.turn_state.TurnState`, which the core binds for
the duration of each tool dispatch (ADR-0144 §5). :meth:`ToolRegistry.execute_tool`
reads the bound state; the registry itself holds only the registrations, which
are process-wide.

Once any tool of class :attr:`~services.tool_classes.ToolClass.READ_EXTERNAL_UNTRUSTED`
executes within a turn, subsequent attempts to call a tool of class
:attr:`~services.tool_classes.ToolClass.WRITE_INTERNAL` or
:attr:`~services.tool_classes.ToolClass.EXTERNAL_EFFECT` are refused by
:meth:`ToolRegistry.execute_tool`. The refusal is returned as an error string,
not raised, so the tool-calling loop can surface it to the model; the tool
function itself is never invoked.

Outside a turn — nothing bound, or a bound state whose turn is not open —
:meth:`ToolRegistry.execute_tool` fails closed for writes (ADR-0144 §6):
``WRITE_INTERNAL`` and ``EXTERNAL_EFFECT`` tools are refused with a refusal
string, the two read classes run, and nothing is locked.

:meth:`ToolRegistry.begin_turn` and :meth:`ToolRegistry.end_turn` remain as
synchronous wrappers for callers outside the core, such as the test suites:
they open and close the gating of the state bound in the calling context. The
core calls neither.

Trust delimiters (ADR-0022)
---------------------------

Tools registered with ``wraps_result_as_untrusted=True`` have their return
value wrapped in an ``<external_content source="..." fetched_at="..."
trust="untrusted">...</external_content>`` block by :meth:`execute_tool`
before the string reaches the AIService tool-execution loop. The flag is
only valid for tools of class
:attr:`~services.tool_classes.ToolClass.READ_EXTERNAL_UNTRUSTED`; declaring
it on any other class is a programming error and raises :class:`ToolRegistryError`.

A tool that wants to supply the real resolved URL and fetch timestamp returns
a JSON string with keys ``source``, ``fetched_at``, and ``body``; the registry
unpacks those and uses them as the wrapper's attributes. A tool that returns a
plain string (or malformed JSON) still gets wrapped, with ``source`` defaulting
to ``"tool:<tool_name>"`` and ``fetched_at`` defaulting to the current UTC
time; the fallback is logged at WARNING so mis-shaped tool envelopes do not
pass silently.

The wrapper keeps its own delimiters unambiguous (D-HS-4-12). In the body,
every ``<`` that opens or closes an ``external_content`` tag, in any case,
gets a space after it, so that text from outside can neither end the block
early nor open a second one. In ``source`` and ``fetched_at``, runs of
whitespace collapse to one space and ``"``, ``<`` and ``>`` are written as
``&quot;``, ``&lt;`` and ``&gt;``; ``&`` stays, so that a URL reads as it was.
The format of the block is ADR-0022's and does not change.

A tool that raises
------------------

:meth:`execute_tool` answers ``Tool '<name>' failed: <type>``. The model gets
the exception's type and nothing of its text, which can carry a path, a
statement or a stored value; the text goes to the log with the traceback
(D-HS-4-11). The answer is not wrapped and locks nothing: nothing the tool
fetched is in it.

See ADR-0022 (``docs/adr/0022-tool-trust-classes-and-gating-policy.md``) for
the decision record and rationale.
"""

from __future__ import annotations

import json
import logging
import re
from datetime import datetime, timezone
from typing import Any
from collections.abc import Callable

from core.exceptions import PortfoliFlowError
from services.tool_classes import ToolClass
from services.turn_state import current_turn_state, ensure_turn_state

logger = logging.getLogger(__name__)

_instance: ToolRegistry | None = None


# Classes that are locked for the remainder of a turn once a
# READ_EXTERNAL_UNTRUSTED tool has executed (ADR-0022).
_LOCKED_AFTER_UNTRUSTED_FETCH: frozenset[ToolClass] = frozenset(
    {ToolClass.WRITE_INTERNAL, ToolClass.EXTERNAL_EFFECT}
)

#: ``<``, an optional ``/`` and optional whitespace before ``external_content``,
#: in any case: the wrapper's own delimiter. The pattern of the reading tools'
#: ``_DELIMITER`` (``services/tools/reading_tools.py``, D-RD-3-5).
_DELIMITER = re.compile(r"<(?=/?\s*external_content)", re.IGNORECASE)

#: What an attribute value must not carry: the quote that ends it and the
#: brackets of a tag. ``&`` is left alone so that a URL reads as it was.
_ATTRIBUTE_ESCAPES = str.maketrans({'"': "&quot;", "<": "&lt;", ">": "&gt;"})


def _inert_body(body: str) -> str:
    """Break the wrapper's delimiter in ``body``: a space after each such ``<``."""
    return _DELIMITER.sub("< ", body)


def _attribute(value: str) -> str:
    """``value`` on one line, with ``"``, ``<`` and ``>`` escaped."""
    return " ".join(value.split()).translate(_ATTRIBUTE_ESCAPES)


def _wrap_untrusted(tool_name: str, raw_result: str) -> str:
    """Wrap a tool's raw result in ``<external_content>`` delimiters (ADR-0022).

    If ``raw_result`` is a JSON object carrying ``source``, ``fetched_at``,
    and ``body`` keys, those values are used for the wrapper attributes and
    body. Otherwise the raw string is treated as the body, ``source`` defaults
    to ``tool:<tool_name>``, ``fetched_at`` defaults to ``datetime.now(UTC)``,
    and a WARNING is logged so malformed envelopes don't pass unnoticed. A
    ``source`` or ``fetched_at`` that is empty or only whitespace counts as
    not given.

    Whatever the values are, exactly one block comes back (D-HS-4-12): the
    body passes :func:`_inert_body` and both attributes pass
    :func:`_attribute`.

    Args:
        tool_name: The registered tool name (used only for the fallback
            ``source`` attribute and the warning log).
        raw_result: The string returned by the tool function.

    Returns:
        A single ``<external_content>`` block with ``trust="untrusted"``.
    """
    source = f"tool:{tool_name}"
    fetched_at = datetime.now(timezone.utc).isoformat()
    body = raw_result
    try:
        parsed = json.loads(raw_result)
    except (json.JSONDecodeError, TypeError):
        parsed = None

    if isinstance(parsed, dict) and "body" in parsed:
        body_val = parsed.get("body", "")
        body = body_val if isinstance(body_val, str) else json.dumps(body_val)
        src = parsed.get("source")
        if isinstance(src, str) and src.strip():
            source = src
        ts = parsed.get("fetched_at")
        if isinstance(ts, str) and ts.strip():
            fetched_at = ts
    else:
        logger.warning(
            "ToolRegistry: tool '%s' declared wraps_result_as_untrusted=True "
            "but did not return a JSON envelope with 'body' key; falling back "
            "to raw-string wrapping with source='%s'.",
            tool_name,
            source,
        )

    return (
        f'<external_content source="{_attribute(source)}" '
        f'fetched_at="{_attribute(fetched_at)}" '
        f'trust="untrusted">\n{_inert_body(body)}\n</external_content>'
    )


class ToolRegistryError(PortfoliFlowError):
    """Raised on ToolRegistry misconfiguration.

    Currently: registration of a tool without a declared
    :class:`~services.tool_classes.ToolClass` (ADR-0022 fail-fast requirement),
    and a per-turn tool allowlist naming an unregistered tool (ADR-0137 §3.1).
    """


class ToolRegistry:
    """Registry mapping tool names to callables and their API schemas.

    The per-turn gating state — the tool allowlist (ADR-0137 §3.1) and the
    classes locked for the rest of a turn (ADR-0022) — is not an attribute of
    the registry: it lives in the turn's :class:`~services.turn_state.TurnState`
    and is read through :func:`~services.turn_state.current_turn_state`
    (ADR-0144 §5).

    Attributes:
        _tools: Internal dict mapping tool name to a dict with keys
            ``'function'``, ``'description'``, ``'parameters'``,
            ``'tool_class'``.
    """

    def __init__(self) -> None:
        self._tools: dict[str, dict[str, Any]] = {}

    def register_tool(
        self,
        name: str,
        function: Callable[..., str],
        description: str,
        parameters: dict[str, Any],
        tool_class: ToolClass | None = None,
        wraps_result_as_untrusted: bool = False,
    ) -> None:
        """Register a tool that the AI can call.

        Args:
            name: Unique tool name (snake_case, e.g. ``"list_investments"``).
            function: The callable to execute. Must accept keyword arguments
                matching the parameter schema and return a string result.
            description: Human-readable description shown to the model.
                The model uses this to decide when to call the tool.
            parameters: JSON Schema object describing the function's parameters
                in OpenAI function-calling format.
            tool_class: The :class:`~services.tool_classes.ToolClass` this tool
                belongs to (ADR-0022). A valid ``ToolClass`` member is
                required; passing ``None`` or any non-``ToolClass`` value —
                including omitting the argument — raises
                :class:`ToolRegistryError` immediately. The default is ``None``
                purely so that the check fires inside this method and produces
                a typed error instead of a bare ``TypeError`` from Python's
                argument binding.
            wraps_result_as_untrusted: If ``True``, :meth:`execute_tool` wraps
                the tool's return value in ``<external_content>`` delimiters
                before returning it, per the trust-level rules of ADR-0022.
                Only valid for tools of class
                :attr:`~services.tool_classes.ToolClass.READ_EXTERNAL_UNTRUSTED`;
                declaring it on any other class is a programming error and
                raises :class:`ToolRegistryError`.

        Raises:
            ValueError: If a tool with this name is already registered.
            ToolRegistryError: If ``tool_class`` is not a valid
                :class:`ToolClass` member (ADR-0022 fail-fast), or if
                ``wraps_result_as_untrusted`` is set on a tool that is not
                :attr:`~services.tool_classes.ToolClass.READ_EXTERNAL_UNTRUSTED`.
        """
        if not isinstance(tool_class, ToolClass):
            raise ToolRegistryError(
                f"Tool '{name}' must declare a ToolClass (ADR-0022); "
                f"got {tool_class!r} ({type(tool_class).__name__})."
            )
        if wraps_result_as_untrusted and tool_class is not ToolClass.READ_EXTERNAL_UNTRUSTED:
            raise ToolRegistryError(
                f"Tool '{name}' sets wraps_result_as_untrusted=True but its "
                f"class is {tool_class.value}. The wrapping flag is only "
                "valid for READ_EXTERNAL_UNTRUSTED tools (ADR-0022)."
            )
        if name in self._tools:
            raise ValueError(f"Tool '{name}' is already registered.")
        self._tools[name] = {
            "function": function,
            "description": description,
            "parameters": parameters,
            "tool_class": tool_class,
            "wraps_result_as_untrusted": wraps_result_as_untrusted,
        }
        logger.info(
            "Registered tool '%s' (class=%s, wraps_untrusted=%s).",
            name,
            tool_class.value,
            wraps_result_as_untrusted,
        )

    def unregister_tool(self, name: str) -> bool:
        """Remove a tool from the registry.

        Args:
            name: The tool name to remove.

        Returns:
            True if the tool was found and removed, False otherwise.
        """
        if name not in self._tools:
            return False
        del self._tools[name]
        logger.info("Unregistered tool '%s'.", name)
        return True

    def get_tool_definitions(self, names: frozenset[str] | None = None) -> list[dict[str, Any]]:
        """Return the registered tools in OpenAI function-calling format.

        Args:
            names: Return only the tools with these names, in registry order;
                ``None`` returns every registered tool.

        Returns:
            List of tool definition dicts. Empty list if no tools registered.
        """
        return [
            {
                "type": "function",
                "function": {
                    "name": name,
                    "description": tool["description"],
                    "parameters": tool["parameters"],
                },
            }
            for name, tool in self._tools.items()
            if names is None or name in names
        ]

    def get_tool_class(self, name: str) -> ToolClass:
        """Return the declared :class:`ToolClass` of a registered tool.

        Args:
            name: The tool name to look up.

        Returns:
            The tool's :class:`~services.tool_classes.ToolClass`.

        Raises:
            KeyError: If no tool with this name is registered.
        """
        if name not in self._tools:
            raise KeyError(f"Tool '{name}' is not registered.")
        return self._tools[name]["tool_class"]

    def begin_turn(self, allowed_tools: frozenset[str] | None = None) -> None:
        """Open the gating of a turn in the calling context.

        A synchronous wrapper for callers outside the core, such as the test
        suites: it takes the turn state bound in the calling context, or binds
        a new one, clears its locked classes, sets its allowlist and marks its
        turn open. The core does not call it — it keeps its turn state as a
        local and binds it per tool dispatch (ADR-0144 §5). It must not be
        called from inside an async generator, whose teardown may run in
        another context.

        Args:
            allowed_tools: The tool allowlist for this turn (ADR-0137 §3.1):
                :meth:`execute_tool` refuses every other name until
                :meth:`end_turn` clears it. ``None`` means every registered
                tool may run.

        Raises:
            ToolRegistryError: If ``allowed_tools`` names a tool that is not
                registered.
        """
        if allowed_tools is not None:
            unknown = allowed_tools - set(self._tools)
            if unknown:
                raise ToolRegistryError(f"Allowlist names unregistered tools: {sorted(unknown)}")
        state = ensure_turn_state()
        state.locked_classes = set()
        state.allowed_tools = allowed_tools
        state.turn_open = True
        if allowed_tools is None:
            logger.debug("ToolRegistry.begin_turn: per-turn lock state cleared.")
        else:
            logger.debug(
                "ToolRegistry.begin_turn: per-turn lock state cleared; allowlist of %d tools.",
                len(allowed_tools),
            )

    def end_turn(self) -> None:
        """Close the gating of the turn bound in the calling context.

        A synchronous wrapper for callers outside the core, such as the test
        suites: if a turn state is bound, its locked classes and allowlist are
        cleared and its turn is marked closed; the state stays bound, its tool
        context and data cache untouched. The core does not call it
        (ADR-0144 §5), and it must not be called from inside an async
        generator.
        """
        state = current_turn_state()
        if state is not None:
            state.locked_classes = set()
            state.allowed_tools = None
            state.turn_open = False
        logger.debug("ToolRegistry.end_turn: per-turn lock state cleared.")

    def execute_tool(self, name: str, arguments: dict[str, Any]) -> str:
        """Execute a registered tool with the given arguments.

        Tool failures are caught and returned as error strings — they never
        crash the tool-execution loop. The string names the exception's type
        and nothing of its text, which goes to the log with the traceback
        (D-HS-4-11). The gating state is read from the turn
        state bound in the calling context (ADR-0144 §5). Inside an open turn,
        if the turn's tool allowlist does not name the tool (ADR-0137 §3.1),
        or the tool's class is currently locked by per-turn gating (ADR-0022),
        the call is refused and a refusal string is returned; the tool
        function is not invoked. Outside an open turn, ``WRITE_INTERNAL`` and
        ``EXTERNAL_EFFECT`` tools are refused the same way, the read classes
        run, and nothing is locked (ADR-0144 §6).

        Args:
            name: The tool name (must be registered).
            arguments: Dict of keyword arguments matching the tool's schema.

        Returns:
            The tool's string result, an allowlist-refusal string if the turn's
            allowlist does not name the tool, a gated-refusal string if the
            tool's class is locked for this turn, an outside-a-turn refusal
            string for a write or effect tool with no open turn, or an error
            description if the tool is unknown or raises an exception.
        """
        if name not in self._tools:
            error_msg = f"Unknown tool '{name}'. Available: {sorted(self._tools.keys())}"
            logger.error(error_msg)
            return error_msg

        bound = current_turn_state()
        turn = bound if bound is not None and bound.turn_open else None

        if turn is not None and turn.allowed_tools is not None and name not in turn.allowed_tools:
            refusal = (
                f"Tool '{name}' is not offered on this turn: the turn runs under a "
                "tool allowlist and the tool was not in it. It was not executed."
            )
            logger.warning(
                "ToolRegistry.execute_tool: refused '%s' — not in this turn's allowlist.",
                name,
            )
            return refusal

        tool = self._tools[name]
        tool_class: ToolClass = tool["tool_class"]

        if turn is None and tool_class in _LOCKED_AFTER_UNTRUSTED_FETCH:
            refusal = (
                f"Tool '{name}' (class={tool_class.value}) was not executed: "
                "WRITE_INTERNAL / EXTERNAL_EFFECT tools run only inside a turn "
                "(ADR-0144)."
            )
            logger.warning("ToolRegistry.execute_tool: %s", refusal)
            return refusal

        if turn is not None and tool_class in turn.locked_classes:
            refusal = (
                f"Tool '{name}' (class={tool_class.value}) is locked for the "
                "remainder of this turn: a READ_EXTERNAL_UNTRUSTED tool has "
                "already executed, and WRITE_INTERNAL / EXTERNAL_EFFECT tools "
                "are gated for the rest of the turn (ADR-0022). The user's "
                "next turn starts with a fresh, unlocked state."
            )
            logger.warning(
                "ToolRegistry.execute_tool: refused '%s' (class=%s) — locked for turn.",
                name,
                tool_class.value,
            )
            return refusal

        try:
            result = tool["function"](**arguments)
            logger.debug("Tool '%s' executed successfully.", name)
        except Exception as exc:  # noqa: BLE001 — deliberate broad catch
            # The model gets the type only; the text goes to the log (D-HS-4-11).
            kind = type(exc).__name__
            logger.error("Tool '%s' failed: %s: %s", name, kind, exc, exc_info=True)
            return f"Tool '{name}' failed: {kind}"

        # Successful execution of an untrusted fetch locks the dangerous
        # classes for the remainder of this turn (ADR-0022). Outside an
        # open turn there is nothing to lock (ADR-0144 §6).
        if turn is not None and tool_class is ToolClass.READ_EXTERNAL_UNTRUSTED:
            newly_locked = _LOCKED_AFTER_UNTRUSTED_FETCH - turn.locked_classes
            if newly_locked:
                turn.locked_classes |= _LOCKED_AFTER_UNTRUSTED_FETCH
                logger.info(
                    "ToolRegistry.execute_tool: '%s' executed; locking %s "
                    "for remainder of turn (ADR-0022).",
                    name,
                    sorted(c.value for c in newly_locked),
                )

        result_str = str(result)
        if tool.get("wraps_result_as_untrusted"):
            return _wrap_untrusted(name, result_str)
        return result_str

    def list_tools(self) -> list[str]:
        """Return a sorted list of all registered tool names."""
        return sorted(self._tools.keys())

    def has_tool(self, name: str) -> bool:
        """Check whether a tool is registered.

        Args:
            name: The tool name to look up.

        Returns:
            True if the tool exists in the registry.
        """
        return name in self._tools


def get_tool_registry() -> ToolRegistry:
    """Return the application-wide ToolRegistry singleton.

    Returns:
        The global ToolRegistry instance.
    """
    global _instance
    if _instance is None:
        _instance = ToolRegistry()
    return _instance
