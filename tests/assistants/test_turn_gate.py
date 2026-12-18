# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (c) 2025-2026 Sönke Pinkernelle

"""The turn gate in isolation (ADR-0144 §1–§3, D-HS-3-12).

Pins :mod:`services.turn_gate` without the AI core: the key, per-key order,
the ceiling and its slot order, abandonment, the cross-loop wake-up, the
closed-loop skip and the process gate's configuration. No database, no
network.
"""

from __future__ import annotations

import asyncio
import threading
from uuid import uuid4

import pytest

from services.turn_gate import (
    DEFAULT_TURN_CONCURRENCY_LIMIT,
    SHARED_KEY,
    GateStats,
    TurnGate,
    TurnKey,
    TurnTicket,
    configure_turn_gate,
    get_turn_gate,
    reset_turn_gate,
)

_TENANT = uuid4()


def _key() -> TurnKey:
    return TurnKey(tenant_id=_TENANT, user_id=uuid4())


# ---------------------------------------------------------------------------
# TurnKey
# ---------------------------------------------------------------------------


def test_a_key_names_exactly_one_person() -> None:
    """Neither or both of ``user_id`` and ``chat_id`` is refused."""
    with pytest.raises(ValueError, match="exactly one"):
        TurnKey(tenant_id=_TENANT)
    with pytest.raises(ValueError, match="exactly one"):
        TurnKey(tenant_id=_TENANT, user_id=uuid4(), chat_id=7)


def test_web_and_paired_telegram_keys_are_one_person() -> None:
    """D-HS-3-2: the web key and a paired chat's key are equal and hash alike."""
    user = uuid4()
    web = TurnKey(tenant_id=_TENANT, user_id=user)
    telegram = TurnKey(tenant_id=_TENANT, user_id=user)
    assert web == telegram
    assert hash(web) == hash(telegram)
    assert len({web, telegram}) == 1


def test_a_user_key_a_chat_key_and_the_shared_key_differ() -> None:
    """A whitelist chat is not a user, and the shared key equals no person."""
    user_key = TurnKey(tenant_id=_TENANT, user_id=uuid4())
    chat_key = TurnKey(tenant_id=_TENANT, chat_id=42)
    assert user_key != chat_key
    assert user_key != SHARED_KEY
    assert chat_key != SHARED_KEY
    assert SHARED_KEY not in (user_key, chat_key)
    assert SHARED_KEY in (SHARED_KEY,)


# ---------------------------------------------------------------------------
# Order
# ---------------------------------------------------------------------------


def test_one_key_runs_one_ticket_at_a_time() -> None:
    """The second ticket of a key is ``own_turn`` until the first releases."""
    gate = TurnGate(4)
    key = _key()
    first = gate.enqueue(key)
    second = gate.enqueue(key)

    assert (first.admitted, first.reason) == (True, None)
    assert (second.admitted, second.reason) == (False, "own_turn")

    first.release()
    assert (second.admitted, second.reason) == (True, None)
    second.release()
    assert gate.stats() == GateStats(limit=4, running=0, waiting=0, keys=0)


def test_two_keys_with_free_slots_run_at_once() -> None:
    """Different people do not wait for each other."""
    gate = TurnGate(4)
    a = gate.enqueue(_key())
    b = gate.enqueue(_key())
    assert a.admitted and b.admitted
    assert gate.stats() == GateStats(limit=4, running=2, waiting=0, keys=2)
    a.release()
    b.release()


def test_keyless_tickets_share_one_key() -> None:
    """Two tickets under ``SHARED_KEY`` are serial."""
    gate = TurnGate(4)
    first = gate.enqueue(SHARED_KEY)
    second = gate.enqueue(SHARED_KEY)
    assert first.admitted
    assert second.reason == "own_turn"
    first.release()
    assert second.admitted
    second.release()


# ---------------------------------------------------------------------------
# The ceiling
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("limit", [1, 2, 4])
def test_ticket_n_plus_one_waits_for_capacity(limit: int) -> None:
    """With ``limit`` slots taken, the next person waits for one."""
    gate = TurnGate(limit)
    running = [gate.enqueue(_key()) for _ in range(limit)]
    extra = gate.enqueue(_key())

    assert all(ticket.admitted for ticket in running)
    assert (extra.admitted, extra.reason) == (False, "capacity")
    assert gate.stats() == GateStats(limit=limit, running=limit, waiting=1, keys=limit + 1)

    running[0].release()
    assert extra.admitted
    for ticket in [*running[1:], extra]:
        ticket.release()


