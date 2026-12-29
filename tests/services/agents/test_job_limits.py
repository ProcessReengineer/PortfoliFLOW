# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (c) 2025-2026 Sönke Pinkernelle

"""The limits a job is filed with, and their record (ADR-0152 §5.1).

No number is written here: a limit is read from its name in
``services.agents.limits``. No database, no network.
"""

from __future__ import annotations

from dataclasses import fields

import pytest

import services.agents.limits as limits
from services.agents.job_limits import JobLimits

_FIELDS: tuple[str, ...] = tuple(field.name for field in fields(JobLimits))


def test_a_job_filed_now_starts_with_the_limits_module() -> None:
    current = JobLimits.current()
    assert current.work_steps == limits.MAX_WORK_STEPS
    assert current.press_queries == limits.MAX_PRESS_QUERIES
    assert current.tool_rounds_per_step == limits.MAX_TOOL_ROUNDS_PER_STEP
    assert current.time_limit_seconds == limits.JOB_TIME_LIMIT_SECONDS
    assert current.token_budget == limits.JOB_TOKEN_BUDGET


def test_the_record_holds_the_five_limits_under_their_names() -> None:
    current = JobLimits.current()
    record = current.to_record()
    assert tuple(record) == _FIELDS
    assert len(_FIELDS) == 5
    for name in _FIELDS:
        assert record[name] == getattr(current, name)


def test_a_stored_record_reads_back_as_the_limits_it_was_written_from() -> None:
    current = JobLimits.current()
    assert JobLimits.from_record(current.to_record()) == current


def test_a_job_keeps_the_limits_it_was_filed_with() -> None:
    """A stored record is read as it stands, whatever the module says today."""
    record = {name: getattr(JobLimits.current(), name) + 1 for name in _FIELDS}
    stored = JobLimits.from_record(record)
    for name in _FIELDS:
        assert getattr(stored, name) == record[name]


@pytest.mark.parametrize("missing", _FIELDS)
def test_a_record_that_lacks_a_limit_is_refused(missing: str) -> None:
    record = JobLimits.current().to_record()
    del record[missing]
    with pytest.raises(ValueError, match="exactly the five limits"):
        JobLimits.from_record(record)


def test_a_record_with_another_key_is_refused() -> None:
    record: dict[str, object] = dict(JobLimits.current().to_record())
    record["minutes"] = 1
    with pytest.raises(ValueError, match="exactly the five limits"):
        JobLimits.from_record(record)


@pytest.mark.parametrize("bad", [0, -1, True, 1.5, "6", None])
@pytest.mark.parametrize("name", _FIELDS)
def test_a_limit_that_is_no_whole_number_above_zero_is_refused(name: str, bad: object) -> None:
    record: dict[str, object] = dict(JobLimits.current().to_record())
    record[name] = bad
    with pytest.raises(ValueError, match=name):
        JobLimits.from_record(record)
