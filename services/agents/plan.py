# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (c) 2025-2026 Sönke Pinkernelle

"""The plan of a job: the call that asks for it and the parser of its answer.

ADR-0152 §2.1: the plan is one call through ``AIServiceCore.run_synthesis``
with its tool forced and no registry tool offered. It reads the ask and the
case's working file as text, and answers with at most ``MAX_WORK_STEPS`` work
steps — a title and an instruction each — and at most ``MAX_PRESS_QUERIES``
press queries. This module builds that call and reads what comes back; the
runner makes the call and stores the plan before anything else happens.

What it holds
-------------
* the forced tool, :data:`PLAN_TOOL` (``plan_job``), in OpenAI function-tool
  shape. It is **not** a registry tool: it is offered on this one call only,
  it executes nothing, and its arguments come back to the caller as data;
* its instructions, :data:`PLAN_SYSTEM_PROMPT` — prompt text Shirley reads,
  code rather than Soul text (ADR-0152 §1.1);
* the context of the call, :func:`plan_messages`;
* the parser, :func:`plan_from_tool_calls`, and the plan it returns,
  :class:`Plan`, with the shape the job's record stores
  (:meth:`Plan.to_record`).

Why the queries are settled here
--------------------------------
ADR-0152 §6.3: what an agent asks the web is settled before it has read
anything from outside. The plan call reads the ask and the working file and
nothing else, and the runner runs the queries as written. Nothing in this
module or after it changes a query.

A longer or a malformed answer
------------------------------
A plan with more steps or queries than the limits is cut to the first ones,
and the plan records how many were cut. A step without a title or without an
instruction is dropped, as is a query that is not a line of text or repeats
an earlier one. An answer with no usable work step is no plan: the parser
returns ``None`` and the stage has failed. The reasons are for the log.

Standard library and the package's own pure modules only.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from types import MappingProxyType
from typing import Any, Final

from services.agents.context import ask_block, file_block
from services.agents.limits import MAX_PRESS_QUERIES, MAX_WORK_STEPS

#: The forced tool of the plan call.
PLAN_TOOL_NAME: Final = "plan_job"

STEP_TITLE_MAX_CHARS: Final = 120
"""The most characters of a work step's title, one line."""

STEP_INSTRUCTION_MAX_CHARS: Final = 1_200
"""The most characters of a work step's instruction."""

PRESS_QUERY_MAX_CHARS: Final = 120
"""The most characters of a press query, one line."""

_ELLIPSIS: Final = "…"


@dataclass(frozen=True)
class PlanStep:
    """One work step of a plan.

    Attributes:
        title: What the step is, one line.
        instruction: What the step is to find out or to draft.
    """

    title: str
    instruction: str


@dataclass(frozen=True)
class Plan:
    """The plan of a job, within the limits.

    Attributes:
        steps: The work steps in their order, at least one and at most
            ``MAX_WORK_STEPS``.
        press_queries: The press queries in their order, at most
            ``MAX_PRESS_QUERIES``; may be empty.
        steps_cut: How many usable work steps the answer held beyond the limit.
        press_queries_cut: How many usable queries it held beyond the limit.
    """

    steps: tuple[PlanStep, ...]
    press_queries: tuple[str, ...]
    steps_cut: int = 0
    press_queries_cut: int = 0

    def to_record(self) -> dict[str, Any]:
        """Return the plan as the job's record stores it (``agent_jobs.plan``)."""
        return {
            "steps": [{"title": s.title, "instruction": s.instruction} for s in self.steps],
            "press_queries": list(self.press_queries),
            "steps_cut": self.steps_cut,
            "press_queries_cut": self.press_queries_cut,
        }


# ---------------------------------------------------------------------------
# The tool (OpenAI function-tool shape)
# ---------------------------------------------------------------------------