def test_a_persons_second_ticket_does_not_overtake_a_capacity_waiter() -> None:
    """D-HS-3-12: the slot queue is ordered by entry into it, not by arrival.

    A's second ticket arrived before B, but it enters the slot queue only
    when A's first ticket ends — after B, who was already waiting for a
    slot. B is admitted first.
    """
    gate = TurnGate(1)
    a_key, b_key = _key(), _key()
    a1 = gate.enqueue(a_key)
    a2 = gate.enqueue(a_key)
    b = gate.enqueue(b_key)
    assert a1.admitted
    assert a2.reason == "own_turn"
    assert b.reason == "capacity"

    a1.release()
    assert b.admitted
    assert (a2.admitted, a2.reason) == (False, "capacity")

    b.release()
    assert a2.admitted
    a2.release()
    assert gate.stats() == GateStats(limit=1, running=0, waiting=0, keys=0)


# ---------------------------------------------------------------------------
# Abandonment
# ---------------------------------------------------------------------------


def test_releasing_a_waiting_ticket_removes_it() -> None:
    """A waiter that leaves is never admitted and holds nothing."""
    gate = TurnGate(1)
    running = gate.enqueue(_key())
    waiting_key = _key()
    waiting = gate.enqueue(waiting_key)
    behind = gate.enqueue(_key())

    waiting.release()
    assert gate.stats() == GateStats(limit=1, running=1, waiting=1, keys=2)
    running.release()
    assert not waiting.admitted
    assert behind.admitted
    behind.release()


def test_releasing_an_own_turn_waiter_keeps_the_head_running() -> None:
    """A person's queued second ticket leaves without touching the first."""
    gate = TurnGate(2)
    key = _key()
    first = gate.enqueue(key)
    second = gate.enqueue(key)
    second.release()
    assert first.admitted
    assert gate.stats() == GateStats(limit=2, running=1, waiting=0, keys=1)
    first.release()
    assert gate.stats().keys == 0


def test_releasing_an_admitted_ticket_passes_its_place_on() -> None:
    """The slot goes to the oldest capacity waiter, the key to its next ticket."""
    gate = TurnGate(1)
    key = _key()
    first = gate.enqueue(key)
    same_person = gate.enqueue(key)
    other = gate.enqueue(_key())

    first.release()
    assert other.admitted
    assert same_person.reason == "capacity"
    other.release()
    assert same_person.admitted
    same_person.release()


def test_a_double_release_is_harmless_and_the_key_entry_goes() -> None:
    """Releasing twice changes nothing the second time; empty keys are dropped."""
    gate = TurnGate(1)
    key = _key()
    first = gate.enqueue(key)
    waiting = gate.enqueue(_key())
    first.release()
    first.release()
    assert gate.stats() == GateStats(limit=1, running=1, waiting=0, keys=1)
    assert waiting.admitted
    waiting.release()
    waiting.release()
    assert gate.stats() == GateStats(limit=1, running=0, waiting=0, keys=0)
    assert first.reason is None and not first.admitted


async def test_a_released_ticket_refuses_to_wait() -> None:
    """Waiting on a released ticket raises instead of spinning."""
    gate = TurnGate(1)
    ticket = gate.enqueue(_key())
    ticket.release()
    with pytest.raises(RuntimeError, match="released"):
        await ticket.wait_for_change()


async def test_cancelling_the_wait_leaves_the_state_unchanged() -> None:
    """A cancelled wait keeps the ticket in place; its owner then releases."""
    gate = TurnGate(1)
    running = gate.enqueue(_key())
    waiting = gate.enqueue(_key())
    assert waiting.reason == "capacity"
    task = asyncio.create_task(waiting.wait_for_change())
    await asyncio.sleep(0)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert waiting.reason == "capacity"
    waiting.release()
    running.release()
    assert gate.stats() == GateStats(limit=1, running=0, waiting=0, keys=0)


# ---------------------------------------------------------------------------
# Waking
# ---------------------------------------------------------------------------


