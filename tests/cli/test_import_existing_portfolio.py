# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (c) 2025-2026 Sönke Pinkernelle

"""Tests for the ``portfoliflow import-existing-portfolio`` CLI **wrapper** (HS-5).

The orchestration lives in
:func:`services.super_admin.workbook_provisioning.provision_workbook` and is
pinned against the live database by
``tests/services/super_admin/test_workbook_provisioning.py``. What this
command owns — and what these database-free tests cover — is the wrapper:

- registration on the root Typer app, with its three options, ``--workbook``
  among the required ones;
- the arguments reaching the provisioning call unchanged;
- the start-up schema check (#099) running first, and a schema behind the
  shipped head exiting 2 before any tenant is touched;
- the superuser engine built once per run and disposed in a ``finally``;
- the exit-code mapping: a refusal or a configuration error → 2, an import
  failure → 3, anything else → 1;
- the report lines, among them the re-import line of a second run.

Invoked through Typer's :class:`CliRunner`, as in ``tests/cli/test_irene_tick.py``.
"""

from __future__ import annotations

import logging
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from uuid import UUID

import pytest
from typer.testing import CliRunner

import cli.import_existing_portfolio as import_existing_portfolio
from cli import app
from core.exceptions import ConfigurationError, DataImportError
from services.schema_revision import SchemaBehindError
from services.super_admin.workbook_provisioning import ProvisioningRefusedError
from tests.cli._help import plain

runner = CliRunner()

_TENANT_ID = UUID("00000000-0000-4000-8000-0000000000a1")
_UPLOAD_ID = UUID("00000000-0000-4000-8000-0000000000b2")
_ARGS = [
    "import-existing-portfolio",
    "--subdomain",
    "example-capital",
    "--workbook",
    "sample_data/PortfoliFLOW_example_portfolio.xlsx",
]


class _FakeEngine:
    def __init__(self) -> None:
        self.disposed = False

    async def dispose(self) -> None:
        self.disposed = True


def _summary(*, upload_created: bool, errors: tuple[str, ...] = ()) -> Any:
    result = SimpleNamespace(
        investments_created=2 if upload_created else 0,
        investments_updated=0 if upload_created else 2,
        investments_deactivated=0,
        investments_reactivated=0,
        navs_replaced=2,
        cashflows_replaced=2,
        errors=list(errors),
        warnings=[],
    )
    outcome = SimpleNamespace(
        result=result,
        benchmark_result=SimpleNamespace(n_benchmarks=0, n_observations=0),
        fx_result=SimpleNamespace(n_rates=0),
    )
    return SimpleNamespace(
        tenant_id=_TENANT_ID,
        owner_id=UUID("00000000-0000-4000-8000-0000000000c3"),
        owner_email="owner@example-capital.test",
        workbook=Path("sample_data/PortfoliFLOW_example_portfolio.xlsx"),
        upload_id=_UPLOAD_ID,
        upload_created=upload_created,
        sheet_count=10 if upload_created else 0,
        outcome=outcome,
        watchpoints_created=1,
    )


def _install(
    monkeypatch: pytest.MonkeyPatch,
    *,
    provision_raises: Exception | None = None,
    schema_raises: Exception | None = None,
    upload_created: bool = True,
    errors: tuple[str, ...] = (),
) -> dict[str, Any]:
    rec: dict[str, Any] = {"engine": _FakeEngine(), "calls": [], "order": [], "built": 0}

    def _fake_engine() -> Any:
        rec["built"] += 1
        return rec["engine"]

    async def _fake_require_schema(engine: Any, *, component: str) -> None:
        rec["order"].append(("schema", component))
        if schema_raises is not None:
            raise schema_raises

    async def _fake_provision(engine: Any, **kwargs: Any) -> Any:
        rec["order"].append(("provision", None))
        rec["calls"].append({"engine": engine, **kwargs})
        if provision_raises is not None:
            raise provision_raises
        return _summary(upload_created=upload_created, errors=errors)

    monkeypatch.setattr(import_existing_portfolio, "superuser_engine", _fake_engine)
    monkeypatch.setattr(import_existing_portfolio, "require_schema", _fake_require_schema)
    monkeypatch.setattr(import_existing_portfolio, "provision_workbook", _fake_provision)
    return rec