#: The forced tool of the plan call. Never registered with the tool registry.
PLAN_TOOL: Mapping[str, Any] = MappingProxyType(
    {
        "type": "function",
        "function": {
            "name": PLAN_TOOL_NAME,
            "description": (
                "Hand in the plan of the task: the work steps in the order they "
                "are worked on, and the press queries."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "steps": {
                        "type": "array",
                        "maxItems": MAX_WORK_STEPS,
                        "items": {
                            "type": "object",
                            "properties": {
                                "title": {
                                    "type": "string",
                                    "description": "The step's title: one line, a few words.",
                                },
                                "instruction": {
                                    "type": "string",
                                    "description": (
                                        "A short paragraph: what this step finds out or "
                                        "drafts, and from which data."
                                    ),
                                },
                            },
                            "required": ["title", "instruction"],
                        },
                    },
                    "press_queries": {
                        "type": "array",
                        "maxItems": MAX_PRESS_QUERIES,
                        "items": {
                            "type": "string",
                            "description": "One search of the news feeds: a few key words.",
                        },
                    },
                },
                "required": ["steps", "press_queries"],
            },
        },
    }
)


# ---------------------------------------------------------------------------
# The instructions — prompt text Shirley reads
# ---------------------------------------------------------------------------

#: The instructions of the plan call (ADR-0152 §2.1, §6.3).
PLAN_SYSTEM_PROMPT: Final = (
    "You are Shirley, the assistant of a portfolio manager (the PM). The PM has handed "
    "you a task to work on in the background, as an agent, on one case. You receive the "
    "PM's ask and the working file of the case, as the PM sees it now. Call the "
    f"{PLAN_TOOL_NAME} tool once with your plan. Do not answer the ask here: the plan "
    "is the whole answer of this call.\n\n"
    "Work steps. A work step is one piece of the task; you work on them later, one "
    "after the other, and each step sees the notes of the steps before it. Give each a "
    "title (one line, a few words) and an instruction (a short paragraph: what to find "
    "out or to draft, and from which data). In a work step you can read the tenant's "
    "own data: the investments with their figures and history, the portfolio's "
    "overview, statistics, limits and allocation, the cases, and the readings of the "
    "documents on file. You cannot search the web in a work step, draw a chart or "
    "write anything into the file. Order the steps from the facts to the text: gather "
    f"first, draft last. Plan at most {MAX_WORK_STEPS} work steps, and fewer when the "
    "ask is small.\n\n"
    "Press queries. A press query is one search of the news feeds. The queries are run "
    "for you before the first work step, and what they find is in front of you in "
    "every step. Write each as a few key words: the name of a fund, a manager or a "
    "company, or a topic. A query names what to look for and nothing about the "
    "portfolio: no amount, no share, no position. Plan at most "
    f"{MAX_PRESS_QUERIES} queries, and none when the ask needs no press. These are the "
    "only queries: the press cannot be asked again later.\n\n"
    "What the plan leads to. After the last step your notes are turned into proposals "
    "for the case's file — a memo or summary as a document, figures, open points, "
    "threads — which the PM reviews one by one. Plan toward that.\n\n"
    "Rules. Plan only what the ask needs. Take the names of funds, managers and "
    "threads from the ask and the file as they stand there. Write in the ask's "
    "language."
)


# ---------------------------------------------------------------------------
# The context of the call
# ---------------------------------------------------------------------------


def plan_messages(ask: str, file_text: str) -> list[dict[str, str]]:
    """Build the context of the plan call: the ask and the working file, nothing else.

    Args:
        ask: The ask in the person's words.
        file_text: The working file as text
            (``services.cases.file_text.render_case_file_text``).

    Returns:
        One ``user`` message in OpenAI shape carrying the ask and the file,
        each fenced.
    """
    return [{"role": "user", "content": f"{ask_block(ask)}\n\n{file_block(file_text)}"}]


# ---------------------------------------------------------------------------
# Parsing what comes back
# ---------------------------------------------------------------------------


def _one_line(value: object, limit: int) -> str:
    """Return a text as one line of at most ``limit`` characters; ``""`` for anything else."""
    if not isinstance(value, str):
        return ""
    line = " ".join(value.split())
    if len(line) <= limit:
        return line
    return line[: limit - len(_ELLIPSIS)].rstrip() + _ELLIPSIS


def _paragraph(value: object, limit: int) -> str:
    """Return a text stripped, at most ``limit`` characters; ``""`` for anything else."""
    if not isinstance(value, str):
        return ""
    text = value.strip()
    if len(text) <= limit:
        return text
    return text[: limit - len(_ELLIPSIS)].rstrip() + _ELLIPSIS


