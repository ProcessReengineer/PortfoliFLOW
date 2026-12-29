# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (c) 2025-2026 Sönke Pinkernelle

"""Admission from counts alone (ADR-0152 §4.4).

The table in full: each limit alone, each pair and all three, the order in
which reasons are reported, the refused start, and the queue in arrival
order across people and tenants. The limits used here are the tests' own
inputs, chosen small; the one test that touches the shipped numbers reads
them from the limits module. No database, no clock, no settings.
"""

from __future__ import annotations

import ast
from itertools import product
from pathlib import Path
from uuid import UUID, uuid4

import pytest

from services.agents import limits as shipped
from services.agents.admission import (
    WAIT_REASONS,
    Admission,
    AdmissionCounts,
    AdmissionLimits,
    JobRef,
    WaitReason,
    admit,
    next_to_start,
    plan_queue,
    wait_reason,
)

_REPO_ROOT: Path = Path(__file__).resolve().parents[3]
_REPOSITORY_SOURCE: Path = _REPO_ROOT / "core" / "repositories" / "agent_job_repository.py"

# Small limits of the tests' own: 2 running per person, 4 unfinished per
# person, 3 running per tenant, 4 running on the machine.
_LIMITS = AdmissionLimits(
    person_running=2, person_unfinished=4, tenant_running=3, machine_running=4
)


def _counts(
    *, person: int = 0, unfinished: int | None = None, tenant: int = 0, machine: int = 0
) -> AdmissionCounts:
    return AdmissionCounts(
        person_running=person,
        person_unfinished=person if unfinished is None else unfinished,
        tenant_running=tenant,
        machine_running=machine,
    )


def _job(tenant: UUID, person: UUID) -> JobRef:
    return JobRef(job_id=uuid4(), tenant_id=tenant, requested_by=person)


# ---------------------------------------------------------------------------
# One start
# ---------------------------------------------------------------------------


def test_with_nothing_at_work_a_start_runs() -> None:
    """No count holds it back."""
    assert admit(_counts(), _LIMITS) == Admission("run")
    assert admit(_counts(), _LIMITS).accepted is True


def test_one_below_every_limit_still_runs() -> None:
    """A limit is reached at the limit, not before it."""
    counts = _counts(
        person=_LIMITS.person_running - 1,
        unfinished=_LIMITS.person_unfinished - 1,
        tenant=_LIMITS.tenant_running - 1,
        machine=_LIMITS.machine_running - 1,
    )
    assert admit(counts, _LIMITS) == Admission("run")


@pytest.mark.parametrize(
    ("at_person", "at_tenant", "at_machine"),
    [flags for flags in product((False, True), repeat=3) if any(flags)],
)
def test_each_limit_alone_each_pair_and_all_three(
    at_person: bool, at_tenant: bool, at_machine: bool
) -> None:
    """Whatever applies, the reason reported is the first of person, tenant, machine."""
    counts = _counts(
        person=_LIMITS.person_running if at_person else 0,
        tenant=_LIMITS.tenant_running if at_tenant else 0,
        machine=_LIMITS.machine_running if at_machine else 0,
    )
    expected: WaitReason = "person" if at_person else "tenant" if at_tenant else "machine"

    answer = admit(counts, _LIMITS)

    assert answer == Admission("queued", expected)
    assert answer.accepted is True


def test_a_count_above_its_limit_waits_as_one_at_it_does() -> None:
    """A lowered setting can leave more running than the limit allows; nothing starts then."""
    assert admit(_counts(tenant=_LIMITS.tenant_running + 2), _LIMITS).reason == "tenant"
    assert admit(_counts(machine=_LIMITS.machine_running + 1), _LIMITS).reason == "machine"


def test_the_start_past_the_persons_unfinished_jobs_is_refused() -> None:
    """ADR-0152 §4.4: "the seventh start is refused" — here the fifth, by the test's limit."""
    last_accepted = admit(_counts(person=2, unfinished=_LIMITS.person_unfinished - 1), _LIMITS)
    refused = admit(_counts(person=2, unfinished=_LIMITS.person_unfinished), _LIMITS)

    assert last_accepted == Admission("queued", "person")
    assert refused == Admission("refused")
    assert refused.accepted is False


