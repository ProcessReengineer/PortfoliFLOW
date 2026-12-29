# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (c) 2025-2026 Sönke Pinkernelle

"""The turn gate: Shirley's turns serial per person, under a process-wide ceiling.

Every :meth:`~services.ai_service_core.AIServiceCore.stream_response` turn is
admitted here before it runs (ADR-0144 §1–§3). A turn carries a key, a
:class:`TurnKey`, that names the person driving it or one of that person's
jobs (ADR-0152 §3.1); a turn that passes none runs under :data:`SHARED_KEY`,
so keyless turns serialise with each other.

Admission has two stages, held in one component:

1. **Per key, in arrival order.** A turn waits behind earlier turns of the
   same key. Turns of different keys do not wait for each other. A job's
   key is a key of its own: the work steps of one job run one after the
   other, they wait for no live turn of the person who started the job, and
   no live turn waits for them (ADR-0152 §3.1). A person's live turns —
   typed, call and Telegram — share the key without a job and stay serial
   (ADR-0152 §3.2).
2. **For a slot.** A turn at the head of its key's queue waits for one of
   *N* process-wide slots (``AI_TURN_CONCURRENCY_LIMIT``). A person's second
   turn therefore never holds a slot while it waits behind their first. The
   slots count live turns and work steps alike (ADR-0152 §4.1); a job holds
   one only while a step of it runs, so a live turn that finds every slot
   taken waits for one step to end, not for a job (ADR-0152 §4.5).

The slot queue is first-in, first-out by the moment a ticket **entered the
slot queue** — that is, became the head of its key — not by its original
arrival (D-HS-3-12). A person's queued second turn does not overtake someone
who was already waiting for a slot when the person's first turn ended.

Why not an :class:`asyncio.Lock` or a semaphore: those belong to one event
loop, and turns run on two — the uvicorn loop and the Telegram bot's
daemon-thread loop. Why not wait on a thread, as the retired process-wide
lock did through ``asyncio.to_thread(acquire)``: each waiting turn parked one
worker of the loop's default executor, and tool calls need the same workers,
so enough waiting turns kept the running turn's next tool call from starting
and nothing ever finished (ADR-0144, finding 4). Here a waiting turn awaits an
:class:`asyncio.Future` on its own loop; the gate resolves it with
``call_soon_threadsafe``. No thread is held, and the wait can be cancelled.

All bookkeeping happens under one :class:`threading.Lock`, which is never
held across an ``await`` and never held while calling into an event loop.

Standard library only: the module is loaded by the AI core and by
``web/settings.py`` (for the bounds), and depends on neither.
"""

from __future__ import annotations

import asyncio
import threading
from collections import deque
from dataclasses import dataclass
from typing import Final, Literal, final
from uuid import UUID

WaitReason = Literal["own_turn", "capacity"]
"""Why a ticket is not yet admitted: behind the same key, or behind the ceiling."""

DEFAULT_TURN_CONCURRENCY_LIMIT: Final = 4
"""Turns that may run at once when ``AI_TURN_CONCURRENCY_LIMIT`` is unset (ADR-0144 §2.2)."""

MIN_TURN_CONCURRENCY_LIMIT: Final = 1
"""The smallest limit; 1 restores process-wide serial turns (the operator's fallback)."""

MAX_TURN_CONCURRENCY_LIMIT: Final = 16
"""The largest limit ``AI_TURN_CONCURRENCY_LIMIT`` accepts."""

_State = Literal["own_turn", "capacity", "admitted", "released"]