def test_command_is_registered_with_its_options() -> None:
    result = runner.invoke(app, ["import-existing-portfolio", "--help"], env={"COLUMNS": "200"})
    output = plain(result.output)

    assert result.exit_code == 0, result.output
    for option in ("--subdomain", "--workbook", "--owner-email"):
        assert option in output


def test_arguments_reach_the_provisioning_call(monkeypatch: pytest.MonkeyPatch) -> None:
    rec = _install(monkeypatch)
    result = runner.invoke(
        app,
        [
            "import-existing-portfolio",
            "--subdomain",
            "example-capital",
            "--workbook",
            "/srv/books/own.xlsx",
            "--owner-email",
            "owner@example-capital.test",
        ],
    )
    assert result.exit_code == 0, result.output
    assert rec["calls"] == [
        {
            "engine": rec["engine"],
            "subdomain": "example-capital",
            "workbook": Path("/srv/books/own.xlsx"),
            "owner_email": "owner@example-capital.test",
        }
    ]


def test_the_owner_defaults_to_the_service(monkeypatch: pytest.MonkeyPatch) -> None:
    rec = _install(monkeypatch)
    result = runner.invoke(app, _ARGS)
    assert result.exit_code == 0, result.output
    assert rec["calls"][0]["owner_email"] is None


def test_the_workbook_is_required(monkeypatch: pytest.MonkeyPatch) -> None:
    rec = _install(monkeypatch)
    result = runner.invoke(app, ["import-existing-portfolio", "--subdomain", "example-capital"])
    assert result.exit_code == 2
    assert rec["built"] == 0
    assert rec["calls"] == []


def test_schema_check_runs_first_and_the_engine_is_disposed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    rec = _install(monkeypatch)
    result = runner.invoke(app, _ARGS)
    assert result.exit_code == 0, result.output
    assert rec["order"] == [("schema", "import-existing-portfolio"), ("provision", None)]
    assert rec["built"] == 1
    assert rec["engine"].disposed is True


def test_a_schema_behind_the_head_exits_2_before_any_tenant(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    rec = _install(monkeypatch, schema_raises=SchemaBehindError("schema is behind"))
    result = runner.invoke(app, _ARGS)
    assert result.exit_code == 2
    assert rec["calls"] == []
    assert rec["engine"].disposed is True


@pytest.mark.parametrize(
    ("error", "code"),
    [
        (ProvisioningRefusedError("tenant 'x' is deactivated"), 2),
        (ConfigurationError("DATABASE_URL_SUPERUSER is not set"), 2),
        (DataImportError("Cannot parse 'own.xlsx'"), 3),
        (RuntimeError("boom"), 1),
    ],
)
def test_exit_codes(monkeypatch: pytest.MonkeyPatch, error: Exception, code: int) -> None:
    rec = _install(monkeypatch, provision_raises=error)
    result = runner.invoke(app, _ARGS)
    assert result.exit_code == code
    assert rec["engine"].disposed is True


def test_a_first_run_reports_the_registration(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    _install(monkeypatch, upload_created=True)
    with caplog.at_level(logging.INFO, logger="portfoliflow.cli"):
        result = runner.invoke(app, _ARGS)
    assert result.exit_code == 0, result.output
    text = caplog.text
    assert f"as upload {_UPLOAD_ID} (10 sheets)" in text
    assert "investments created=2 updated=0" in text
    assert "default watchpoints created=1" in text


def test_a_second_run_reports_the_re_import(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    _install(monkeypatch, upload_created=False)
    with caplog.at_level(logging.INFO, logger="portfoliflow.cli"):
        result = runner.invoke(app, _ARGS)
    assert result.exit_code == 0, result.output
    assert f"is already upload {_UPLOAD_ID} (same file hash); import re-applied" in caplog.text


def test_row_errors_are_reported_and_do_not_fail_the_run(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    _install(monkeypatch, errors=("row-error-one", "row-error-two"))
    with caplog.at_level(logging.INFO, logger="portfoliflow.cli"):
        result = runner.invoke(app, _ARGS)
    assert result.exit_code == 0, result.output
    assert "the import reported 2 row error(s)" in caplog.text
    assert "row error: row-error-two" in caplog.text
