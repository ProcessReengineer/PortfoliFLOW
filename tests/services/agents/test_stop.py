# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (c) 2025-2026 Sönke Pinkernelle

"""Who may stop a job (ADR-0152 §8.1): its requester and the tenant's owners.

The rule alone. ``test_runner.py`` proves what a stop does to a run and to
the queue, ``test_runner_gate.py`` that it closes the turn, and
``test_queue_store.py`` what it writes.
"""

from __future__ import annotations

from uuid import uuid4

import pytest

from services.agents.stop import may_stop

_REQUESTER = uuid4()
_SOMEONE_ELSE = uuid4()


@pytest.mark.parametrize(
    ("person_id", "is_owner", "allowed"),
    [
        (_REQUESTER, False, True),
        (_REQUESTER, True, True),
        (_SOMEONE_ELSE, True, True),
        (_SOMEONE_ELSE, False, False),
    ],
    ids=["requester", "requester-and-owner", "owner", "someone-else"],
)
def test_the_requester_and_an_owner_may_stop_a_job_and_nobody_else(
    person_id: object, is_owner: bool, allowed: bool
) -> None:
    assert (
        may_stop(
            requested_by=_REQUESTER,
            person_id=person_id,  # type: ignore[arg-type]
            is_owner=is_owner,
        )
        is allowed
    )