@dataclass(frozen=True)
class TurnKey:
    """The person a turn runs for, or one of that person's jobs.

    ADR-0144 §1.1 and D-HS-3-1, as amended by ADR-0152 §3.1: "A key names a
    person or one of that person's jobs."

    A web turn and a paired Telegram chat key on the PortfoliFLOW user, so
    ``TurnKey(tenant_id=t, user_id=u)`` from either compares equal and one
    person's typed turn, call job and Telegram turn run one after the other
    (D-HS-3-2). A Telegram chat admitted through the deprecated whitelist has
    no user and keys on its chat.

    A work step of an agent's job keys on the job as well:
    ``TurnKey(tenant_id=t, user_id=u, job_id=j)``. Such a key equals no key
    without a job, so a job's steps wait for no live turn of its owner and no
    live turn waits for them; the steps of one job share a key and run one
    after the other (ADR-0152 §3.1). The call job of the voice call is not
    such a job: it is the person's live turn and carries no ``job_id``.

    Attributes:
        tenant_id: The tenant the turn runs in; ``None`` only where no tenant
            is bound (the bot's test binding).
        user_id: The PortfoliFLOW user driving the turn, or owning the job.
        chat_id: The Telegram chat of a whitelist turn, which has no user.
        job_id: The agent's job a work step belongs to (``agent_jobs.id``);
            ``None`` for every live turn.

    Raises:
        ValueError: Unless exactly one of ``user_id`` and ``chat_id`` is set,
            or if ``job_id`` is set without ``user_id``.
    """

    tenant_id: UUID | None
    user_id: UUID | None = None
    chat_id: int | None = None
    job_id: UUID | None = None

    def __post_init__(self) -> None:
        """Refuse a key that names no person, or two, or a job without its person."""
        if (self.user_id is None) == (self.chat_id is None):
            raise ValueError("A TurnKey names exactly one of user_id and chat_id.")
        if self.job_id is not None and self.user_id is None:
            raise ValueError("A TurnKey names a job only together with its user_id.")


@final
class _SharedKey:
    """The type of :data:`SHARED_KEY`; equal only to itself."""

    __slots__ = ()

    def __repr__(self) -> str:
        """Name the sentinel in logs and test output."""
        return "SHARED_KEY"


SHARED_KEY: Final = _SharedKey()
"""The key of every turn that passes none (ADR-0144 §1.3); equals no :class:`TurnKey`."""

GateKey = TurnKey | _SharedKey
"""What a ticket is queued under: a person's key, a job's key, or the shared key."""


@dataclass(frozen=True)
class GateStats:
    """A snapshot of a gate, for tests and logs.

    Attributes:
        limit: The number of slots.
        running: Admitted tickets not yet released.
        waiting: Tickets waiting, for their key or for a slot.
        keys: Keys with at least one ticket held or waiting.
    """

    limit: int
    running: int
    waiting: int
    keys: int


def _validate_limit(limit: int) -> None:
    if not MIN_TURN_CONCURRENCY_LIMIT <= limit <= MAX_TURN_CONCURRENCY_LIMIT:
        raise ValueError(
            "The turn concurrency limit must be between "
            f"{MIN_TURN_CONCURRENCY_LIMIT} and {MAX_TURN_CONCURRENCY_LIMIT} (got {limit})."
        )


def _running_loop() -> asyncio.AbstractEventLoop | None:
    try:
        return asyncio.get_running_loop()
    except RuntimeError:
        return None


def _wake(future: asyncio.Future[None]) -> None:
    """Resolve ``future`` on its own loop, unless it already ended."""
    if not future.done():
        future.set_result(None)


_Wakeup = tuple["TurnTicket", asyncio.AbstractEventLoop, "asyncio.Future[None]"]


