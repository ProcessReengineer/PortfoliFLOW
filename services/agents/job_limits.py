# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (c) 2025-2026 Sönke Pinkernelle

"""The limits one job starts with, as its record stores them (ADR-0152 §5.1).

"Hard limits, fixed when the job starts and stored with it: six work steps,
three press queries, ten tool rounds per step, twenty minutes from start to
compose, and a token budget of 800,000 tokens over all model calls of the
job."

:class:`JobLimits` is that set of five numbers. :meth:`JobLimits.current`
reads them from :mod:`services.agents.limits` when a job is filed;
:meth:`JobLimits.to_record` is what ``agent_jobs.limits`` holds, and
:meth:`JobLimits.from_record` reads a stored job's limits back. A job is
bound by the numbers it was filed with: a default that changes later does
not reach a job that already exists.

Standard library and the limits module only.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, fields

from services.agents.limits import (
    JOB_TIME_LIMIT_SECONDS,
    JOB_TOKEN_BUDGET,
    MAX_PRESS_QUERIES,
    MAX_TOOL_ROUNDS_PER_STEP,
    MAX_WORK_STEPS,
)


@dataclass(frozen=True)
class JobLimits:
    """The five limits of one job; the field names are the record's keys.

    Attributes:
        work_steps: Work steps the job's plan may hold.
        press_queries: Press queries the job's plan may hold.
        tool_rounds_per_step: Tool rounds one work step may take.
        time_limit_seconds: Seconds from the job's start to its compose stage.
        token_budget: Tokens over all model calls of the job.

    Raises:
        ValueError: If a limit is not a whole number above zero.
    """

    work_steps: int
    press_queries: int
    tool_rounds_per_step: int
    time_limit_seconds: int
    token_budget: int

    def __post_init__(self) -> None:
        """Refuse a limit that would end the job before it began."""
        for field in fields(self):
            value = getattr(self, field.name)
            if type(value) is not int or value <= 0:
                raise ValueError(f"A job's limit must be a whole number above zero ({field.name}).")

    @classmethod
    def current(cls) -> JobLimits:
        """Return the limits a job filed now starts with."""
        return cls(
            work_steps=MAX_WORK_STEPS,
            press_queries=MAX_PRESS_QUERIES,
            tool_rounds_per_step=MAX_TOOL_ROUNDS_PER_STEP,
            time_limit_seconds=JOB_TIME_LIMIT_SECONDS,
            token_budget=JOB_TOKEN_BUDGET,
        )

    def to_record(self) -> dict[str, int]:
        """Return the limits as ``agent_jobs.limits`` stores them."""
        return {field.name: getattr(self, field.name) for field in fields(self)}

    @classmethod
    def from_record(cls, record: Mapping[str, object]) -> JobLimits:
        """Read a stored job's limits.

        Args:
            record: The value of ``agent_jobs.limits``.

        Returns:
            The limits the job was filed with.

        Raises:
            ValueError: If the record lacks a limit, carries another key, or
                holds a value that is not a whole number above zero.
        """
        names = {field.name for field in fields(cls)}
        if set(record) != names:
            raise ValueError("A job's stored limits do not hold exactly the five limits.")
        values: dict[str, int] = {}
        for name in sorted(names):
            value = record[name]
            if type(value) is not int:
                raise ValueError(f"A job's limit must be a whole number above zero ({name}).")
            values[name] = value
        return cls(**values)


__all__ = ["JobLimits"]
