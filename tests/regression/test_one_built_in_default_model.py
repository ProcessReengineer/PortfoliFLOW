# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (c) 2025-2026 Sönke Pinkernelle

"""Regression guard: one built-in default model, usable by every function (ADR-0145 §5.3).

``services/llm_defaults.py`` is the only runtime module that spells the
built-in default, and whatever it names has to serve every function that
falls back to it: the Reading Desk sends it PDFs (the capability map of
ADR-0027), Shirley sends it images (the allowlist of ADR-0075). A default
that one of the two lists does not know would fail only at run time, and
only for tenants who configured nothing.

Pure: no database, no network, no model.
"""

from __future__ import annotations

from pathlib import Path

from services.llm_defaults import DEFAULT_MODEL
from services.scraper.capabilities import lookup_capability
from services.vision_capabilities import supports_vision

_REPO_ROOT = Path(__file__).resolve().parents[2]

#: The packages whose modules run in a deployment, and the shell scripts that
#: set one up.
_RUNTIME_PACKAGES: tuple[str, ...] = ("bot", "cli", "core", "modules", "services", "web")
_RUNTIME_SCRIPTS: tuple[str, ...] = (
    "scripts/install.sh",
    "scripts/db-init.sh",
    "scripts/db-reset.sh",
)

#: The names that carried a model name of their own before ADR-0145.
_REMOVED_NAMES: tuple[str, ...] = (
    "_DEFAULT_IRENE_MODEL",
    "_DEFAULT_SCRAPER_MODEL",
    "_DEFAULT_RESEARCH_MODEL",
    "DEFAULT_AI_MODEL",
)


def _runtime_sources() -> list[Path]:
    """Every Python module of the runtime packages, plus the set-up scripts."""
    sources = [
        path
        for package in _RUNTIME_PACKAGES
        for path in sorted((_REPO_ROOT / package).rglob("*.py"))
    ]
    sources.extend(_REPO_ROOT / script for script in _RUNTIME_SCRIPTS)
    return sources


def test_the_default_passes_the_reading_desk_gate() -> None:
    """``lookup_capability`` raises for a model outside the capability map."""
    capability = lookup_capability(DEFAULT_MODEL)
    assert capability.max_pdf_mb > 0


def test_the_default_passes_the_vision_gate() -> None:
    assert supports_vision(DEFAULT_MODEL) is True


def test_the_default_is_spelled_in_one_runtime_module_only() -> None:
    spelled = [
        path.relative_to(_REPO_ROOT).as_posix()
        for path in _runtime_sources()
        if DEFAULT_MODEL in path.read_text(encoding="utf-8")
    ]
    assert spelled == ["services/llm_defaults.py"]


def test_the_removed_default_names_stay_removed() -> None:
    offenders = [
        f"{path.relative_to(_REPO_ROOT).as_posix()}: {name}"
        for path in _runtime_sources()
        for name in _REMOVED_NAMES
        if name in path.read_text(encoding="utf-8")
    ]
    assert offenders == []
