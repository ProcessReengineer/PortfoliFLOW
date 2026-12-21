# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (c) 2025-2026 Sönke Pinkernelle

"""The Excel workbook import as one service seam (ADR-0041 §3, ADR-0043 §3).

The import has two steps, and each is one function here:

* :func:`register_workbook_upload` — deduplicate by the file's SHA-256 in the
  active tenant, parse the workbook with :func:`load_excel`, and persist the
  immutable snapshot (``data_uploads`` and ``data_upload_sheets``). A second
  registration of the same bytes returns the existing upload.
* :func:`import_workbook_upload` — transform a registered upload into the
  normalised investment rows, the benchmark sheets (ADR-0061), the ``FX
  rates`` sheet (ADR-0099 §5) and the AUM reconciliation (ADR-0103 §3),
  bracketed by the Cases NAV write seam (ADR-0138 §7, D-CS-B-17), in the
  caller's one tenant-scoped transaction.

:func:`dry_run_workbook_upload` projects the counts of the first transform
without writing, and :func:`hash_workbook_file` hashes a workbook that is
already on disk without writing anything.

Two callers share them: the web route (``web/routes/data_import.py``), which
streams the upload to a temporary file first, and the provisioning command,
which reads a workbook from the checkout. The ``data_uploads`` row must carry
a user of the tenant: ``uploaded_by`` has to equal ``app.user_id`` (the b004
restrictive policy), so every caller passes the acting user to
``tenant_context`` and to these functions alike.
"""

from __future__ import annotations

import hashlib
import pathlib
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from core.repositories._session import tenant_context
from core.repositories.anlv_category_repository import AnlVCategoryRepository
from core.repositories.asset_class_benchmark_mapping_repository import (
    AssetClassBenchmarkMappingRepository,
)
from core.repositories.asset_class_repository import AssetClassRepository
from core.repositories.benchmark_observation_repository import (
    BenchmarkObservationRepository,
)
from core.repositories.benchmark_repository import BenchmarkRepository
from core.repositories.data_upload_repository import DataUploadDTO, DataUploadRepository
from core.repositories.fx_rate_repository import FxRateRepository
from core.repositories.instrument_price_repository import (
    InstrumentPriceRepository,
)
from core.repositories.investment_bond_analytics_repository import (
    InvestmentBondAnalyticsRepository,
)
from core.repositories.investment_cashflow_repository import (
    InvestmentCashflowRepository,
)
from core.repositories.investment_identifier_repository import (
    InvestmentIdentifierRepository,
)
from core.repositories.investment_maturity_weights_repository import (
    InvestmentMaturityWeightsRepository,
)
from core.repositories.investment_nav_repository import InvestmentNavRepository
from core.repositories.investment_rating_weights_repository import (
    InvestmentRatingWeightsRepository,
)
from core.repositories.investment_region_weights_repository import (
    InvestmentRegionWeightsRepository,
)
from core.repositories.investment_repository import InvestmentRepository
from core.repositories.investment_sector_weights_repository import (
    InvestmentSectorWeightsRepository,
)
from core.repositories.limits_repository import LimitsRepository
from core.repositories.position_transaction_repository import (
    PositionTransactionRepository,
)
from core.repositories.region_repository import RegionRepository
from core.repositories.sector_repository import SectorRepository
from core.repositories.tenant_repository import TenantRepository
from services.cases import linked_investment_ids, nav_restated_after, snapshot_actual_series
from services.data_normalization import InvestmentExtractionResult, InvestmentExtractor
from services.data_normalization.excel_workbook_loader import load_excel
from services.investments.investment_service import (
    BenchmarkImportResult,
    FxRateImportResult,
    InvestmentService,
)

#: The persisted database format-version identifier (see
#: ``data_uploads.format_version``). It remains unchanged for audit-trail
#: integrity per ADR-0059. User-facing references to this format use the
#: term "Excel import format".
FORMAT_VERSION: str = "v2"

_HASH_CHUNK_BYTES: int = 64 * 1024


@dataclass(frozen=True)
class WorkbookRegistration:
    """The upload a registration resolved to.

    Attributes:
        upload: The ``data_uploads`` row — new, or the existing row with the
            same file hash in the active tenant.
        created: True when this call persisted the row; False when the bytes
            were already registered and the existing row was returned.
        sheet_count: The number of sheets this call parsed and stored; 0
            when the existing row was returned.
    """

    upload: DataUploadDTO
    created: bool
    sheet_count: int


