# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (c) 2025-2026 Sönke Pinkernelle

"""The machine's and the tenant's limits for agents (ADR-0152 §4.2, §4.3).

``AGENT_CONCURRENCY_LIMIT`` is checked against the turn ceiling at settings
load — across two fields — and, unset, is the ceiling minus one.
``AGENT_JOBS_PER_TENANT`` is at least 1. Both refuse rather than clamp, as
every other bounded setting does.

Every case passes ``_env_file=None`` and pins all three variables, so a
developer ``.env`` cannot decide an outcome. No default's value is written
here: the numbers are settled only under real load, and a test that can read
the constant reads it.
"""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from services.turn_gate import (
    DEFAULT_TURN_CONCURRENCY_LIMIT,
    MAX_TURN_CONCURRENCY_LIMIT,
)
from web.settings import WebSettings

_CEILING = "AI_TURN_CONCURRENCY_LIMIT"
_AGENTS = "AGENT_CONCURRENCY_LIMIT"
_PER_TENANT = "AGENT_JOBS_PER_TENANT"


def _load(
    monkeypatch: pytest.MonkeyPatch,
    *,
    ceiling: str | None = None,
    agents: str | None = None,
    per_tenant: str | None = None,
) -> WebSettings:
    """Build ``WebSettings`` from the environment alone; ``None`` leaves a variable unset."""
    for name, value in ((_CEILING, ceiling), (_AGENTS, agents), (_PER_TENANT, per_tenant)):
        if value is None:
            monkeypatch.delenv(name, raising=False)
        else:
            monkeypatch.setenv(name, value)
    return WebSettings(_env_file=None)  # type: ignore[call-arg]


# ---------------------------------------------------------------------------
# AGENT_CONCURRENCY_LIMIT — ADR-0152 §4.2
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("ceiling", [1, 2, 4])
def test_unset_the_agent_limit_is_the_ceiling_minus_one(
    monkeypatch: pytest.MonkeyPatch, ceiling: int
) -> None:
    """One place is never taken by an agent; at a ceiling of 1 that leaves none for agents."""
    settings = _load(monkeypatch, ceiling=str(ceiling))
    assert settings.agent_concurrency_limit is None
    assert settings.resolved_agent_concurrency_limit() == ceiling - 1


def test_unset_under_an_unset_ceiling_follows_the_ceilings_default(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Neither variable set: the default ceiling minus one."""
    settings = _load(monkeypatch)
    assert settings.resolved_agent_concurrency_limit() == DEFAULT_TURN_CONCURRENCY_LIMIT - 1


@pytest.mark.parametrize(
    ("ceiling", "agents"),
    [
        (4, 0),
        (4, 1),
        (4, 3),
        (2, 1),
        (1, 0),
        (MAX_TURN_CONCURRENCY_LIMIT, MAX_TURN_CONCURRENCY_LIMIT - 1),
    ],
)
def test_in_bounds_agent_limits_load(
    monkeypatch: pytest.MonkeyPatch, ceiling: int, agents: int
) -> None:
    """0 to the ceiling minus one loads unchanged, the bounds included."""
    settings = _load(monkeypatch, ceiling=str(ceiling), agents=str(agents))
    assert settings.agent_concurrency_limit == agents
    assert settings.resolved_agent_concurrency_limit() == agents


@pytest.mark.parametrize("ceiling", [1, 2, 4])
def test_zero_switches_agents_off_at_any_ceiling(
    monkeypatch: pytest.MonkeyPatch, ceiling: int
) -> None:
    """ADR-0152 §4.2: "A value of 0 switches agents off on the machine"."""
    settings = _load(monkeypatch, ceiling=str(ceiling), agents="0")
    assert settings.resolved_agent_concurrency_limit() == 0


@pytest.mark.parametrize(
    ("ceiling", "agents"),
    [(4, 4), (4, 5), (2, 2), (1, 1), (4, -1)],
)
def test_out_of_bounds_agent_limits_are_refused_at_settings_load(
    monkeypatch: pytest.MonkeyPatch, ceiling: int, agents: int
) -> None:
    """Rejected, never clamped; the message names both variables, the bound and the value."""
    with pytest.raises(ValidationError) as excinfo:
        _load(monkeypatch, ceiling=str(ceiling), agents=str(agents))

    message = str(excinfo.value)
    assert _AGENTS in message
    assert _CEILING in message
    assert f"between 0 and {ceiling - 1}" in message
    assert f"(got {agents})" in message


def test_the_agent_limit_is_checked_against_the_default_ceiling_too(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """With the ceiling unset, the ceiling's default is the bound."""
    with pytest.raises(ValidationError) as excinfo:
        _load(monkeypatch, agents=str(DEFAULT_TURN_CONCURRENCY_LIMIT))
    assert f"between 0 and {DEFAULT_TURN_CONCURRENCY_LIMIT - 1}" in str(excinfo.value)


@pytest.mark.parametrize("raw", ["abc", "2.5"])
def test_an_agent_limit_that_is_not_a_whole_number_is_refused(
    monkeypatch: pytest.MonkeyPatch, raw: str
) -> None:
    """No silent fallback to the computed default for a value that does not parse."""
    with pytest.raises(ValidationError):
        _load(monkeypatch, agents=raw)


def test_a_refused_ceiling_is_reported_as_the_ceilings_fault(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An out-of-bounds ceiling fails by its own check; the agent limit is not judged against it."""
    with pytest.raises(ValidationError) as excinfo:
        _load(monkeypatch, ceiling="0", agents="0")

    message = str(excinfo.value)
    assert f"{_CEILING} must be between" in message
    assert f"{_AGENTS} must be between" not in message


# ---------------------------------------------------------------------------
# AGENT_JOBS_PER_TENANT — ADR-0152 §4.3
# ---------------------------------------------------------------------------


def test_unset_the_tenant_limit_is_the_fields_default(monkeypatch: pytest.MonkeyPatch) -> None:
    """The default is read from the field, not written a second time."""
    default = WebSettings.model_fields["agent_jobs_per_tenant"].default
    assert isinstance(default, int)
    assert default >= 1
    assert _load(monkeypatch).agent_jobs_per_tenant == default


@pytest.mark.parametrize("raw", ["1", "2", "40"])
def test_a_tenant_limit_of_one_or_more_loads(monkeypatch: pytest.MonkeyPatch, raw: str) -> None:
    """No upper bound: a value above the machine's limit simply never binds."""
    assert _load(monkeypatch, per_tenant=raw).agent_jobs_per_tenant == int(raw)


@pytest.mark.parametrize("raw", ["0", "-2"])
def test_a_tenant_limit_below_one_is_refused(monkeypatch: pytest.MonkeyPatch, raw: str) -> None:
    """Rejected, never clamped; agents are switched off by the machine's limit or the tenant."""
    with pytest.raises(ValidationError) as excinfo:
        _load(monkeypatch, per_tenant=raw)

    message = str(excinfo.value)
    assert _PER_TENANT in message
    assert "at least 1" in message
    assert f"(got {raw})" in message


def test_the_tenant_limit_may_exceed_the_machines(monkeypatch: pytest.MonkeyPatch) -> None:
    """The two limits are not checked against each other: a small ceiling keeps its defaults."""
    settings = _load(monkeypatch, ceiling="2")
    assert settings.agent_jobs_per_tenant >= settings.resolved_agent_concurrency_limit()