class TurnTicket:
    """One turn's place in a :class:`TurnGate`.

    Created by :meth:`TurnGate.enqueue`; the turn polls :attr:`admitted` and
    :attr:`reason`, awaits :meth:`wait_for_change` while not admitted, and
    calls :meth:`release` exactly when it ends — normally, on error, or when
    it is closed or cancelled while it still waits.
    """

    __slots__ = ("_gate", "_key", "_loop", "_observed", "_state", "_version", "_waiter")

    def __init__(
        self, gate: TurnGate, key: GateKey, loop: asyncio.AbstractEventLoop | None
    ) -> None:
        """Bind the ticket to its gate and key; the gate sets its state."""
        self._gate = gate
        self._key = key
        self._loop = loop
        self._state: _State = "own_turn"
        # ``_version`` counts state changes; ``_observed`` is the version the
        # owner last read through ``admitted`` or ``reason``. A change between
        # that read and ``wait_for_change`` shows as a difference and ends the
        # wait at once — no lost wake-up.
        self._version = 0
        self._observed = 0
        self._waiter: tuple[asyncio.AbstractEventLoop, asyncio.Future[None]] | None = None

    @property
    def key(self) -> GateKey:
        """The key the ticket is queued under."""
        return self._key

    @property
    def admitted(self) -> bool:
        """``True`` once the ticket holds a slot, until it is released."""
        with self._gate._lock:
            self._observed = self._version
            return self._state == "admitted"

    @property
    def reason(self) -> WaitReason | None:
        """Why the ticket waits: ``"own_turn"`` or ``"capacity"``; ``None`` otherwise.

        ``None`` once admitted, and after release.
        """
        with self._gate._lock:
            self._observed = self._version
            state = self._state
        if state == "own_turn" or state == "capacity":
            return state
        return None

    async def wait_for_change(self) -> None:
        """Return when the ticket's state may have changed.

        Returns at once if the ticket is admitted, or if its state changed
        since :attr:`admitted` or :attr:`reason` was last read. Otherwise it
        waits on a future created on the caller's running loop, which the gate
        resolves on that loop. Cancelling the await leaves the ticket's state
        unchanged; the caller then releases.

        Raises:
            RuntimeError: If the ticket was already released.
        """
        loop = asyncio.get_running_loop()
        future: asyncio.Future[None] = loop.create_future()
        with self._gate._lock:
            if self._state == "released":
                raise RuntimeError("This turn ticket was already released.")
            if self._state == "admitted" or self._version != self._observed:
                return
            self._loop = loop
            self._waiter = (loop, future)
        try:
            await future
        finally:
            with self._gate._lock:
                if self._waiter is not None and self._waiter[1] is future:
                    self._waiter = None

    def release(self) -> None:
        """Leave the gate: give up a waiting place, or free an admitted slot.

        Synchronous, idempotent and safe from any thread and from a generator
        finaliser. The next ticket of the key becomes its head, and free slots
        are granted.
        """
        self._gate._release(self)

    def __repr__(self) -> str:
        """Show the key and the state."""
        return f"TurnTicket(key={self._key!r}, state={self._state!r})"


