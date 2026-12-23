# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (c) 2025-2026 Sönke Pinkernelle

"""The one built-in default model (ADR-0145).

Every model chain of the ``openrouter`` provider ends here when no scope —
user, tenant or environment — names a model: Shirley's turns in the web chat
and the Telegram bot, the Watch Desk beat, the Reading Desk and the web
research tool. No other runtime module and no script carries a default model
name.

The value is an OpenRouter "latest" alias, not a model id. OpenRouter resolves
it per request to the newest model of the family, so the name does not retire;
the model behind it changes without a release of this application. An operator
or a tenant who wants a fixed model names one under Admin → Providers &
Credentials or in ``.env``.

The alias exists on OpenRouter's default endpoint only. With another endpoint
— a regional OpenRouter endpoint, another provider, a local server — a model
has to be named.

This module imports nothing from the project, so every layer may import it.
"""

from __future__ import annotations

#: The model every ``openrouter`` model chain ends at. It has to pass the
#: Reading Desk's capability gate — ``config/scraper_model_capabilities.json``
#: (PDFs are read with it); ``tests/regression/test_one_built_in_default_model.py``
#: holds that, and that this is the only runtime module that spells the value.
#: Whether it reads images is the provider's statement, asked per turn
#: (ADR-0147).
DEFAULT_MODEL: str = "~anthropic/claude-sonnet-latest"
