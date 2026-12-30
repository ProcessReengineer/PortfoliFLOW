# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (c) 2025-2026 Sönke Pinkernelle

"""The limits of a person and of one job (ADR-0152 §3.3, §4.4, §5.1, §5.2).

Constants and nothing else: every number an agent is bound by that is not a
setting has its one name here. They are operating facts, settled only under
real load — a changed value is a code and changelog change, not a revision
of the decision of record (ADR-0152 §4.6). Whoever needs a number reads the
name; no caller and no test writes the number again.

The limits of the machine and of a tenant are not here: they are the
settings ``AGENT_CONCURRENCY_LIMIT`` and ``AGENT_JOBS_PER_TENANT``
(ADR-0152 §4.2, §4.3; ``web/settings.py``).

Standard library only, and no import of the application: the module is read
by pure code (admission) and by the runner alike.
"""

from __future__ import annotations

from typing import Final

MAX_RUNNING_JOBS_PER_PERSON: Final = 3
"""Jobs one person may have running at the same time (ADR-0152 §3.3)."""

MAX_UNFINISHED_JOBS_PER_PERSON: Final = 6
"""Jobs one person may hold queued or running; the next start is refused (ADR-0152 §4.4)."""

MAX_WORK_STEPS: Final = 6
"""Work steps a plan may hold (ADR-0152 §2.1, §5.1)."""

MAX_PRESS_QUERIES: Final = 3
"""Press queries a plan may hold (ADR-0152 §2.1, §5.1)."""

MAX_TOOL_ROUNDS_PER_STEP: Final = 10
"""Tool rounds one work step may take (ADR-0152 §5.1).

The cap of a turn applies to each step (ADR-0152 §2.3), so this is the value
of ``_MAX_TOOL_ITERATIONS`` in ``services/ai_service_core.py``; a test pins
the two together.
"""

JOB_TIME_LIMIT_SECONDS: Final = 20 * 60
"""Seconds from a job's start to its compose stage (ADR-0152 §5.1)."""

JOB_TOKEN_BUDGET: Final = 800_000
"""Tokens over all model calls of one job (ADR-0152 §5.1)."""

JOB_GRACE_SECONDS: Final = 5 * 60
"""Seconds past its time limit after which a job that still runs is ended as
failed (ADR-0152 §5.2). Not one of the limits a job is filed with: it is read
when the job runs."""

__all__ = [
    "JOB_GRACE_SECONDS",
    "JOB_TIME_LIMIT_SECONDS",
    "JOB_TOKEN_BUDGET",
    "MAX_PRESS_QUERIES",
    "MAX_RUNNING_JOBS_PER_PERSON",
    "MAX_TOOL_ROUNDS_PER_STEP",
    "MAX_UNFINISHED_JOBS_PER_PERSON",
    "MAX_WORK_STEPS",
]
