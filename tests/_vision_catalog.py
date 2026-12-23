# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (c) 2025-2026 Sönke Pinkernelle

"""The model list the image tests of the chat and the bot run on (ADR-0147).

Since ADR-0147 the vision gate reads the model list of the turn's endpoint.
A test that sends an image would read it from the network. A module imports
:func:`stub_vision_catalog` to prevent that: the fixture is autouse, so the
import alone puts every test of the importing module on the list below.

The list names one model, without image input. Every other model is not
listed, and a model the list does not name passes the gate.
"""

from __future__ import annotations

from collections.abc import Iterator

import pytest

from services import vision_capabilities
from services.openrouter_catalog import CatalogModel

#: The model the image tests configure when the gate is to refuse.
TEXT_ONLY_MODEL = "mistralai/mistral-7b-instruct"


@pytest.fixture(autouse=True)
def stub_vision_catalog(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Replace the gate's read of the model list and empty its cache."""

    async def _fetch_models(
        base_url: str, api_key: str | None, *, client: object | None = None
    ) -> list[CatalogModel]:
        return [CatalogModel(id=TEXT_ONLY_MODEL, name=TEXT_ONLY_MODEL, input_modalities=("text",))]

    monkeypatch.setattr(vision_capabilities, "fetch_models", _fetch_models)
    vision_capabilities.reset_cache()
    yield
    vision_capabilities.reset_cache()
