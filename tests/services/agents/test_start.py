# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (c) 2025-2026 Sönke Pinkernelle

"""The start of a job, judged against a store that only remembers (ADR-0152 §4.4, §7).

The order of the rules, the texts of the refusals and what a filed start
hands the store. The store here is a stand-in: what the real one reads and
writes is ``tests/services/agents/test_start_store.py``'s to prove. No
database, no network.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from uuid import UUID, uuid4

import pytest

from services.agents.admission import AdmissionLimits, JobRef, WaitReason
from services.agents.job_limits import JobLimits
from services.agents.start import (
    FiledJob,
    StartCounts,
    StartFiled,
    StartRefused,
    start_job,
)
from services.agents.wording import (
    AGENTS_OFF_FOR_TENANT_TEXT,
    AGENTS_OFF_ON_MACHINE_TEXT,
    ASK_MISSING_TEXT,
    CASE_NOT_OPEN_TEXT,
    refusal_text,
)

_NOW = datetime(2026, 12, 29, 9, 0, tzinfo=UTC)
_ASK = "Prepare the general meeting of fund X"
_LIMITS = AdmissionLimits.for_machine(tenant_running=2, machine_running=4)
_NOTHING_AT_WORK = StartCounts(person_running=0, person_unfinished=0, tenant_running=0)


@dataclass
class _Store:
    """A store that answers as told and remembers what it was asked."""

    enabled: bool = True
    case_open: bool = True
    at_work: StartCounts = _NOTHING_AT_WORK
    reopened: bool = False
    tenant_id: UUID = field(default_factory=uuid4)
    job_id: UUID = field(default_factory=uuid4)
    proposal_id: UUID = field(default_factory=uuid4)
    asked: list[str] = field(default_factory=list)
    filed: list[dict[str, object]] = field(default_factory=list)

    async def agents_enabled(self) -> bool:
        self.asked.append("agents_enabled")
        return self.enabled

    async def claim_starts(self) -> None:
        self.asked.append("claim_starts")

    async def case_takes_a_job(self, case_id: UUID) -> bool:
        self.asked.append("case_takes_a_job")
        return self.case_open

    async def counts(self, requested_by: UUID) -> StartCounts:
        self.asked.append("counts")
        return self.at_work

    async def file(
        self,
        *,
        case_id: UUID,
        requested_by: UUID,
        ask: str,
        limits: dict[str, int],
        reason: WaitReason | None,
        now: datetime,
    ) -> FiledJob:
        self.asked.append("file")
        self.filed.append(
            {
                "case_id": case_id,
                "requested_by": requested_by,
                "ask": ask,
                "limits": limits,
                "reason": reason,
                "now": now,
            }
        )
        return FiledJob(
            job_id=self.job_id,
            tenant_id=self.tenant_id,
            proposal_id=self.proposal_id,
            reopened=self.reopened,
        )


async def _start(
    store: _Store,
    *,
    ask: str = _ASK,
    limits: AdmissionLimits = _LIMITS,
    machine_running: int = 0,
    case_id: UUID | None = None,
    requested_by: UUID | None = None,
) -> StartFiled | StartRefused:
    return await start_job(
        store,
        case_id=case_id or uuid4(),
        requested_by=requested_by or uuid4(),
        ask=ask,
        now=_NOW,
        limits=limits,
        machine_running=machine_running,
    )


async def test_a_start_that_nothing_holds_back_is_filed_without_a_reason() -> None:
    store = _Store()
    case_id, person = uuid4(), uuid4()

    result = await _start(store, case_id=case_id, requested_by=person)

    assert result == StartFiled(
        job=JobRef(job_id=store.job_id, tenant_id=store.tenant_id, requested_by=person),
        case_id=case_id,
        proposal_id=store.proposal_id,
        reason=None,
        reopened=False,
    )
    assert store.filed == [
        {
            "case_id": case_id,
            "requested_by": person,
            "ask": _ASK,
            "limits": JobLimits.current().to_record(),
            "reason": None,
            "now": _NOW,
        }
    ]


async def test_the_rules_are_judged_in_their_order() -> None:
    store = _Store()
    await _start(store)
    assert store.asked == [
        "agents_enabled",
        "claim_starts",
        "case_takes_a_job",
        "counts",
        "file",
    ]


async def test_a_start_while_the_tenants_switch_is_off_is_refused_before_anything_else() -> None:
    store = _Store(enabled=False)
    result = await _start(store)
    assert result == StartRefused("tenant_off", AGENTS_OFF_FOR_TENANT_TEXT)
    assert store.asked == ["agents_enabled"]
    assert store.filed == []


async def test_a_start_with_the_machine_at_zero_is_refused_before_admission() -> None:
    store = _Store()
    off = replace(_LIMITS, machine_running=0)
    result = await _start(store, limits=off)
    assert result == StartRefused("machine_off", AGENTS_OFF_ON_MACHINE_TEXT)
    assert store.asked == ["agents_enabled"]
    assert store.filed == []


async def test_with_both_off_the_tenants_switch_is_named() -> None:
    store = _Store(enabled=False)
    result = await _start(store, limits=replace(_LIMITS, machine_running=0))
    assert isinstance(result, StartRefused)
    assert result.cause == "tenant_off"


@pytest.mark.parametrize("ask", ["", "   ", "\n\t "])
async def test_a_start_without_an_ask_is_refused(ask: str) -> None:
    store = _Store()
    result = await _start(store, ask=ask)
    assert result == StartRefused("ask", ASK_MISSING_TEXT)
    assert store.asked == ["agents_enabled"]
    assert store.filed == []


async def test_a_start_on_a_case_that_takes_no_job_is_refused() -> None:
    store = _Store(case_open=False)
    result = await _start(store)
    assert result == StartRefused("case", CASE_NOT_OPEN_TEXT)
    assert store.asked == ["agents_enabled", "claim_starts", "case_takes_a_job"]
    assert store.filed == []


async def test_the_start_past_the_persons_unfinished_jobs_is_refused_with_the_fixed_text() -> None:
    held = _LIMITS.person_unfinished
    store = _Store(at_work=StartCounts(person_running=0, person_unfinished=held, tenant_running=0))
    result = await _start(store)
    assert result == StartRefused("unfinished", refusal_text(_LIMITS))
    assert store.filed == []


async def test_the_last_unfinished_job_a_person_may_hold_is_still_filed() -> None:
    held = _LIMITS.person_unfinished - 1
    store = _Store(at_work=StartCounts(person_running=0, person_unfinished=held, tenant_running=0))
    assert isinstance(await _start(store), StartFiled)


@pytest.mark.parametrize(
    ("at_work", "machine_running", "reason"),
    [
        (
            StartCounts(
                person_running=_LIMITS.person_running,
                person_unfinished=_LIMITS.person_running,
                tenant_running=0,
            ),
            0,
            "person",
        ),
        (
            StartCounts(
                person_running=0, person_unfinished=0, tenant_running=_LIMITS.tenant_running
            ),
            0,
            "tenant",
        ),
        (_NOTHING_AT_WORK, _LIMITS.machine_running, "machine"),
    ],
)
async def test_a_start_a_count_holds_back_is_filed_with_its_reason(
    at_work: StartCounts, machine_running: int, reason: WaitReason
) -> None:
    store = _Store(at_work=at_work)
    result = await _start(store, machine_running=machine_running)
    assert isinstance(result, StartFiled)
    assert result.reason == reason
    assert [filed["reason"] for filed in store.filed] == [reason]


async def test_the_ask_is_filed_as_the_person_wrote_it() -> None:
    store = _Store()
    ask = f"  {_ASK}\nand list what is still open.  "
    await _start(store, ask=ask)
    assert [filed["ask"] for filed in store.filed] == [ask]


async def test_a_lifted_wait_is_reported() -> None:
    result = await _start(_Store(reopened=True))
    assert isinstance(result, StartFiled)
    assert result.reopened is True


async def test_a_negative_tally_is_an_error_and_files_nothing() -> None:
    store = _Store()
    with pytest.raises(ValueError, match="machine_running"):
        await _start(store, machine_running=-1)
    assert store.filed == []


def test_the_texts_of_agents_switched_off_are_the_approved_ones() -> None:
    assert AGENTS_OFF_FOR_TENANT_TEXT == "Agents are switched off for this tenant."
    assert AGENTS_OFF_ON_MACHINE_TEXT == "Agents are switched off on this machine."


def test_every_refusal_has_a_text_of_its_own() -> None:
    texts = [
        AGENTS_OFF_FOR_TENANT_TEXT,
        AGENTS_OFF_ON_MACHINE_TEXT,
        ASK_MISSING_TEXT,
        CASE_NOT_OPEN_TEXT,
        refusal_text(_LIMITS),
    ]
    assert all(text.strip() == text and text.endswith(".") for text in texts)
    assert len(set(texts)) == len(texts)