class TurnGate:
    """Per-key FIFO and the process-wide ceiling in one component (ADR-0144 §3).

    Thread-safe; works across event loops. See the module docstring for the
    ordering rules.

    Args:
        limit: The number of slots, between :data:`MIN_TURN_CONCURRENCY_LIMIT`
            and :data:`MAX_TURN_CONCURRENCY_LIMIT`.

    Raises:
        ValueError: If ``limit`` is out of bounds.
    """

    def __init__(self, limit: int) -> None:
        """Create an empty gate with ``limit`` slots."""
        _validate_limit(limit)
        self._limit = limit
        self._lock = threading.Lock()
        self._keys: dict[GateKey, deque[TurnTicket]] = {}
        self._slot_queue: deque[TurnTicket] = deque()
        self._running = 0

    @property
    def limit(self) -> int:
        """The number of slots."""
        return self._limit

    def enqueue(self, key: GateKey) -> TurnTicket:
        """Queue a ticket under ``key``; never blocks.

        The ticket joins the end of its key's queue. At the head of that queue
        it enters the slot queue, and is admitted at once if a slot is free.

        Args:
            key: The person's :class:`TurnKey`, or :data:`SHARED_KEY`.

        Returns:
            The ticket; its owner must :meth:`~TurnTicket.release` it.
        """
        ticket = TurnTicket(self, key, _running_loop())
        with self._lock:
            queue = self._keys.setdefault(key, deque())
            queue.append(ticket)
            wakeups: list[_Wakeup] = []
            if len(queue) == 1:
                self._enter_slot_queue(ticket, wakeups)
            self._grant(wakeups)
        self._deliver(wakeups)
        return ticket

    def stats(self) -> GateStats:
        """Return a snapshot of the gate."""
        with self._lock:
            held = sum(len(queue) for queue in self._keys.values())
            return GateStats(
                limit=self._limit,
                running=self._running,
                waiting=held - self._running,
                keys=len(self._keys),
            )

    # -- under the lock ---------------------------------------------------

    def _change(self, ticket: TurnTicket, state: _State, wakeups: list[_Wakeup]) -> None:
        ticket._state = state
        ticket._version += 1
        if ticket._waiter is not None:
            loop, future = ticket._waiter
            ticket._waiter = None
            wakeups.append((ticket, loop, future))

    def _enter_slot_queue(self, ticket: TurnTicket, wakeups: list[_Wakeup]) -> None:
        self._change(ticket, "capacity", wakeups)
        self._slot_queue.append(ticket)

    def _remove(self, ticket: TurnTicket, wakeups: list[_Wakeup]) -> None:
        """Take ``ticket`` out of the gate; its key's next ticket becomes head."""
        previous = ticket._state
        if previous == "released":
            return
        self._change(ticket, "released", wakeups)
        if previous == "admitted":
            self._running -= 1
        elif previous == "capacity":
            self._slot_queue.remove(ticket)
        queue = self._keys[ticket._key]
        was_head = queue[0] is ticket
        queue.remove(ticket)
        if not queue:
            del self._keys[ticket._key]
        elif was_head:
            self._enter_slot_queue(queue[0], wakeups)

    def _grant(self, wakeups: list[_Wakeup]) -> None:
        while self._running < self._limit and self._slot_queue:
            ticket = self._slot_queue[0]
            loop = ticket._loop
            if loop is not None and loop.is_closed():
                # Nobody can resume on a closed loop: skip it as released.
                self._remove(ticket, wakeups)
                continue
            self._slot_queue.popleft()
            self._running += 1
            self._change(ticket, "admitted", wakeups)

    # -- outside the lock -------------------------------------------------

    def _release(self, ticket: TurnTicket) -> None:
        wakeups: list[_Wakeup] = []
        with self._lock:
            self._remove(ticket, wakeups)
            self._grant(wakeups)
        self._deliver(wakeups)

    def _deliver(self, wakeups: list[_Wakeup]) -> None:
        """Wake each waiter on its own loop; a closed loop's ticket is released."""
        for ticket, loop, future in wakeups:
            try:
                loop.call_soon_threadsafe(_wake, future)
            except RuntimeError:
                # The loop closed between the grant and the wake-up.
                self._release(ticket)


_gate_lock = threading.Lock()
_gate = TurnGate(DEFAULT_TURN_CONCURRENCY_LIMIT)


def configure_turn_gate(limit: int) -> None:
    """Replace the process gate with one of ``limit`` slots.

    Called once by the web lifespan, before any turn can start.

    Args:
        limit: The number of slots.

    Raises:
        ValueError: If ``limit`` is outside
            ``[MIN_TURN_CONCURRENCY_LIMIT, MAX_TURN_CONCURRENCY_LIMIT]``.
        RuntimeError: If the current gate holds or queues any ticket.
    """
    global _gate
    _validate_limit(limit)
    with _gate_lock:
        stats = _gate.stats()
        if stats.running or stats.waiting:
            raise RuntimeError(
                "The turn gate cannot be reconfigured while turns run or wait "
                f"({stats.running} running, {stats.waiting} waiting)."
            )
        _gate = TurnGate(limit)


def get_turn_gate() -> TurnGate:
    """Return the process gate; unconfigured, it has the default limit."""
    with _gate_lock:
        return _gate


def reset_turn_gate() -> None:
    """Restore an unconfigured gate with the default limit.

    For the test suite's autouse fixture only: it replaces the gate whatever
    it holds, so tickets of an earlier test cannot reach the next.
    """
    global _gate
    with _gate_lock:
        _gate = TurnGate(DEFAULT_TURN_CONCURRENCY_LIMIT)


__all__ = [
    "DEFAULT_TURN_CONCURRENCY_LIMIT",
    "MAX_TURN_CONCURRENCY_LIMIT",
    "MIN_TURN_CONCURRENCY_LIMIT",
    "SHARED_KEY",
    "GateKey",
    "GateStats",
    "TurnGate",
    "TurnKey",
    "TurnTicket",
    "WaitReason",
    "configure_turn_gate",
    "get_turn_gate",
    "reset_turn_gate",
]
