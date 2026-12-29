# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (c) 2025-2026 Sönke Pinkernelle

"""A job's key in the turn gate (ADR-0152 §3.1, §3.2, §4.1).

One test per sentence of the decision: a key names a person or one of that
person's jobs; a job's work steps wait for no live turn and no live turn
waits for them; turns of one key — one job's steps, or one person's live
turns — run one after the other; the ceiling counts live turns and work
steps alike. The gate in isolation, as in ``test_turn_gate.py``: no AI core,
no database, no network.
"""

from __future__ import annotations

from uuid import UUID, uuid4

import pytest

from services.turn_gate import SHARED_KEY, GateStats, TurnGate, TurnKey

_TENANT = uuid4()


def _live(user: UUID) -> TurnKey:
    """The key of a person's live turns: typed, call and Telegram."""
    return TurnKey(tenant_id=_TENANT, user_id=user)


def _job(user: UUID, job: UUID | None = None) -> TurnKey:
    """The key of one of a person's jobs."""
    return TurnKey(tenant_id=_TENANT, user_id=user, job_id=job or uuid4())


# ---------------------------------------------------------------------------
# The key
# ---------------------------------------------------------------------------


def test_a_key_without_a_job_is_the_key_it_always_was() -> None:
    """``job_id`` is optional; a live key carries none."""
    user = uuid4()
    assert _live(user).job_id is None
    assert _live(user) == TurnKey(tenant_id=_TENANT, user_id=user, job_id=None)


def test_a_job_is_named_only_together_with_its_person() -> None:
    """A whitelist chat has no user and so no jobs; a job alone names no person."""
    with pytest.raises(ValueError, match="only together with"):
        TurnKey(tenant_id=_TENANT, chat_id=42, job_id=uuid4())
    with pytest.raises(ValueError, match="exactly one"):
        TurnKey(tenant_id=_TENANT, job_id=uuid4())
    with pytest.raises(ValueError, match="exactly one"):
        TurnKey(tenant_id=_TENANT, user_id=uuid4(), chat_id=7, job_id=uuid4())


def test_a_key_with_a_job_equals_no_key_without_one() -> None:
    """A job's key is neither its owner's live key nor the shared key."""
    user = uuid4()
    job_key = _job(user)
    assert job_key != _live(user)
    assert job_key != TurnKey(tenant_id=_TENANT, chat_id=42)
    assert job_key != SHARED_KEY
    assert len({job_key, _live(user)}) == 2


def test_two_keys_of_one_job_are_one_key() -> None:
    """Every step of a job builds the same key; another job's key differs."""
    user, job = uuid4(), uuid4()
    assert _job(user, job) == _job(user, job)
    assert hash(_job(user, job)) == hash(_job(user, job))
    assert _job(user, job) != _job(user, uuid4())
    assert _job(user, job) != _job(uuid4(), job)


# ---------------------------------------------------------------------------
# Order — ADR-0152 §3.1, §3.2
# ---------------------------------------------------------------------------


def test_a_jobs_step_and_its_owners_live_turn_overlap() -> None:
    """Neither waits for the other, whichever came first."""
    user = uuid4()

    gate = TurnGate(4)
    live = gate.enqueue(_live(user))
    step = gate.enqueue(_job(user))
    assert (live.admitted, step.admitted) == (True, True)
    assert gate.stats() == GateStats(limit=4, running=2, waiting=0, keys=2)
    live.release()
    step.release()

    gate = TurnGate(4)
    step = gate.enqueue(_job(user))
    live = gate.enqueue(_live(user))
    assert (step.admitted, live.admitted) == (True, True)
    step.release()
    live.release()


def test_two_jobs_of_one_person_overlap() -> None:
    """Each job has a key of its own."""
    user = uuid4()
    gate = TurnGate(4)
    first = gate.enqueue(_job(user))
    second = gate.enqueue(_job(user))
    assert first.admitted and second.admitted
    assert gate.stats() == GateStats(limit=4, running=2, waiting=0, keys=2)
    first.release()
    second.release()


def test_two_turns_of_one_job_do_not_overlap() -> None:
    """ADR-0144 §1.2 holds as written: turns of one key run one after the other."""
    user, job = uuid4(), uuid4()
    gate = TurnGate(4)
    first = gate.enqueue(_job(user, job))
    second = gate.enqueue(_job(user, job))

    assert (first.admitted, first.reason) == (True, None)
    assert (second.admitted, second.reason) == (False, "own_turn")

    first.release()
    assert (second.admitted, second.reason) == (True, None)
    second.release()
    assert gate.stats() == GateStats(limit=4, running=0, waiting=0, keys=0)


def test_a_persons_live_turns_stay_serial_beside_a_running_job() -> None:
    """ADR-0152 §3.2: the second live turn waits for the first, not for the job."""
    user = uuid4()
    gate = TurnGate(4)
    step = gate.enqueue(_job(user))
    first = gate.enqueue(_live(user))
    second = gate.enqueue(_live(user))

    assert step.admitted and first.admitted
    assert (second.admitted, second.reason) == (False, "own_turn")

    step.release()
    assert (second.admitted, second.reason) == (False, "own_turn")

    first.release()
    assert second.admitted
    second.release()


# ---------------------------------------------------------------------------
# The ceiling — ADR-0152 §4.1, §4.5
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("limit", [1, 2, 4])
def test_the_ceiling_counts_work_steps_and_live_turns_alike(limit: int) -> None:
    """With every slot held by a job's step, a live turn waits for capacity."""
    gate = TurnGate(limit)
    steps = [gate.enqueue(_job(uuid4())) for _ in range(limit)]
    live = gate.enqueue(_live(uuid4()))

    assert all(step.admitted for step in steps)
    assert (live.admitted, live.reason) == (False, "capacity")
    assert gate.stats() == GateStats(limit=limit, running=limit, waiting=1, keys=limit + 1)

    for step in steps:
        step.release()
    assert live.admitted
    live.release()


def test_a_live_turn_waits_for_one_step_not_for_a_job() -> None:
    """ADR-0152 §4.5: a job gives its place back after every step.

    The job's next step queues behind the live turn that was already waiting
    for a slot (D-HS-3-12: the slot queue is ordered by entry into it).
    """
    owner, job = uuid4(), uuid4()
    gate = TurnGate(1)
    step_one = gate.enqueue(_job(owner, job))
    live = gate.enqueue(_live(uuid4()))
    assert (live.admitted, live.reason) == (False, "capacity")

    step_one.release()
    step_two = gate.enqueue(_job(owner, job))

    assert live.admitted
    assert (step_two.admitted, step_two.reason) == (False, "capacity")
    live.release()
    assert step_two.admitted
    step_two.release()
