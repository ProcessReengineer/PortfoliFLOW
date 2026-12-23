# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (c) 2025-2026 Sönke Pinkernelle

"""Vision-capability gate for the model of a Shirley turn (ADR-0075, ADR-0147).

Answers one question: can the model of this turn accept raster-image input?
The answer is the provider's. The model list of the turn's endpoint
(``GET {base_url}/models``, read by :mod:`services.openrouter_catalog`) states
for each model which inputs it takes. A model listed without ``image`` among
them is reported as such, and the caller refuses the image — the web surface
renders an inline error fragment, the Telegram bot sends a reply — instead of
letting the provider silently drop the image content block.

**When the list says nothing, the image goes through** (ADR-0147 §2): the
list cannot be read, the model is not in it, or its entry states no inputs.
The provider's answer to the turn then decides. No list of models is
maintained in the repository.

**One answer per endpoint is kept for six hours** (ADR-0147 §3), in this
process: model identifiers and one truth value each, no key and no tenant. A
read that failed is not kept.

This module is a service-layer helper: it must not import from ``web/`` or
``bot/`` and must not import PyQt6 (ADR-0038).
"""

from __future__ import annotations

import logging
import time

from services.openrouter_catalog import CatalogFetchError, fetch_models

logger = logging.getLogger(__name__)

#: Raster-image MIME types Shirley accepts as input (ADR-0075).
ALLOWED_IMAGE_MIME_TYPES: frozenset[str] = frozenset(
    {"image/jpeg", "image/png", "image/webp", "image/gif"}
)

#: Per-image size ceiling in bytes (8 MiB), enforced before the ~33 %
#: base64 inflation. Server-side downscaling is deliberately not
#: introduced (no Pillow dependency); oversize images are rejected.
MAX_IMAGE_BYTES: int = 8 * 1024 * 1024

#: How long one endpoint's model list is kept, in seconds (ADR-0147 §3).
CATALOG_TTL_SECONDS: float = 6 * 60 * 60

#: Per endpoint: when the entry expires (on the ``time.monotonic`` clock) and,
#: for every model whose inputs the endpoint states, whether ``image`` is
#: among them.
_cache: dict[str, tuple[float, dict[str, bool]]] = {}


def _now() -> float:
    """The clock the cache runs on; a seam for tests."""
    return time.monotonic()


def reset_cache() -> None:
    """Forget every endpoint's model list. The test suites call this."""
    _cache.clear()


async def _image_input_by_model(base_url: str, api_key: str | None) -> dict[str, bool] | None:
    """Return, per model that states its inputs, whether it takes an image.

    Args:
        base_url: The endpoint of the turn.
        api_key: The key of the turn, or ``None`` to read the list keyless.

    Returns:
        The mapping — from the cache while its entry is younger than
        :data:`CATALOG_TTL_SECONDS`, otherwise read now and kept. ``None``
        when the list could not be read; nothing is kept then.
    """
    endpoint = base_url.rstrip("/")
    now = _now()
    cached = _cache.get(endpoint)
    if cached is not None and cached[0] > now:
        return cached[1]
    try:
        models = await fetch_models(base_url, api_key or None)
    except CatalogFetchError as exc:
        # The message is written by the catalog module and names neither the
        # key nor the base URL.
        logger.warning("supports_vision: the model list could not be read: %s", exc)
        return None
    stated = {
        model.id: "image" in model.input_modalities
        for model in models
        if model.input_modalities is not None
    }
    _cache[endpoint] = (now + CATALOG_TTL_SECONDS, stated)
    return stated


async def supports_vision(model_id: str, *, base_url: str, api_key: str | None) -> bool:
    """Report whether the model of a turn can accept raster-image input.

    Asks the model list of the turn's endpoint (ADR-0147). Text-only turns
    never consult this gate.

    Args:
        model_id: The model this turn resolved (ADR-0112 §4b). Empty or
            whitespace-only ids return ``False``.
        base_url: The endpoint this turn resolved.
        api_key: The key this turn resolved, or ``None``.

    Returns:
        ``False`` when the endpoint lists the model without ``image`` among
        its inputs, and for a blank id. ``True`` when it lists the model with
        ``image`` — and when the list says nothing about the model: it could
        not be read, the model is not listed, or the entry states no inputs.
        How a ``False`` is surfaced is left to the caller (ADR-0075).
    """
    if not model_id or not model_id.strip():
        return False
    stated = await _image_input_by_model(base_url, api_key)
    if stated is None:
        return True
    return stated.get(model_id.strip(), True)
