# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (c) 2025-2026 Sönke Pinkernelle

"""Stopping a job: who may, and what came of it (ADR-0152 §8.1).

ADR-0152 §8.1: "The requester and the tenant's owners can stop a job at any
stage. The runner reads the request at every event of a step and closes the
turn. The step record stays; no package item is produced."

This module holds the rule and the answers. The stop itself is
:meth:`services.agents.runner.Runner.stop`: it writes the job's end first
and then ends what still works on it.

Who may stop is judged where the stop is written, unlike a start, whose
caller checks the role: the rule needs the job's requester, which the stop
reads anyway, and more than one gesture will ask for it. A page that shows
*Stop* only to those who may asks the same function.
"""

from __future__ import annotations

from typing import Literal
from uuid import UUID

StopOutcome = Literal["stopped", "ended", "unknown", "not_allowed"]
"""What came of a stop: the job was stopped now, it had ended before, the
tenant has no such job, or the person may not stop it. Only ``stopped`` has
written anything."""


def may_stop(*, requested_by: UUID, person_id: UUID, is_owner: bool) -> bool:
    """Say whether a person may stop a job (ADR-0152 §8.1).

    Args:
        requested_by: The person who started the job.
        person_id: The person who asks for the stop, an active member of the
            job's tenant.
        is_owner: Whether that person is an owner of the tenant.

    Returns:
        ``True`` for the requester, whatever role they hold, and for an owner.
    """
    return is_owner or person_id == requested_by


__all__ = [
    "StopOutcome",
    "may_stop",
]