def _steps(listed: object, reasons: list[str]) -> tuple[list[PlanStep], int]:
    """Return the usable work steps within the limit, and how many lay beyond it."""
    if not isinstance(listed, list):
        reasons.append("no steps list")
        return [], 0
    steps: list[PlanStep] = []
    cut = 0
    for position, raw in enumerate(listed, start=1):
        if not isinstance(raw, Mapping):
            reasons.append(f"step {position}: not an object")
            continue
        title = _one_line(raw.get("title"), STEP_TITLE_MAX_CHARS)
        instruction = _paragraph(raw.get("instruction"), STEP_INSTRUCTION_MAX_CHARS)
        if not title:
            reasons.append(f"step {position}: no title")
        elif not instruction:
            reasons.append(f"step {position}: no instruction")
        elif len(steps) >= MAX_WORK_STEPS:
            cut += 1
        else:
            steps.append(PlanStep(title=title, instruction=instruction))
    if cut:
        reasons.append(f"{cut} work steps past the first {MAX_WORK_STEPS} were cut")
    return steps, cut


def _queries(listed: object, reasons: list[str]) -> tuple[list[str], int]:
    """Return the usable press queries within the limit, and how many lay beyond it."""
    if listed is None:
        return [], 0
    if not isinstance(listed, list):
        reasons.append("press_queries is not a list")
        return [], 0
    queries: list[str] = []
    seen: set[str] = set()
    cut = 0
    for position, raw in enumerate(listed, start=1):
        query = _one_line(raw, PRESS_QUERY_MAX_CHARS)
        if not query:
            reasons.append(f"query {position}: not a line of text")
        elif query.casefold() in seen:
            reasons.append(f"query {position}: repeats an earlier query")
        elif len(queries) >= MAX_PRESS_QUERIES:
            cut += 1
        else:
            seen.add(query.casefold())
            queries.append(query)
    if cut:
        reasons.append(f"{cut} press queries past the first {MAX_PRESS_QUERIES} were cut")
    return queries, cut


def plan_from_tool_calls(
    tool_calls: Sequence[Mapping[str, Any]],
) -> tuple[Plan | None, list[str]]:
    """Read the plan call's answer into a plan within the limits.

    The first ``plan_job`` call is the plan; a further one is ignored. Titles
    and queries are collapsed to one line and clipped, instructions stripped
    and clipped. See the module docstring for a longer or a malformed answer.

    Args:
        tool_calls: The parsed tool calls of one ``run_synthesis`` result,
            each ``{"name": str, "arguments": dict, "id": str}``.

    Returns:
        ``(plan, reasons)`` — the plan, or ``None`` when the answer holds no
        usable work step, and one reason per thing dropped, cut or missing.
        The reasons are for the log, never for the record.
    """
    reasons: list[str] = []
    calls = [call for call in tool_calls if call.get("name") == PLAN_TOOL_NAME]
    if not calls:
        return None, [f"no {PLAN_TOOL_NAME} call"]
    if len(calls) > 1:
        reasons.append(f"{len(calls) - 1} further {PLAN_TOOL_NAME} calls were ignored")
    arguments = calls[0].get("arguments")
    if not isinstance(arguments, Mapping):
        return None, [*reasons, f"a {PLAN_TOOL_NAME} call without arguments"]
    steps, steps_cut = _steps(arguments.get("steps"), reasons)
    queries, queries_cut = _queries(arguments.get("press_queries"), reasons)
    if not steps:
        return None, [*reasons, "no usable work step"]
    plan = Plan(
        steps=tuple(steps),
        press_queries=tuple(queries),
        steps_cut=steps_cut,
        press_queries_cut=queries_cut,
    )
    return plan, reasons


__all__ = [
    "PLAN_SYSTEM_PROMPT",
    "PLAN_TOOL",
    "PLAN_TOOL_NAME",
    "PRESS_QUERY_MAX_CHARS",
    "STEP_INSTRUCTION_MAX_CHARS",
    "STEP_TITLE_MAX_CHARS",
    "Plan",
    "PlanStep",
    "plan_from_tool_calls",
    "plan_messages",
]