async def test_a_change_before_the_wait_is_not_lost() -> None:
    """Admission between reading the state and awaiting still ends the wait."""
    gate = TurnGate(1)
    running = gate.enqueue(_key())
    waiting = gate.enqueue(_key())
    assert not waiting.admitted  # the owner reads the state ...
    running.release()  # ... the state changes before it waits ...
    await asyncio.wait_for(waiting.wait_for_change(), timeout=1)  # ... and the wait returns
    assert waiting.admitted
    waiting.release()


async def test_an_own_turn_waiter_is_woken_when_it_moves_to_capacity() -> None:
    """``own_turn`` → ``capacity`` is a change the waiter sees."""
    gate = TurnGate(1)
    other = gate.enqueue(_key())
    key = _key()
    first = gate.enqueue(key)
    second = gate.enqueue(key)
    assert second.reason == "own_turn"
    task = asyncio.create_task(second.wait_for_change())
    await asyncio.sleep(0)
    first.release()
    await asyncio.wait_for(task, timeout=1)
    assert second.reason == "capacity"
    other.release()
    assert second.admitted
    second.release()


def test_a_ticket_on_another_threads_loop_is_woken_there() -> None:
    """The gate wakes a waiter on its own loop, from a release on this thread."""
    gate = TurnGate(1)
    running = gate.enqueue(_key())
    enqueued = threading.Event()
    result: dict[str, object] = {}

    async def _wait_in_thread() -> None:
        ticket = gate.enqueue(_key())
        result["reason"] = ticket.reason
        enqueued.set()
        while not ticket.admitted:
            await ticket.wait_for_change()
        result["admitted"] = True
        result["stats"] = gate.stats()
        ticket.release()

    worker = threading.Thread(target=lambda: asyncio.run(_wait_in_thread()))
    worker.start()
    assert enqueued.wait(timeout=5)
    assert gate.stats() == GateStats(limit=1, running=1, waiting=1, keys=2)
    running.release()
    worker.join(timeout=5)

    assert not worker.is_alive()
    assert result == {
        "reason": "capacity",
        "admitted": True,
        "stats": GateStats(limit=1, running=1, waiting=0, keys=1),
    }
    assert gate.stats() == GateStats(limit=1, running=0, waiting=0, keys=0)


def test_a_waiter_on_a_closed_loop_is_skipped() -> None:
    """The slot passes over a ticket whose loop has closed, to the next waiter."""
    gate = TurnGate(1)
    running = gate.enqueue(_key())
    dead_loop = asyncio.new_event_loop()

    async def _enqueue() -> TurnTicket:
        return gate.enqueue(_key())

    orphan = dead_loop.run_until_complete(_enqueue())
    dead_loop.close()

    async def _next_waiter() -> GateStats:
        waiter = gate.enqueue(_key())
        assert gate.stats().waiting == 2
        running.release()
        while not waiter.admitted:
            await asyncio.wait_for(waiter.wait_for_change(), timeout=1)
        stats = gate.stats()
        waiter.release()
        return stats

    assert asyncio.run(_next_waiter()) == GateStats(limit=1, running=1, waiting=0, keys=1)
    assert not orphan.admitted
    assert gate.stats() == GateStats(limit=1, running=0, waiting=0, keys=0)


# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("limit", [0, 17, -1])
def test_out_of_bounds_limits_are_refused(limit: int) -> None:
    """The bounds are 1–16, for the gate and for the process configuration."""
    with pytest.raises(ValueError, match="between 1 and 16"):
        TurnGate(limit)
    with pytest.raises(ValueError, match="between 1 and 16"):
        configure_turn_gate(limit)


@pytest.mark.parametrize("limit", [1, 16])
def test_the_bounds_themselves_are_accepted(limit: int) -> None:
    """1 and 16 configure the process gate."""
    configure_turn_gate(limit)
    assert get_turn_gate().stats().limit == limit


def test_reconfiguring_with_a_held_ticket_is_refused() -> None:
    """The gate is not replaced under a running turn."""
    ticket = get_turn_gate().enqueue(_key())
    with pytest.raises(RuntimeError, match="1 running"):
        configure_turn_gate(2)
    ticket.release()
    configure_turn_gate(2)
    assert get_turn_gate().limit == 2


def test_reset_restores_the_default_gate() -> None:
    """``reset_turn_gate()`` returns to an unconfigured gate of the default limit."""
    configure_turn_gate(3)
    reset_turn_gate()
    assert get_turn_gate().stats() == GateStats(
        limit=DEFAULT_TURN_CONCURRENCY_LIMIT, running=0, waiting=0, keys=0
    )
