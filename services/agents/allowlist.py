# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (c) 2025-2026 Sönke Pinkernelle

"""The tools a work step is offered (ADR-0152 §6.2).

    An agent's tools are read tools. The allowlist of a work step holds the
    ``READ_INTERNAL`` tools except the two chart tools, and the three reading
    tools. It never holds ``case_add``, never ``web_research``, and never a
    tool of class ``WRITE_INTERNAL`` or ``EXTERNAL_EFFECT``.

The list is derived from the registry's classes, not typed out:

* every tool of class ``READ_INTERNAL`` is on it, except the names in
  :data:`CHART_TOOLS` — a job's result holds no chart (ADR-0152 §15);
* of class ``READ_EXTERNAL_UNTRUSTED``, only the names in
  :data:`READING_TOOLS`. A tool of that class is **not** on the list by its
  class: ``web_research`` hands text a model chose to a third party, and so
  would a search service or a data vendor's query interface. Such a tool
  comes onto an agent's list only by a decision of record of its own
  (ADR-0152 §6.4) — and then by its name, here;
* no tool of any other class, whatever its name.

The list is one of the two places that keep a tenant's holdings inside the
instance (ADR-0152 §6.1); ``tests/services/agents/test_allowlist.py`` pins it
against the registry as shipped and guards the rule on a registry of its own.
"""

from __future__ import annotations

from typing import Final

from services.tool_classes import ToolClass
from services.tool_registry import ToolRegistry

CHART_TOOLS: Final[frozenset[str]] = frozenset({"generate_chart", "render_chart"})
"""The ``READ_INTERNAL`` tools a work step is not offered (ADR-0152 §6.2)."""

READING_TOOLS: Final[frozenset[str]] = frozenset(
    {"list_readings", "get_reading", "search_readings"}
)
"""The ``READ_EXTERNAL_UNTRUSTED`` tools a work step is offered (ADR-0152 §6.2)."""


def work_step_tools(registry: ToolRegistry) -> frozenset[str]:
    """Return the names of the tools a work step is offered.

    Args:
        registry: The tool registry the step's turn runs on.

    Returns:
        The allowlist for ``AIServiceCore.stream_response(tool_names=…)``:
        the registered ``READ_INTERNAL`` tools without the chart tools, and
        the reading tools that are registered as ``READ_EXTERNAL_UNTRUSTED``.
    """
    allowed: set[str] = set()
    for name in registry.list_tools():
        tool_class = registry.get_tool_class(name)
        if tool_class is ToolClass.READ_INTERNAL:
            if name not in CHART_TOOLS:
                allowed.add(name)
        elif tool_class is ToolClass.READ_EXTERNAL_UNTRUSTED and name in READING_TOOLS:
            allowed.add(name)
    return frozenset(allowed)


__all__ = ["CHART_TOOLS", "READING_TOOLS", "work_step_tools"]