@dataclass(frozen=True)
class WorkbookImportOutcome:
    """The three results of one import of a registered upload.

    Attributes:
        result: The investment transform's result, with the AUM
            reconciliation's warnings merged into ``warnings``.
        benchmark_result: The benchmark transform's result (zero counts when
            the workbook has no benchmark sheets).
        fx_result: The ``FX rates`` transform's result (zero counts when the
            workbook has no ``FX rates`` sheet).
    """

    result: InvestmentExtractionResult
    benchmark_result: BenchmarkImportResult
    fx_result: FxRateImportResult


def hash_workbook_file(path: pathlib.Path) -> tuple[str, int]:
    """Return ``(sha256_hex, size_bytes)`` of a file on disk.

    Reads the file in chunks and writes nothing, so it runs on a read-only
    file system. The digest is the one the web route computes while it
    streams an upload, so the same workbook deduplicates across both paths.
    """
    digest = hashlib.sha256()
    size = 0
    with path.open("rb") as handle:
        while chunk := handle.read(_HASH_CHUNK_BYTES):
            digest.update(chunk)
            size += len(chunk)
    return digest.hexdigest(), size


async def register_workbook_upload(
    engine: AsyncEngine,
    *,
    tenant_id: UUID,
    user_id: UUID,
    path: pathlib.Path,
    filename: str,
    file_hash: str,
    size_bytes: int,
) -> WorkbookRegistration:
    """Register a workbook on disk as an upload of the tenant.

    The duplicate check runs before any parsing work, in its own
    tenant-scoped transaction; the parse runs outside a transaction; the
    insert runs in a second one. ``path`` is only read.

    Args:
        engine: The engine to open the tenant-scoped sessions on.
        tenant_id: The tenant the upload belongs to.
        user_id: The acting user of that tenant; recorded as
            ``uploaded_by`` and bound as ``app.user_id``.
        path: The workbook to parse.
        filename: The sanitised display name to store.
        file_hash: SHA-256 of the file's bytes, hex-encoded.
        size_bytes: Size of the file in bytes.

    Returns:
        The registration: the new row with ``created=True``, or the
        existing row with the same hash with ``created=False``.

    Raises:
        DataImportError: If the file cannot be parsed as an import workbook.
        ValidationError: If a recognised sheet fails structural validation.
    """
    async with tenant_context(engine, tenant_id, user_id=user_id) as db:
        existing = await DataUploadRepository(db).get_by_hash(file_hash)
    if existing is not None:
        return WorkbookRegistration(upload=existing, created=False, sheet_count=0)

    sheets = load_excel(path)

    async with tenant_context(engine, tenant_id, user_id=user_id) as db:
        created = await DataUploadRepository(db).create_upload(
            uploaded_by=user_id,
            filename=filename,
            file_hash=file_hash,
            size_bytes=size_bytes,
            format_version=FORMAT_VERSION,
            sheets=sheets,
        )
    return WorkbookRegistration(upload=created, created=True, sheet_count=len(sheets))


def _investment_service(db: AsyncSession) -> InvestmentService:
    return InvestmentService(
        investments=InvestmentRepository(db),
        navs=InvestmentNavRepository(db),
        cashflows=InvestmentCashflowRepository(db),
        position_transactions=PositionTransactionRepository(db),
        instrument_prices=InstrumentPriceRepository(db),
    )


async def _transform_investments(
    service: InvestmentService,
    db: AsyncSession,
    upload_id: UUID,
    *,
    user_id: UUID,
    dry_run: bool,
) -> InvestmentExtractionResult:
    return await service.transform_upload_to_investments(
        upload_id,
        user_id=user_id,
        asset_class_repository=AssetClassRepository(db),
        data_upload_repository=DataUploadRepository(db),
        extractor=InvestmentExtractor(),
        region_repository=RegionRepository(db),
        sector_repository=SectorRepository(db),
        region_weights_repository=InvestmentRegionWeightsRepository(db),
        sector_weights_repository=InvestmentSectorWeightsRepository(db),
        investment_identifier_repository=InvestmentIdentifierRepository(db),
        bond_analytics_repository=InvestmentBondAnalyticsRepository(db),
        rating_weights_repository=InvestmentRatingWeightsRepository(db),
        maturity_weights_repository=InvestmentMaturityWeightsRepository(db),
        anlv_category_repository=AnlVCategoryRepository(db),
        limits_repository=LimitsRepository(db),
        dry_run=dry_run,
    )


