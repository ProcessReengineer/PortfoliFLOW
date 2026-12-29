# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (c) 2025-2026 Sönke Pinkernelle

"""The plan of a job: its tool, its call and its parser (ADR-0152 §2.1, §6.3).

The limits are read from ``services.agents.limits``; no test writes one of
their numbers. No database, no network, no model.
"""

from __future__ import annotations

from typing import Any

import pytest

from services.agents.limits import MAX_PRESS_QUERIES, MAX_WORK_STEPS
from services.agents.plan import (
    PLAN_SYSTEM_PROMPT,
    PLAN_TOOL,
    PLAN_TOOL_NAME,
    PRESS_QUERY_MAX_CHARS,
    STEP_INSTRUCTION_MAX_CHARS,
    STEP_TITLE_MAX_CHARS,
    Plan,
    PlanStep,
    plan_from_tool_calls,
    plan_messages,
)


def _call(arguments: Any, name: str = PLAN_TOOL_NAME) -> dict[str, Any]:
    return {"name": name, "arguments": arguments, "id": "call_1"}


def _step(number: int) -> dict[str, str]:
    return {"title": f"Step title {number}", "instruction": f"Find out thing {number}."}


# --- the tool and the instructions -----------------------------------------


def test_the_tool_asks_for_steps_and_queries_within_the_limits() -> None:
    """The schema names both lists and carries the limits as read from the module."""
    function = PLAN_TOOL["function"]
    assert PLAN_TOOL["type"] == "function"
    assert function["name"] == PLAN_TOOL_NAME == "plan_job"
    properties = function["parameters"]["properties"]
    assert properties["steps"]["maxItems"] == MAX_WORK_STEPS
    assert properties["press_queries"]["maxItems"] == MAX_PRESS_QUERIES
    assert properties["steps"]["items"]["required"] == ["title", "instruction"]
    assert function["parameters"]["required"] == ["steps", "press_queries"]


def test_the_instructions_state_the_limits_as_the_module_has_them() -> None:
    """A changed limit changes the prompt with it."""
    assert f"Plan at most {MAX_WORK_STEPS} work steps" in PLAN_SYSTEM_PROMPT
    assert f"Plan at most {MAX_PRESS_QUERIES} queries" in PLAN_SYSTEM_PROMPT
    assert f"Call the {PLAN_TOOL_NAME} tool once" in PLAN_SYSTEM_PROMPT


def test_the_instructions_keep_the_portfolio_out_of_a_query() -> None:
    """The sentence that tells the plan what a query may not carry is there."""
    assert (
        "A query names what to look for and nothing about the portfolio: "
        "no amount, no share, no position."
    ) in PLAN_SYSTEM_PROMPT
    assert "the press cannot be asked again later" in PLAN_SYSTEM_PROMPT


def test_the_call_reads_the_ask_and_the_file_and_nothing_else() -> None:
    """One user message: the fenced ask, a blank line, the fenced file."""
    messages = plan_messages("Prepare the general meeting of fund X.", "The question\n  Vote?")
    assert messages == [
        {
            "role": "user",
            "content": (
                "The PM's ask:\n<<<ASK>>>\nPrepare the general meeting of fund X.\n"
                "<<<END ASK>>>\n\n"
                "The working file of the case, as the PM sees it now:\n"
                "<<<WORKING FILE>>>\nThe question\n  Vote?\n<<<END WORKING FILE>>>"
            ),
        }
    ]


# --- the parser: a plan within the limits ----------------------------------


def test_a_plan_within_the_limits_is_read_as_given() -> None:
    """Steps and queries in their order, nothing cut, no reason."""
    plan, reasons = plan_from_tool_calls(
        [_call({"steps": [_step(1), _step(2)], "press_queries": ["Fund X", "Manager Y"]})]
    )
    assert plan == Plan(
        steps=(
            PlanStep(title="Step title 1", instruction="Find out thing 1."),
            PlanStep(title="Step title 2", instruction="Find out thing 2."),
        ),
        press_queries=("Fund X", "Manager Y"),
    )
    assert reasons == []


def test_the_record_holds_the_plan_and_what_was_cut() -> None:
    """The shape ``agent_jobs.plan`` stores."""
    plan = Plan(
        steps=(PlanStep(title="T", instruction="I"),),
        press_queries=("Q",),
        steps_cut=2,
        press_queries_cut=1,
    )
    assert plan.to_record() == {
        "steps": [{"title": "T", "instruction": "I"}],
        "press_queries": ["Q"],
        "steps_cut": 2,
        "press_queries_cut": 1,
    }


def test_a_plan_without_queries_is_a_plan() -> None:
    """An ask that needs no press plans none; a missing list reads the same."""
    empty, _ = plan_from_tool_calls([_call({"steps": [_step(1)], "press_queries": []})])
    missing, reasons = plan_from_tool_calls([_call({"steps": [_step(1)]})])
    assert empty is not None and empty.press_queries == ()
    assert missing is not None and missing.press_queries == ()
    assert reasons == []


def test_titles_and_queries_become_one_line_and_texts_are_stripped() -> None:
    """White space inside a line collapses; an instruction keeps its lines."""
    plan, _ = plan_from_tool_calls(
        [
            _call(
                {
                    "steps": [{"title": "  Gather\n the   figures ", "instruction": " a\nb \n"}],
                    "press_queries": ["  Fund X \n general   meeting "],
                }
            )
        ]
    )
    assert plan is not None
    assert plan.steps[0] == PlanStep(title="Gather the figures", instruction="a\nb")
    assert plan.press_queries == ("Fund X general meeting",)


