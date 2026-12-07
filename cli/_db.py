# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (c) 2025-2026 Sönke Pinkernelle

"""Superuser database connection helper for the CLI.

This module builds the CLI's superuser engine from the
``DATABASE_URL_SUPERUSER`` environment variable. Two other readers
exist outside the web process: ``cli/reset_dev.py`` reads the variable
once more for its target-database safety check, and Alembic's
``db/migrations/env.py`` reads it for migrations. The web process reads
it only as the fallback of ``WebSettings.privileged_database_url()``
when ``DATABASE_URL_PLATFORM`` is unset (ADR-0143 clause 2, which
amends ADR-0040 §2). Nothing under ``bot/`` or ``services/`` reads it,
which ``tests/regression/test_superuser_url_readers.py`` pins.

Loading ``.env`` here mirrors the discipline in
``core/config.py``: callers do not need a ``.env`` to be exported in
their shell, and the variable is read lazily on the first
``superuser_engine()`` call.
"""

from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from core.exceptions import ConfigurationError

_ENV_PATH: Path = Path(__file__).resolve().parents[1] / ".env"
load_dotenv(_ENV_PATH)


def superuser_engine() -> AsyncEngine:
    """Construct an :class:`AsyncEngine` from ``DATABASE_URL_SUPERUSER``.

    The engine is the caller's responsibility to dispose of (typically
    via ``await engine.dispose()`` in a ``finally`` block).

    Returns:
        A configured async engine bound to the Postgres superuser
        connection URL.

    Raises:
        ConfigurationError: If ``DATABASE_URL_SUPERUSER`` is not set.
    """
    url = os.getenv("DATABASE_URL_SUPERUSER")
    if not url:
        raise ConfigurationError(
            "DATABASE_URL_SUPERUSER is not set. Configure it in .env "
            "(see .env.example) before running the CLI."
        )
    return create_async_engine(url, future=True)
