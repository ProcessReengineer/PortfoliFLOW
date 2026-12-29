# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (c) 2025-2026 Sönke Pinkernelle

"""What one model call consumed: the pure reading (ADR-0152 §5.3).

:func:`usage_from_report` on a report that is present, absent or malformed;
the estimate for a call that reported nothing; the sum. The numbers the
estimate is checked against are derived from the module's one constant —
no test writes the rule's value again.

No database, no network, no SDK.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

from services.ai_usage import (
    ESTIMATE_CHARS_PER_TOKEN,
    CallUsage,
    add_usage,
    estimate_tokens,
    estimate_usage,
    usage_from_report,
)

# One endpoint's report as the AG-2 usage probe recorded it (2026-12-29):
# more keys than the reading takes, a cost among them.
_PROBED: dict[str, Any] = {
    "completion_tokens": 128,
    "completion_tokens_details": {"reasoning_tokens": 123},
    "cost": 0.0001018,
    "is_byok": False,
    "prompt_tokens": 378,
    "total_tokens": 506,
}


def test_report_as_mapping_is_read() -> None:
    usage = usage_from_report(_PROBED)

    assert usage == CallUsage(prompt_tokens=378, completion_tokens=128)
    assert usage is not None and usage.total_tokens == 506
    assert usage.estimated is False


def test_report_as_object_is_read() -> None:
    report = SimpleNamespace(prompt_tokens=21, completion_tokens=5, total_tokens=26)

    assert usage_from_report(report) == CallUsage(prompt_tokens=21, completion_tokens=5)


def test_record_holds_tokens_and_nothing_else() -> None:
    usage = usage_from_report(_PROBED)

    assert usage is not None
    assert usage.to_record() == {
        "prompt_tokens": 378,
        "completion_tokens": 128,
        "total_tokens": 506,
    }


def test_absent_report_is_none() -> None:
    assert usage_from_report(None) is None


@pytest.mark.parametrize(
    "report",
    [
        {},
        {"prompt_tokens": 10},
        {"completion_tokens": 5},
        {"prompt_tokens": "10", "completion_tokens": 5},
        {"prompt_tokens": 10, "completion_tokens": None},
        {"prompt_tokens": -1, "completion_tokens": 5},
        {"prompt_tokens": True, "completion_tokens": 5},
        {"prompt_tokens": 10.0, "completion_tokens": 5},
        "12 tokens",
        17,
        ["prompt_tokens", "completion_tokens"],
        SimpleNamespace(prompt_tokens=10),
    ],
)
def test_malformed_report_is_none(report: object) -> None:
    assert usage_from_report(report) is None


class _Raises:
    """A report whose every attribute raises."""

    def __getattr__(self, name: str) -> Any:
        raise RuntimeError(name)


def test_report_that_raises_is_none() -> None:
    assert usage_from_report(_Raises()) is None


def test_estimate_tokens_rounds_up_by_the_rule() -> None:
    rule = ESTIMATE_CHARS_PER_TOKEN

    assert estimate_tokens("") == 0
    assert estimate_tokens("x") == 1
    assert estimate_tokens("x" * rule) == 1
    assert estimate_tokens("x" * (rule + 1)) == 2
    assert estimate_tokens("x" * (rule * 7)) == 7


def test_estimate_counts_strings_as_written_and_the_rest_as_json() -> None:
    rule = ESTIMATE_CHARS_PER_TOKEN
    message = {"role": "user", "content": "ä" * 40}
    as_json_chars = len('{"role": "user", "content": "' + "ä" * 40 + '"}')

    usage = estimate_usage(prompt=[message, None], completion=["y" * (rule * 3), ""])

    assert usage.estimated is True
    assert usage.prompt_tokens == estimate_tokens("z" * as_json_chars)
    assert usage.completion_tokens == 3


def test_estimate_of_nothing_is_zero_and_still_estimated() -> None:
    assert estimate_usage(prompt=[], completion=[]) == CallUsage(0, 0, estimated=True)


def test_estimate_takes_what_json_cannot_write() -> None:
    usage = estimate_usage(prompt=[{"when": object()}], completion=[{1, 2}])

    assert usage.prompt_tokens > 0
    assert usage.completion_tokens > 0


def test_sum_adds_up_and_is_estimated_as_soon_as_one_part_is() -> None:
    reported = CallUsage(prompt_tokens=100, completion_tokens=20)
    estimated = CallUsage(prompt_tokens=7, completion_tokens=3, estimated=True)

    assert add_usage([reported, reported]) == CallUsage(200, 40)
    assert add_usage([reported, estimated]) == CallUsage(107, 23, estimated=True)


def test_sum_of_no_call_is_zero_and_not_estimated() -> None:
    assert add_usage([]) == CallUsage(0, 0)