def test_overlong_texts_are_clipped_to_their_bounds() -> None:
    """Each bound is the module's constant; a clipped text ends in an ellipsis."""
    plan, _ = plan_from_tool_calls(
        [
            _call(
                {
                    "steps": [
                        {
                            "title": "t" * (STEP_TITLE_MAX_CHARS + 50),
                            "instruction": "i" * (STEP_INSTRUCTION_MAX_CHARS + 50),
                        }
                    ],
                    "press_queries": ["q" * (PRESS_QUERY_MAX_CHARS + 50)],
                }
            )
        ]
    )
    assert plan is not None
    step = plan.steps[0]
    assert len(step.title) == STEP_TITLE_MAX_CHARS and step.title.endswith("…")
    assert len(step.instruction) == STEP_INSTRUCTION_MAX_CHARS and step.instruction.endswith("…")
    assert len(plan.press_queries[0]) == PRESS_QUERY_MAX_CHARS


# --- the parser: a longer answer -------------------------------------------


def test_a_longer_plan_is_cut_to_the_limits_and_says_so() -> None:
    """The first steps and queries stay; the plan records how many were cut."""
    over_steps, over_queries = 2, 3
    plan, reasons = plan_from_tool_calls(
        [
            _call(
                {
                    "steps": [_step(n) for n in range(1, MAX_WORK_STEPS + over_steps + 1)],
                    "press_queries": [
                        f"query {n}" for n in range(1, MAX_PRESS_QUERIES + over_queries + 1)
                    ],
                }
            )
        ]
    )
    assert plan is not None
    assert len(plan.steps) == MAX_WORK_STEPS
    assert plan.steps[-1].title == f"Step title {MAX_WORK_STEPS}"
    assert len(plan.press_queries) == MAX_PRESS_QUERIES
    assert plan.press_queries[-1] == f"query {MAX_PRESS_QUERIES}"
    assert (plan.steps_cut, plan.press_queries_cut) == (over_steps, over_queries)
    assert reasons == [
        f"{over_steps} work steps past the first {MAX_WORK_STEPS} were cut",
        f"{over_queries} press queries past the first {MAX_PRESS_QUERIES} were cut",
    ]


def test_a_dropped_step_does_not_count_against_the_limit() -> None:
    """A malformed step in front leaves room for a usable one behind the limit's place."""
    steps: list[Any] = [{"title": "", "instruction": "x"}]
    steps += [_step(n) for n in range(1, MAX_WORK_STEPS + 1)]
    plan, reasons = plan_from_tool_calls([_call({"steps": steps, "press_queries": []})])
    assert plan is not None
    assert len(plan.steps) == MAX_WORK_STEPS
    assert plan.steps_cut == 0
    assert reasons == ["step 1: no title"]


# --- the parser: a malformed answer ----------------------------------------


def test_malformed_steps_and_queries_are_dropped_with_a_reason_each() -> None:
    """What is usable stays; every dropped part is named for the log."""
    plan, reasons = plan_from_tool_calls(
        [
            _call(
                {
                    "steps": [
                        "not an object",
                        {"title": "No instruction"},
                        {"instruction": "No title."},
                        {"title": 7, "instruction": "A number is no title."},
                        _step(5),
                    ],
                    "press_queries": ["Fund X", "", 12, "fund x", "Manager Y"],
                }
            )
        ]
    )
    assert plan is not None
    assert plan.steps == (PlanStep(title="Step title 5", instruction="Find out thing 5."),)
    assert plan.press_queries == ("Fund X", "Manager Y")
    assert reasons == [
        "step 1: not an object",
        "step 2: no instruction",
        "step 3: no title",
        "step 4: no title",
        "query 2: not a line of text",
        "query 3: not a line of text",
        "query 4: repeats an earlier query",
    ]


@pytest.mark.parametrize(
    ("tool_calls", "last_reason"),
    [
        ([], "no plan_job call"),
        ([_call({"steps": [_step(1)]}, name="propose_for_file")], "no plan_job call"),
        ([_call("not arguments")], "a plan_job call without arguments"),
        ([_call({"press_queries": ["Fund X"]})], "no usable work step"),
        ([_call({"steps": "six", "press_queries": []})], "no usable work step"),
        ([_call({"steps": [], "press_queries": ["Fund X"]})], "no usable work step"),
        ([_call({"steps": [{"title": "Only a title"}]})], "no usable work step"),
    ],
)
def test_an_answer_without_a_usable_step_is_no_plan(
    tool_calls: list[dict[str, Any]], last_reason: str
) -> None:
    """No plan call, no arguments or no usable work step: ``None`` and the reason."""
    plan, reasons = plan_from_tool_calls(tool_calls)
    assert plan is None
    assert reasons[-1] == last_reason


def test_queries_that_are_no_list_leave_a_plan_without_press() -> None:
    """A wrong shape of the queries costs the press, not the plan."""
    plan, reasons = plan_from_tool_calls([_call({"steps": [_step(1)], "press_queries": "Fund X"})])
    assert plan is not None and plan.press_queries == ()
    assert reasons == ["press_queries is not a list"]


def test_the_first_plan_call_is_the_plan() -> None:
    """A second call is ignored and named."""
    plan, reasons = plan_from_tool_calls(
        [
            _call({"steps": [_step(1)], "press_queries": []}),
            _call({"steps": [_step(2)], "press_queries": []}),
        ]
    )
    assert plan is not None
    assert plan.steps[0].title == "Step title 1"
    assert reasons == ["1 further plan_job calls were ignored"]
