# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (c) 2025-2026 Sönke Pinkernelle

"""Tests for the vision gate (ADR-0075, ADR-0147).

The gate asks the model list of the turn's endpoint. Every test replaces the
module's ``fetch_models`` with a stub that counts its calls, so no test reads
a list from the network, and empties the gate's cache before and after.
"""

from __future__ import annotations

from collections.abc import Iterator

import pytest

from services import vision_capabilities
from services.openrouter_catalog import CatalogFetchError, CatalogModel
from services.vision_capabilities import (
    ALLOWED_IMAGE_MIME_TYPES,
    CATALOG_TTL_SECONDS,
    MAX_IMAGE_BYTES,
    supports_vision,
)

_BASE_URL = "https://openrouter.ai/api/v1"
_OTHER_BASE_URL = "https://llm.example/v1"

_CATALOG = [
    CatalogModel(id="vendor/sees", name="Sees", input_modalities=("text", "image")),
    CatalogModel(id="vendor/reads-only", name="Reads only", input_modalities=("text",)),
    CatalogModel(id="vendor/says-nothing", name="Says nothing"),
]


class _Catalog:
    """A stand-in for ``fetch_models`` that records what it was asked."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, str | None]] = []
        self.fail = False

    async def __call__(
        self, base_url: str, api_key: str | None, *, client: object | None = None
    ) -> list[CatalogModel]:
        self.calls.append((base_url, api_key))
        if self.fail:
            raise CatalogFetchError("the model endpoint answered HTTP 503.")
        return list(_CATALOG)


@pytest.fixture
def catalog(monkeypatch: pytest.MonkeyPatch) -> Iterator[_Catalog]:
    stub = _Catalog()
    monkeypatch.setattr(vision_capabilities, "fetch_models", stub)
    vision_capabilities.reset_cache()
    yield stub
    vision_capabilities.reset_cache()


async def _ask(model_id: str, base_url: str = _BASE_URL) -> bool:
    return await supports_vision(model_id, base_url=base_url, api_key="sk-test")


async def test_a_model_listed_with_image_input_passes(catalog: _Catalog) -> None:
    assert await _ask("vendor/sees") is True


async def test_a_model_listed_without_image_input_is_refused(catalog: _Catalog) -> None:
    assert await _ask("vendor/reads-only") is False


async def test_a_model_the_list_does_not_name_passes(catalog: _Catalog) -> None:
    """The list says nothing, so the provider's answer to the turn decides (ADR-0147 §2)."""
    assert await _ask("vendor/unlisted") is True


async def test_an_entry_that_states_no_inputs_passes(catalog: _Catalog) -> None:
    assert await _ask("vendor/says-nothing") is True


async def test_a_list_that_cannot_be_read_passes_and_is_not_kept(catalog: _Catalog) -> None:
    """A failed read lets the image through, and the next turn asks again (ADR-0147 §3.2)."""
    catalog.fail = True
    assert await _ask("vendor/reads-only") is True
    catalog.fail = False
    assert await _ask("vendor/reads-only") is False
    assert len(catalog.calls) == 2


async def test_an_empty_model_id_is_refused_without_a_read(catalog: _Catalog) -> None:
    assert await _ask("") is False
    assert await _ask("   ") is False
    assert catalog.calls == []


async def test_one_read_serves_the_turns_of_six_hours(
    catalog: _Catalog, monkeypatch: pytest.MonkeyPatch
) -> None:
    clock = [1000.0]
    monkeypatch.setattr(vision_capabilities, "_now", lambda: clock[0])

    assert await _ask("vendor/sees") is True
    clock[0] += CATALOG_TTL_SECONDS - 1
    assert await _ask("vendor/reads-only") is False
    assert len(catalog.calls) == 1

    clock[0] += 2
    assert await _ask("vendor/sees") is True
    assert len(catalog.calls) == 2


async def test_each_endpoint_has_its_own_answer(catalog: _Catalog) -> None:
    await _ask("vendor/sees")
    await _ask("vendor/sees", _OTHER_BASE_URL)
    await _ask("vendor/sees", _BASE_URL + "/")
    assert [base_url for base_url, _key in catalog.calls] == [_BASE_URL, _OTHER_BASE_URL]


async def test_the_read_uses_the_key_of_the_turn(catalog: _Catalog) -> None:
    await _ask("vendor/sees")
    assert catalog.calls == [(_BASE_URL, "sk-test")]


def test_the_list_is_kept_for_six_hours() -> None:
    assert CATALOG_TTL_SECONDS == 6 * 60 * 60


def test_max_image_bytes_is_8_mib() -> None:
    assert MAX_IMAGE_BYTES == 8 * 1024 * 1024


def test_allowed_mime_types_are_exactly_four() -> None:
    assert (
        frozenset({"image/jpeg", "image/png", "image/webp", "image/gif"})
        == ALLOWED_IMAGE_MIME_TYPES
    )