async def dry_run_workbook_upload(
    db: AsyncSession,
    upload_id: UUID,
    *,
    user_id: UUID,
) -> InvestmentExtractionResult:
    """Project the investment transform's counts without writing.

    The dry run exercises the investment transform only — not the benchmark
    or FX transforms (ADR-0061 §Decision) and not the AUM reconciliation.

    Args:
        db: Tenant-scoped session opened by the caller.
        upload_id: Row in ``data_uploads`` visible in the active tenant.
        user_id: Acting user, threaded into the service call.

    Raises:
        UploadNotFoundError: If ``upload_id`` is not visible in the tenant.
        ImportFormatError: If the Excel snapshot is structurally invalid.
    """
    service = _investment_service(db)
    return await _transform_investments(service, db, upload_id, user_id=user_id, dry_run=True)


async def import_workbook_upload(
    db: AsyncSession,
    upload_id: UUID,
    *,
    user_id: UUID,
) -> WorkbookImportOutcome:
    """Import a registered upload into the tenant's book.

    Everything runs in the caller's transaction, so a failure anywhere rolls
    the whole import back, the Cases lines included. The order is the
    import's contract: the investments first; the NAV write seam's diff right
    after them; the benchmark sheets; the ``FX rates`` sheet; and the AUM
    reconciliation last, so that it sees this workbook's own NAVs and rates.
    Re-importing the same upload is idempotent (replace-by-investment per
    ADR-0043 §3, ADR-0061 §Decision, ADR-0099 §5).

    Args:
        db: Tenant-scoped session opened by the caller with ``user_id``.
        upload_id: Row in ``data_uploads`` visible in the active tenant.
        user_id: Acting user, threaded into every transform.

    Returns:
        The three results, the AUM warnings merged into the first.

    Raises:
        UploadNotFoundError: If ``upload_id`` is not visible in the tenant.
        ImportFormatError: If the Excel snapshot is structurally invalid.
        ValidationError: If the benchmark mapping names an unknown asset
            class or a weight lies outside [0, 1], or the ``FX rates`` sheet
            has a malformed header.
    """
    service = _investment_service(db)
    # A NAV write seam (ADR-0138 §7, D-CS-B-17): the reported series of every
    # case-linked investment is captured before the import rewrites it and
    # diffed after, in this one transaction — a failed import rolls the
    # lines back too.
    before = await snapshot_actual_series(db, await linked_investment_ids(db))
    result = await _transform_investments(service, db, upload_id, user_id=user_id, dry_run=False)
    await nav_restated_after(db, before=before, now=datetime.now(timezone.utc))

    # Benchmark sheets, if the workbook has them. The service returns a
    # zero result when none are present.
    benchmark_result = await service.transform_benchmarks_from_upload(
        upload_id,
        user_id=user_id,
        data_upload_repository=DataUploadRepository(db),
        asset_class_repository=AssetClassRepository(db),
        benchmark_repository=BenchmarkRepository(db),
        benchmark_observation_repository=BenchmarkObservationRepository(db),
        mapping_repository=AssetClassBenchmarkMappingRepository(db),
    )

    # The ``FX rates`` sheet, if present; a zero result otherwise.
    fx_result = await service.transform_fx_rates_from_upload(
        upload_id,
        user_id=user_id,
        data_upload_repository=DataUploadRepository(db),
        fx_rate_repository=FxRateRepository(db),
    )

    # The (optional) AUM sheet is a control, not data: each stated figure is
    # compared against the book, and a deviation beyond the NAV quantum
    # surfaces as an import warning. Nothing is written, nothing raises.
    aum_warnings = await service.reconcile_aum_sheet(
        upload_id,
        data_upload_repository=DataUploadRepository(db),
        tenant_repository=TenantRepository(db),
        fx_rate_repository=FxRateRepository(db),
    )
    result = replace(result, warnings=result.warnings + aum_warnings)

    return WorkbookImportOutcome(
        result=result,
        benchmark_result=benchmark_result,
        fx_result=fx_result,
    )
