# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (c) 2025-2026 Sönke Pinkernelle

"""``portfoliflow import-existing-portfolio`` — give a tenant its book (HS-5).

Imports an existing portfolio — an Excel workbook in the import format — into
an existing tenant, acting as its owner. Run it right after
``create-tenant``; on a hosted instance through the wrapper, for a test
account with the example portfolio the tree ships::

    sudo portfoliflow-admin portfoliflow import-existing-portfolio \\
        --subdomain example-capital \\
        --workbook sample_data/PortfoliFLOW_example_portfolio.xlsx

The wrapper runs from the installation directory, so a relative path
resolves against the checkout.

The orchestration lives in
:func:`services.super_admin.workbook_provisioning.provision_workbook`; this
wrapper owns the engine's lifecycle, the start-up schema check (#099) — a
schema behind the shipped head exits 2 before any tenant is touched — the
report lines and the exit codes:

* 0 — loaded (row-level import errors are reported, as the web import
  reports them, and do not fail the run);
* 2 — a configuration error, a schema behind the head, or a refusal: no
  such tenant, the system tenant, a deactivated tenant, no single active
  owner, a missing workbook;
* 3 — the workbook could not be parsed or imported; the import is one
  transaction, so nothing of it was written;
* 1 — anything else.

A second run re-imports the same upload (its bytes are recognised by hash)
and leaves the book as the first run did. The command writes no file.
"""

from __future__ import annotations

import asyncio
import logging
import time
from pathlib import Path

import typer

from cli._db import superuser_engine
from core.exceptions import ConfigurationError, PortfoliFlowError
from core.logging_setup import configure_logging
from services.schema_revision import require_schema
from services.super_admin.operations import SuperAdminOperationError
from services.super_admin.workbook_provisioning import (
    WorkbookProvisioningSummary,
    provision_workbook,
)

_LOG = logging.getLogger("portfoliflow.cli")
_COMPONENT = "import-existing-portfolio"
_MAX_LISTED_ROW_ERRORS = 20


async def _run(
    subdomain: str, workbook: Path, owner_email: str | None
) -> WorkbookProvisioningSummary:
    engine = superuser_engine()
    try:
        await require_schema(engine, component=_COMPONENT)
        return await provision_workbook(
            engine, subdomain=subdomain, workbook=workbook, owner_email=owner_email
        )
    finally:
        await engine.dispose()


def _report(summary: WorkbookProvisioningSummary, subdomain: str, elapsed: float) -> None:
    result = summary.outcome.result
    benchmarks = summary.outcome.benchmark_result
    fx = summary.outcome.fx_result
    _LOG.info(
        "%s: tenant %s (%s), acting as owner %s",
        _COMPONENT,
        subdomain,
        summary.tenant_id,
        summary.owner_email,
    )
    if summary.upload_created:
        _LOG.info(
            "%s: registered %s as upload %s (%d sheets)",
            _COMPONENT,
            summary.workbook,
            summary.upload_id,
            summary.sheet_count,
        )
    else:
        _LOG.info(
            "%s: %s is already upload %s (same file hash); import re-applied",
            _COMPONENT,
            summary.workbook,
            summary.upload_id,
        )
    _LOG.info(
        "%s: investments created=%d updated=%d deactivated=%d reactivated=%d "
        "navs=%d cashflows=%d benchmarks=%d benchmark_observations=%d fx_rates=%d",
        _COMPONENT,
        result.investments_created,
        result.investments_updated,
        result.investments_deactivated,
        result.investments_reactivated,
        result.navs_replaced,
        result.cashflows_replaced,
        benchmarks.n_benchmarks,
        benchmarks.n_observations,
        fx.n_rates,
    )
    if result.errors:
        _LOG.warning("%s: the import reported %d row error(s)", _COMPONENT, len(result.errors))
        for error in result.errors[:_MAX_LISTED_ROW_ERRORS]:
            _LOG.warning("%s: row error: %s", _COMPONENT, error)
    if result.warnings:
        _LOG.info("%s: the import reported %d warning(s)", _COMPONENT, len(result.warnings))
    _LOG.info(
        "%s: default watchpoints created=%d; done in %.1f s",
        _COMPONENT,
        summary.watchpoints_created,
        elapsed,
    )


def import_existing_portfolio_command(
    subdomain: str = typer.Option(..., "--subdomain", help="The tenant's subdomain"),
    workbook: Path = typer.Option(
        ...,
        "--workbook",
        help="The portfolio workbook (Excel import format) to import",
    ),
    owner_email: str | None = typer.Option(
        None,
        "--owner-email",
        help="Active owner to act as; needed only when the tenant has several",
    ),
) -> None:
    """Import an existing portfolio workbook into a tenant, as its owner."""
    configure_logging()
    started = time.monotonic()
    try:
        summary = asyncio.run(_run(subdomain, workbook, owner_email))
    except (ConfigurationError, SuperAdminOperationError) as exc:
        _LOG.error("%s: %s", _COMPONENT, exc.message)
        raise typer.Exit(code=2) from exc
    except PortfoliFlowError as exc:
        _LOG.error("%s: %s", _COMPONENT, exc.message)
        raise typer.Exit(code=3) from exc
    except Exception as exc:  # noqa: BLE001 - surface a clean exit code
        _LOG.error("%s: unexpected failure: %s", _COMPONENT, exc)
        raise typer.Exit(code=1) from exc
    _report(summary, subdomain, time.monotonic() - started)
