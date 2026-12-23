# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (c) 2025-2026 Sönke Pinkernelle

"""Regression: exceptions derive from ``PortfoliFlowError`` (ADR-0151).

``web/errors.py`` shows the message of a ``PortfoliFlowError`` to the person
and masks every other exception, so the base class of an exception decides
what a person may read. The rule of ADR-0005 — every project exception
derives from ``PortfoliFlowError`` — therefore has three named kinds of
exception to it (ADR-0151 §2), and this guard pins them:

1. the roots of the self-contained packages, which import nothing from
   ``core/`` (:data:`_SELF_CONTAINED`);
2. a private control-flow class, ``_Name``, raised and caught inside one
   module;
3. the classes of :data:`_NAMED`, each with its reason.

The guard fails when a class outside the hierarchy is added, when a listed
class no longer needs its entry, when a subclass of an exempt root leaves
the root's package, and when a self-contained package starts to import
``core`` — at that point its exceptions can join the hierarchy.

A source read, not an import: the guard needs neither the application nor
a database. A class is followed through its base classes by name; a base
that is defined neither in the scanned tree nor in ``builtins`` (an
exception of a third-party library) is not followed. ``tools/`` holds
development tools and is outside the rule (ADR-0151 §5).
"""

from __future__ import annotations

import ast
import builtins
from functools import cache
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[2]
_SCANNED = ("core", "services", "modules", "web", "bot", "cli")
_BASE = "PortfoliFlowError"

#: Self-contained package (or module) → the classes in it that derive from a
#: built-in exception directly. Their subclasses stay inside the package.
_SELF_CONTAINED: dict[str, frozenset[str]] = {
    "services/voice": frozenset({"VoiceError"}),
    "services/voice_call": frozenset({"VoiceCallError"}),
    "services/market_data": frozenset({"MarketDataError", "BloombergGatewayError"}),
    "services/provider_channel": frozenset(
        {
            "DirectoryVerificationError",
            "SchemaError",
            "SealedBoxError",
            "UnsupportedEncryptionKeyType",
        }
    ),
    "services/provider_directory": frozenset(
        {"CacheMetaError", "DirectoryUnavailable", "SignatureFileError"}
    ),
    "services/openrouter_catalog.py": frozenset({"CatalogFetchError"}),
}

#: Module → a class that stays outside the hierarchy, for the reason given.
_NAMED: dict[str, frozenset[str]] = {
    # Its message quotes the model's response. In the hierarchy that text
    # would be shown verbatim wherever the exception reached a person.
    "services/scraper/json_parser.py": frozenset({"JsonParseError"}),
}

_BUILTIN_EXCEPTIONS = frozenset(
    name
    for name, value in vars(builtins).items()
    if isinstance(value, type) and issubclass(value, BaseException)
)


def _base_names(node: ast.ClassDef) -> list[str]:
    names = []
    for base in node.bases:
        if isinstance(base, ast.Name):
            names.append(base.id)
        elif isinstance(base, ast.Attribute):
            names.append(base.attr)
    return names


@cache
def _classes() -> list[tuple[str, str, list[str]]]:
    """Every class of the scanned packages: ``(path, name, base names)``. Read once."""
    found = []
    for package in _SCANNED:
        for path in sorted((_ROOT / package).rglob("*.py")):
            relative = path.relative_to(_ROOT).as_posix()
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=relative)
            for node in ast.walk(tree):
                if isinstance(node, ast.ClassDef):
                    found.append((relative, node.name, _base_names(node)))
    return found


def _in_hierarchy(
    name: str, bases_by_name: dict[str, list[list[str]]], seen: frozenset[str]
) -> bool:
    if name == _BASE:
        return True
    if name in seen:
        return False
    return any(
        _in_hierarchy(base, bases_by_name, seen | {name})
        for bases in bases_by_name.get(name, [])
        for base in bases
    )


def _exempt_home(path: str, name: str) -> str | None:
    """The package or module whose entry exempts this root, or ``None``."""
    for home, names in (*_SELF_CONTAINED.items(), *_NAMED.items()):
        if name in names and (path == home or path.startswith(home + "/")):
            return home
    return None


