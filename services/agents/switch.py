# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (c) 2025-2026 Sönke Pinkernelle

"""The tenant's switch for agents (ADR-0152 §12).

"One declaration, ``agents``, with one config field, ``enabled``, tenant
scope, no environment fallback. Agents are on unless the tenant's value,
stripped and lower-cased, is ``"false"``."

The first switch that is on when nothing is stored: every other ``enabled``
field is on only at ``"true"``. The rule therefore has one home, here, and
its two readers use it — the Admin card, which shows the switch, and
whoever asks whether a tenant's agents may start. The start of a job asks
(:func:`services.agents.start.start_job`); the start gestures and the
Section that read the switch arrive with the agents' surface (D-AG-1-21).

This module does not import the credential resolver (it would bring
SQLAlchemy into the package); it reads through the one method it needs.
"""

from __future__ import annotations

from typing import Final, Protocol
from uuid import UUID

AGENTS_PROVIDER: Final = "agents"
"""The taxonomy key of the declaration (``scoped_settings.provider``)."""

AGENTS_SWITCH_KEY: Final = "enabled"
"""The declaration's one field (``scoped_settings.key``)."""

_TENANT_ONLY: Final[tuple[str, ...]] = ("tenant",)


class ConfigReader(Protocol):
    """The part of the credential resolver the switch is read through."""

    async def resolve_config(
        self,
        provider: str,
        key: str,
        *,
        user_id: UUID | None = None,
        scopes: tuple[str, ...] | None = None,
    ) -> str | None:
        """Return the first value set along the chain, or ``None``."""
        ...


def agents_switch_is_on(value: str | None) -> bool:
    """Judge a stored switch value by ADR-0152 §12.

    Args:
        value: The tenant's value as it resolves: ``None`` when no row is
            stored, when the row is disabled or when its value is empty.

    Returns:
        ``False`` only when the value, stripped and lower-cased, is
        ``"false"``; ``True`` for everything else, ``None`` included.
    """
    return (value or "").strip().lower() != "false"


async def agents_enabled_for_tenant(resolver: ConfigReader) -> bool:
    """Answer whether agents are on for the tenant the resolver is bound to.

    One config read at tenant scope only: the declaration has no environment
    link, so no variable can switch a tenant's agents on or off.

    Args:
        resolver: A credential resolver inside the tenant's context.

    Returns:
        ``True`` unless the tenant switched agents off.
    """
    value = await resolver.resolve_config(AGENTS_PROVIDER, AGENTS_SWITCH_KEY, scopes=_TENANT_ONLY)
    return agents_switch_is_on(value)


__all__ = [
    "AGENTS_PROVIDER",
    "AGENTS_SWITCH_KEY",
    "ConfigReader",
    "agents_enabled_for_tenant",
    "agents_switch_is_on",
]