def test_a_refusal_comes_before_any_reason() -> None:
    """A refused start is not queued, whatever else is full or free."""
    full = _counts(
        person=_LIMITS.person_running,
        unfinished=_LIMITS.person_unfinished,
        tenant=_LIMITS.tenant_running,
        machine=_LIMITS.machine_running,
    )
    idle = _counts(person=0, unfinished=_LIMITS.person_unfinished)
    assert admit(full, _LIMITS) == Admission("refused")
    assert admit(idle, _LIMITS) == Admission("refused")


def test_a_machine_limit_of_zero_queues_every_accepted_start() -> None:
    """Agents off on the machine: a start is accepted and waits for the machine."""
    off = AdmissionLimits(
        person_running=2, person_unfinished=4, tenant_running=3, machine_running=0
    )
    assert admit(_counts(), off) == Admission("queued", "machine")


def test_an_admission_carries_a_reason_exactly_when_it_is_queued() -> None:
    """The three shapes that mean nothing are refused."""
    for outcome in ("run", "refused"):
        with pytest.raises(ValueError, match="exactly when it is queued"):
            Admission(outcome, "person")  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="exactly when it is queued"):
        Admission("queued")


def test_negative_counts_and_limits_are_refused() -> None:
    """A negative number is a caller's mistake, not a free place."""
    with pytest.raises(ValueError, match="count cannot be negative"):
        _counts(machine=-1)
    with pytest.raises(ValueError, match="limit cannot be negative"):
        AdmissionLimits(person_running=2, person_unfinished=4, tenant_running=-1, machine_running=4)


def test_the_runners_limits_take_the_persons_two_from_the_limits_module() -> None:
    """The person's numbers are read, the tenant's and the machine's are passed."""
    limits = AdmissionLimits.for_machine(tenant_running=5, machine_running=7)
    assert limits.person_running == shipped.MAX_RUNNING_JOBS_PER_PERSON
    assert limits.person_unfinished == shipped.MAX_UNFINISHED_JOBS_PER_PERSON
    assert (limits.tenant_running, limits.machine_running) == (5, 7)


def test_the_shipped_person_limits_refuse_the_start_after_the_last_allowed() -> None:
    """With the shipped numbers: one below the unfinished limit is accepted, at it refused."""
    limits = AdmissionLimits.for_machine(tenant_running=99, machine_running=99)
    held = shipped.MAX_UNFINISHED_JOBS_PER_PERSON
    running = shipped.MAX_RUNNING_JOBS_PER_PERSON
    assert admit(_counts(person=running, unfinished=held - 1), limits) == Admission(
        "queued", "person"
    )
    assert admit(_counts(person=running, unfinished=held), limits) == Admission("refused")


# ---------------------------------------------------------------------------
# The queue
# ---------------------------------------------------------------------------


def test_an_empty_queue_starts_nothing() -> None:
    """Nothing waits, nothing starts."""
    plan = plan_queue([], [], _LIMITS)
    assert (plan.start, plan.waiting) == ((), ())
    assert next_to_start([], [], _LIMITS) is None


def test_the_queue_starts_in_arrival_order_until_the_machine_is_full() -> None:
    """Five people, four places: the first four start, the fifth waits for the machine."""
    tenant_a, tenant_b = uuid4(), uuid4()
    queued = [_job(tenant_a if index % 2 else tenant_b, uuid4()) for index in range(5)]

    plan = plan_queue(queued, [], _LIMITS)

    assert plan.start == tuple(queued[:4])
    assert plan.waiting == ((queued[4], "machine"),)
    assert next_to_start(queued, [], _LIMITS) == queued[0]


def test_a_job_held_by_its_persons_limit_does_not_hold_up_the_next_person() -> None:
    """Arrival order across people: the place the first cannot take goes to the second."""
    tenant, busy, other = uuid4(), uuid4(), uuid4()
    running = [_job(tenant, busy) for _ in range(_LIMITS.person_running)]
    blocked, free = _job(tenant, busy), _job(tenant, other)

    plan = plan_queue([blocked, free], running, _LIMITS)

    assert plan.start == (free,)
    assert plan.waiting == ((blocked, "person"),)
    assert next_to_start([blocked, free], running, _LIMITS) == free