def _outside_roots() -> list[tuple[str, str]]:
    """``(path, name)`` of every class that derives from a built-in exception directly."""
    classes = _classes()
    bases_by_name: dict[str, list[list[str]]] = {}
    for _, name, bases in classes:
        bases_by_name.setdefault(name, []).append(bases)
    return [
        (path, name)
        for path, name, bases in classes
        if name != _BASE
        and any(base in _BUILTIN_EXCEPTIONS for base in bases)
        and not _in_hierarchy(name, bases_by_name, frozenset())
    ]


def test_every_exception_outside_the_hierarchy_is_named() -> None:
    """A class deriving from a built-in exception is private or on a list."""
    offenders = [
        f"{path}: {name}"
        for path, name in _outside_roots()
        if not name.startswith("_") and _exempt_home(path, name) is None
    ]
    assert not offenders, (
        "These exception classes derive from a built-in exception and not from "
        "PortfoliFlowError: "
        + "; ".join(offenders)
        + ". Derive them from the hierarchy in core/exceptions.py and write the "
        "message for the person who will read it (ADR-0151 §1). The lists in this "
        "module grow only by a decision."
    )


def test_the_lists_name_no_class_that_left() -> None:
    """Every listed class exists where listed and still derives from a built-in."""
    present = set(_outside_roots())
    stale = [
        f"{home}: {name}"
        for home, names in (*_SELF_CONTAINED.items(), *_NAMED.items())
        for name in sorted(names)
        if not any(
            found == name and (path == home or path.startswith(home + "/"))
            for path, found in present
        )
    ]
    assert not stale, (
        "Listed as standing outside the hierarchy, but not found there any more: "
        + "; ".join(stale)
        + ". Remove the entry (ADR-0151 §4)."
    )


def test_subclasses_of_an_exempt_root_stay_in_its_package() -> None:
    """An exemption covers a package, not whatever derives from its root."""
    roots = {name: _exempt_home(path, name) for path, name in _outside_roots()}
    private = {name: path for path, name in _outside_roots() if name.startswith("_")}
    classes = _classes()
    bases_by_name: dict[str, list[list[str]]] = {}
    for _, name, bases in classes:
        bases_by_name.setdefault(name, []).append(bases)

    def exempt_ancestor(name: str, seen: frozenset[str]) -> str | None:
        if name in seen:
            return None
        if name in roots or name in private:
            return name
        for bases in bases_by_name.get(name, []):
            for base in bases:
                hit = exempt_ancestor(base, seen | {name})
                if hit is not None:
                    return hit
        return None

    strays = []
    for path, name, bases in classes:
        if name in roots or name in private:
            continue
        for base in bases:
            root = exempt_ancestor(base, frozenset())
            if root is None:
                continue
            home = private[root] if root in private else roots[root]
            if home is not None and not (path == home or path.startswith(home + "/")):
                strays.append(f"{path}: {name} derives from {root} ({home})")
    assert not strays, (
        "These classes derive from an exception that stands outside the hierarchy "
        "and live outside its package or module: " + "; ".join(strays) + " (ADR-0151 §2)."
    )


def test_a_self_contained_package_imports_nothing_from_core() -> None:
    """The exemption's reason: these packages do not import ``core``."""
    offenders = []
    for home in _SELF_CONTAINED:
        target = _ROOT / home
        paths = [target] if target.is_file() else sorted(target.rglob("*.py"))
        assert paths, f"{home} holds no module; remove its entry (ADR-0151 §4)."
        for path in paths:
            relative = path.relative_to(_ROOT).as_posix()
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"), filename=relative)):
                if isinstance(node, ast.Import):
                    modules = [alias.name for alias in node.names]
                elif isinstance(node, ast.ImportFrom) and node.level == 0:
                    modules = [node.module or ""]
                else:
                    continue
                if any(module == "core" or module.startswith("core.") for module in modules):
                    offenders.append(f"{relative}:{node.lineno}")
    assert not offenders, (
        "These modules of a self-contained package import core: "
        + ", ".join(offenders)
        + ". A package that imports core derives its exceptions from "
        "PortfoliFlowError; re-parent them and remove the package from "
        "_SELF_CONTAINED (ADR-0151 §2)."
    )
