# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (c) 2025-2026 Sönke Pinkernelle

"""Concrete market-data adapters (ADR-0091 §"Adapters bridge locally").

Each adapter satisfies :class:`services.market_data.provider.MarketDataProvider`
and pays the one-per-provider normalisation cost (field mapping, scale,
currency, calendar, adjusted-vs-unadjusted) internally, so everything
downstream stays provider-blind.

Present adapters:

- :mod:`services.market_data.adapters.yahoo` — native ``async`` over
  ``httpx.AsyncClient``. No bridging.
- :mod:`services.market_data.adapters.synthetic` — fixture-driven,
  fully deterministic; the test-event injection seam.
- :mod:`services.market_data.adapters.bloomberg` — the Bloomberg Desktop API
  over the synchronous ``blpapi`` SDK; ``enabled: false`` in
  ``config/market_data_capabilities.yaml`` until a Terminal machine is
  available.

**Where a synchronous SDK is bridged.** Async is the rule on this platform,
so a blocking SDK is bridged *locally inside its one adapter*, never in the
port: ``fetch_series`` stays ``async def`` and the blocking work is offloaded
with :func:`asyncio.to_thread`. The Bloomberg adapter does this at a single
site, ``BloombergAdapter._run``.
"""

from __future__ import annotations