def test_a_job_held_by_its_tenants_limit_does_not_hold_up_another_tenant() -> None:
    """One tenant at its limit leaves the machine's free place to the next tenant."""
    full, other = uuid4(), uuid4()
    running = [_job(full, uuid4()) for _ in range(_LIMITS.tenant_running)]
    blocked, free = _job(full, uuid4()), _job(other, uuid4())

    plan = plan_queue([blocked, free], running, _LIMITS)

    assert plan.start == (free,)
    assert plan.waiting == ((blocked, "tenant"),)


def test_a_pass_counts_what_it_has_already_let_start() -> None:
    """One person's queued jobs start up to the person's limit, the rest wait for it."""
    tenant, person = uuid4(), uuid4()
    queued = [_job(tenant, person) for _ in range(_LIMITS.person_running + 1)]

    plan = plan_queue(queued, [], _LIMITS)

    assert plan.start == tuple(queued[: _LIMITS.person_running])
    assert plan.waiting == ((queued[-1], "person"),)


def test_the_same_person_id_in_two_tenants_is_two_people() -> None:
    """A person's limit is counted inside a tenant."""
    person, tenant_a, tenant_b = uuid4(), uuid4(), uuid4()
    running = [_job(tenant_a, person) for _ in range(_LIMITS.person_running)]
    elsewhere = _job(tenant_b, person)

    assert plan_queue([elsewhere], running, _LIMITS).start == (elsewhere,)


def test_when_a_place_frees_the_oldest_job_that_may_run_takes_it() -> None:
    """The machine is full; one job ends; the oldest waiter starts, the next still waits."""
    queued = [_job(uuid4(), uuid4()) for _ in range(2)]
    running = [_job(uuid4(), uuid4()) for _ in range(_LIMITS.machine_running)]

    assert next_to_start(queued, running, _LIMITS) is None
    assert [reason for _, reason in plan_queue(queued, running, _LIMITS).waiting] == [
        "machine",
        "machine",
    ]

    after_one_ended = running[1:]
    plan = plan_queue(queued, after_one_ended, _LIMITS)
    assert plan.start == (queued[0],)
    assert plan.waiting == ((queued[1], "machine"),)


def test_with_the_machine_at_zero_the_whole_queue_waits_for_the_machine() -> None:
    """Agents off on the machine: nothing starts and every job says so."""
    off = AdmissionLimits(
        person_running=2, person_unfinished=4, tenant_running=3, machine_running=0
    )
    queued = [_job(uuid4(), uuid4()) for _ in range(3)]

    plan = plan_queue(queued, [], off)

    assert plan.start == ()
    assert [reason for _, reason in plan.waiting] == ["machine"] * 3


def test_the_reason_alone_can_be_asked_for() -> None:
    """``wait_reason`` is the rule both questions share."""
    assert (
        wait_reason(person_running=0, tenant_running=0, machine_running=0, limits=_LIMITS) is None
    )
    assert (
        wait_reason(
            person_running=0,
            tenant_running=_LIMITS.tenant_running,
            machine_running=_LIMITS.machine_running,
            limits=_LIMITS,
        )
        == "tenant"
    )


# ---------------------------------------------------------------------------
# The mirror
# ---------------------------------------------------------------------------


def test_the_reason_names_are_the_repositorys() -> None:
    """``WAIT_REASONS`` mirrors the repository module's, read from its source."""
    tree = ast.parse(_REPOSITORY_SOURCE.read_text(encoding="utf-8"))
    found: tuple[str, ...] | None = None
    for node in tree.body:
        if (
            isinstance(node, ast.AnnAssign)
            and isinstance(node.target, ast.Name)
            and node.target.id == "WAIT_REASONS"
            and node.value is not None
        ):
            found = ast.literal_eval(node.value)
    assert found is not None, "The repository module assigns no WAIT_REASONS."
    assert found == WAIT_REASONS
