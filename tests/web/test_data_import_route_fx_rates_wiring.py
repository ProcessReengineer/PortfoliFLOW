# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (c) 2025-2026 Sönke Pinkernelle

"""Wiring guard: the import write path persists the ``FX rates`` sheet (ADR-0099 §5).

Regression coverage mirroring
``tests/web/test_data_import_route_benchmarks.py``, whose reason for
existing was a hotfix where
``InvestmentService.transform_benchmarks_from_upload`` was unit-tested in
isolation but **never invoked** by the upload route — the JSONB upload
carried the sheets, but nothing landed in the DB.

``transform_fx_rates_from_upload`` (Block 2 of the multi-currency
programme) is exactly the same shape of hazard: a fully-tested transform
that the write path must actually call, or the ``FX rates`` sheet is
silently dropped from the import.

The write path lives in ``services/workbook_import.py`` since P-HS-5a; the
route ``web/routes/data_import.py`` delegates to it, and so does the
provisioning command. This module is the database-free half of the guard,
in two parts: a static AST check that the service module calls the
transform and constructs its repository, and one that the route delegates
to the service rather than wiring a second copy of the import. Neither can
be fooled by a call surviving only inside a comment or docstring. Both run
in the fast CI tier, which has no database.

The behavioural route guard for both sheets is the live-DB test in
``test_data_import_route_benchmarks.py``: it uploads the committed
``sample_data/PortfoliFLOW_example_portfolio.xlsx`` and asserts the
``fx_rates_created`` counter alongside the benchmark counters. The
end-to-end round-trip (hand-built ``FX rates`` workbook → ``fx_rates``
rows whose triples match the headers and cells) is covered behaviourally
at the service layer in
``tests/services/test_investment_service_transform_fx_rates.py``.
"""

from __future__ import annotations

import ast
import pathlib

_REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]
_ROUTE_PATH = _REPO_ROOT / "web" / "routes" / "data_import.py"
_SERVICE_PATH = _REPO_ROOT / "services" / "workbook_import.py"


def _tree(path: pathlib.Path) -> ast.AST:
    return ast.parse(path.read_text(encoding="utf-8"))


def _attribute_calls(tree: ast.AST, attr: str) -> list[ast.Call]:
    """Return every ``ast.Call`` whose callee is a ``.<attr>(...)`` access."""
    return [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == attr
    ]


def _name_calls(tree: ast.AST, name: str) -> list[ast.Call]:
    """Return every ``ast.Call`` whose callee is the bare name ``name``."""
    return [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == name
    ]


def test_service_calls_transform_fx_rates_from_upload() -> None:
    """The import service must call ``transform_fx_rates_from_upload``.

    If this guard goes red, the FX rates sheet is being parsed and
    stored in the upload snapshot but never persisted into ``fx_rates``
    — the exact silent-drop failure the benchmark guard was written to
    catch. The fix is to re-wire the call into
    ``import_workbook_upload``, not to relax this test.
    """
    calls = _attribute_calls(_tree(_SERVICE_PATH), "transform_fx_rates_from_upload")
    assert calls, (
        "services/workbook_import.py no longer calls "
        "transform_fx_rates_from_upload — the FX rates sheet would be "
        "silently dropped from the import write path (ADR-0099 §5)."
    )


def test_service_constructs_fx_rate_repository() -> None:
    """The import service must construct an ``FxRateRepository``.

    A companion to the call-site guard: the transform takes the FX
    repository as a keyword argument, so a live ``FxRateRepository(...)``
    construction in the service is the second half of the wiring. Losing
    it would break the call the first guard protects.
    """
    assert _name_calls(_tree(_SERVICE_PATH), "FxRateRepository"), (
        "services/workbook_import.py no longer constructs an "
        "FxRateRepository — the FX rates transform cannot be wired "
        "without it (ADR-0099 §5)."
    )


def test_route_delegates_the_import_to_the_service() -> None:
    """The route registers, previews and imports through the service only.

    One wiring of the import, shared by the route and the provisioning
    command: the route calls the three service functions and constructs no
    ``InvestmentService`` of its own. A second copy of the wiring in the
    route is how a transform once went missing from one path and not the
    other.
    """
    route = _tree(_ROUTE_PATH)
    for name in (
        "register_workbook_upload",
        "dry_run_workbook_upload",
        "import_workbook_upload",
    ):
        assert _name_calls(route, name), (
            f"web/routes/data_import.py no longer calls {name} — the route "
            "must delegate the import to services/workbook_import.py."
        )
    assert not _name_calls(route, "InvestmentService"), (
        "web/routes/data_import.py constructs an InvestmentService again — "
        "the import wiring belongs in services/workbook_import.py alone."
    )
