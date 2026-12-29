# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (c) 2025-2026 Sönke Pinkernelle

"""The tools a work step is offered, and the guard on them (ADR-0152 §6.2, §14).

Three proofs. The tripwire pins the list against the registry as shipped, so
a new tool fails here until someone decides whether an agent may use it. The
guard reads the class of every tool on the list. And the rule itself is
exercised on a registry of the test's own, holding a tool of every class —
among them an outside read that no decision of record has admitted.

The plan tool is no registry tool (ADR-0152 §2.1): it is not registered, so
no turn is ever offered it and the voice call's tripwire stays untouched.
"""

from __future__ import annotations

from services.agents.allowlist import CHART_TOOLS, READING_TOOLS, work_step_tools
from services.agents.plan import PLAN_TOOL_NAME
from services.ai_service_core import AIServiceCore
from services.tool_classes import ToolClass
from services.tool_registry import ToolRegistry, get_tool_registry
from services.voice_call import CALL_TOOL_ALLOWLIST

#: ADR-0152 §6.2 on the registry as shipped: the ``READ_INTERNAL`` tools
#: without the two chart tools, and the three reading tools.
_WORK_STEP_TOOLS: frozenset[str] = frozenset(
    {
        "get_case",
        "get_investment_data",
        "get_investment_detail",
        "get_investment_nav_history",
        "get_limit_coverage",
        "get_portfolio_overview",
        "get_portfolio_statistics",
        "get_reading",
        "get_saa_configuration",
        "get_saa_hypothetical_comparison",
        "list_cases",
        "list_investments",
        "list_readings",
        "search_cases",
        "search_readings",
    }
)

_FORBIDDEN_CLASSES: frozenset[ToolClass] = frozenset(
    {ToolClass.WRITE_INTERNAL, ToolClass.EXTERNAL_EFFECT}
)


def _shipped_registry() -> ToolRegistry:
    """The process-wide registry with the default tools registered."""
    AIServiceCore()
    return get_tool_registry()


def _stand_in() -> str:
    return "ok"


def _registry_of(tools: dict[str, ToolClass]) -> ToolRegistry:
    registry = ToolRegistry()
    for name, tool_class in tools.items():
        registry.register_tool(
            name,
            _stand_in,
            description="A stand-in tool.",
            parameters={"type": "object", "properties": {}},
            tool_class=tool_class,
        )
    return registry


def test_a_work_step_is_offered_exactly_these_tools() -> None:
    """Tripwire: the derived list equals the list this test pins."""
    offered = work_step_tools(_shipped_registry())
    assert offered == _WORK_STEP_TOOLS, (
        "The tools a work step is offered changed "
        f"(new on the list: {sorted(offered - _WORK_STEP_TOOLS)}; "
        f"gone from it: {sorted(_WORK_STEP_TOOLS - offered)}). "
        "A new READ_INTERNAL tool joins the list by its class: decide whether an agent "
        "may use it (ADR-0152 §6.2), then update this test or "
        "services/agents/allowlist.py."
    )


def test_guard_no_writing_tool_and_no_web_research_is_on_the_list() -> None:
    """The regression guard of ADR-0152 §14, read from the registry's own classes."""
    registry = _shipped_registry()
    offered = work_step_tools(registry)
    writing = sorted(n for n in offered if registry.get_tool_class(n) in _FORBIDDEN_CLASSES)
    assert writing == [], f"A work step is offered a tool that writes or acts outside: {writing}"
    assert "web_research" not in offered
    assert "case_add" not in offered
    assert offered.isdisjoint(CHART_TOOLS)
    assert offered >= READING_TOOLS


def test_guard_every_tool_left_off_the_list_is_one_the_rule_names() -> None:
    """What a work step is not offered is the write tool, the web and the charts."""
    registry = _shipped_registry()
    left_off = frozenset(registry.list_tools()) - work_step_tools(registry)
    assert left_off == CHART_TOOLS | {"case_add", "web_research"}


def test_the_rule_holds_on_a_registry_of_any_shape() -> None:
    """By class, with the two named exceptions — whatever a tool is called."""
    registry = _registry_of(
        {
            "read_the_book": ToolClass.READ_INTERNAL,
            "generate_chart": ToolClass.READ_INTERNAL,
            "render_chart": ToolClass.READ_INTERNAL,
            "get_reading": ToolClass.READ_EXTERNAL_UNTRUSTED,
            "web_research": ToolClass.READ_EXTERNAL_UNTRUSTED,
            "ask_a_data_vendor": ToolClass.READ_EXTERNAL_UNTRUSTED,
            "case_add": ToolClass.WRITE_INTERNAL,
            "send_an_order": ToolClass.EXTERNAL_EFFECT,
        }
    )
    assert work_step_tools(registry) == frozenset({"read_the_book", "get_reading"})


def test_a_reading_tool_of_another_class_is_not_on_the_list() -> None:
    """A name alone admits nothing: a reading tool that writes stays off."""
    registry = _registry_of(
        {
            "list_readings": ToolClass.WRITE_INTERNAL,
            "search_readings": ToolClass.EXTERNAL_EFFECT,
        }
    )
    assert work_step_tools(registry) == frozenset()


def test_an_empty_registry_offers_nothing() -> None:
    """No tool registered, no tool offered."""
    assert work_step_tools(ToolRegistry()) == frozenset()


def test_the_plan_tool_is_not_a_registry_tool() -> None:
    """The plan tool is forced on one call and registered nowhere."""
    registry = _shipped_registry()
    assert not registry.has_tool(PLAN_TOOL_NAME)
    assert PLAN_TOOL_NAME not in CALL_TOOL_ALLOWLIST
    assert PLAN_TOOL_NAME not in work_step_tools(registry)
