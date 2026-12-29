# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (c) 2025-2026 Sönke Pinkernelle

"""The tenant's switch for agents (ADR-0152 §12).

"Agents are on unless the tenant's value, stripped and lower-cased, is
``"false"``." The resolver is a double that records what it was asked; no
database.
"""

from __future__ import annotations

import asyncio
from uuid import UUID

import pytest

from services.agents.switch import (
    AGENTS_PROVIDER,
    AGENTS_SWITCH_KEY,
    agents_enabled_for_tenant,
    agents_switch_is_on,
)


class _Resolver:
    """Answers one stored value and keeps the question."""

    def __init__(self, value: str | None) -> None:
        self._value = value
        self.asked: list[tuple[str, str, UUID | None, tuple[str, ...] | None]] = []

    async def resolve_config(
        self,
        provider: str,
        key: str,
        *,
        user_id: UUID | None = None,
        scopes: tuple[str, ...] | None = None,
    ) -> str | None:
        self.asked.append((provider, key, user_id, scopes))
        return self._value


@pytest.mark.parametrize(
    ("value", "on"),
    [
        (None, True),
        ("", True),
        ("   ", True),
        ("true", True),
        ("TRUE", True),
        ("nonsense", True),
        ("0", True),
        ("no", True),
        ("false", False),
        ("False", False),
        (" FALSE ", False),
        ("\tfalse\n", False),
    ],
)
def test_on_unless_the_value_is_false(value: str | None, on: bool) -> None:
    """Absent, empty, ``true`` and nonsense are on; only ``false`` is off."""
    assert agents_switch_is_on(value) is on


@pytest.mark.parametrize(("value", "on"), [(None, True), ("true", True), (" FALSE ", False)])
def test_the_tenants_answer_follows_the_stored_value(value: str | None, on: bool) -> None:
    """The async reader applies the same rule to what the resolver returns."""
    assert asyncio.run(agents_enabled_for_tenant(_Resolver(value))) is on


def test_the_switch_is_read_at_tenant_scope_only() -> None:
    """One read of ``agents.enabled``, for no user, never descending to the environment."""
    resolver = _Resolver(None)
    asyncio.run(agents_enabled_for_tenant(resolver))
    assert resolver.asked == [(AGENTS_PROVIDER, AGENTS_SWITCH_KEY, None, ("tenant",))]
    assert (AGENTS_PROVIDER, AGENTS_SWITCH_KEY) == ("agents", "enabled")
