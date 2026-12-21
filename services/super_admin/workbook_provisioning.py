# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (c) 2025-2026 Sönke Pinkernelle

"""Import an existing portfolio workbook into a tenant, as its owner (HS-5).

``create-tenant`` makes a tenant with its owner and defaults;
:func:`provision_workbook` gives it its book from an Excel workbook in the
import format — a real portfolio, or for a test account the synthetic
example portfolio the tree ships under ``sample_data/``. It is what the
operator otherwise did by hand: sign in as the owner and run *Upload and
Import* in the web UI. Both paths share :mod:`services.workbook_import`, so
the rows they write cannot drift apart.

The steps, in order:

1. Resolve the tenant by subdomain on the platform registry. The system
   tenant and a deactivated tenant are refused.
2. Resolve the acting owner inside the tenant's own context: the tenant's
   one active owner, or the active owner named by e-mail. The upload row
   must carry a user of the tenant (``uploaded_by`` equals ``app.user_id``,
   the b004 policy), so the audit trail reads exactly as the manual path
   would — the owner uploaded the workbook.
3. Hash the workbook and register it. Bytes already registered in the tenant
   resolve to the existing upload.
4. Import the upload, in one tenant-scoped transaction. A second run
   re-imports the same upload, which is idempotent (replace-by-investment,
   ADR-0043 §3), so it also completes a first run that failed.
5. Re-run the default watchpoint seed (ADR-0116 §8): the ``fx`` pairs only
   become derivable once a book exists.

Nothing here writes a file: the workbook is only read, so the command runs
under ``portfoliflow-admin``'s read-only file system. Every statement on
tenant data runs inside ``tenant_context`` with the owner as user; the one
statement outside it reads the platform's tenant registry.
"""

from __future__ import annotations

import pathlib
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from core.repositories._session import tenant_context
from core.tenant_constants import SYSTEM_TENANT_ID
from services.super_admin.operations import (
    SuperAdminOperationError,
    resolve_tenant_id_by_subdomain,
)
from services.watch_desk.seeding import install_default_watchpoints_for_tenant
from services.workbook_import import (
    WorkbookImportOutcome,
    hash_workbook_file,
    import_workbook_upload,
    register_workbook_upload,
)


class ProvisioningRefusedError(SuperAdminOperationError):
    """The tenant, its owner or the workbook rules the load out."""


@dataclass(frozen=True)
class WorkbookProvisioningSummary:
    """What one load did.

    Attributes:
        tenant_id: The tenant loaded into.
        owner_id: The acting owner.
        owner_email: That owner's e-mail address.
        workbook: The workbook read.
        upload_id: The ``data_uploads`` row imported.
        upload_created: False when the same bytes were registered before and
            this run re-imported the existing upload.
        sheet_count: Sheets parsed and stored by this run; 0 on a re-import.
        outcome: The import's three results.
        watchpoints_created: Default watchpoints the seed added after the
            import; 0 when the tenant already had them all.
    """

    tenant_id: UUID
    owner_id: UUID
    owner_email: str
    workbook: pathlib.Path
    upload_id: UUID
    upload_created: bool
    sheet_count: int
    outcome: WorkbookImportOutcome
    watchpoints_created: int


async def _resolve_tenant(engine: AsyncEngine, subdomain: str) -> UUID:
    async with engine.connect() as conn:
        tenant_id = await resolve_tenant_id_by_subdomain(conn, subdomain)
        row = (
            await conn.execute(
                text("SELECT is_active FROM tenants WHERE id = :tid"),
                {"tid": str(tenant_id)},
            )
        ).one()
    if tenant_id == SYSTEM_TENANT_ID:
        raise ProvisioningRefusedError(
            f"{subdomain!r} is the system tenant, which holds no domain data."
        )
    if not row.is_active:
        raise ProvisioningRefusedError(
            f"tenant {subdomain!r} is deactivated; reactivate it before loading a workbook."
        )
    return tenant_id


async def _resolve_owner(
    engine: AsyncEngine, tenant_id: UUID, subdomain: str, owner_email: str | None
) -> tuple[UUID, str]:
    async with tenant_context(engine, tenant_id) as db:
        rows = (
            await db.execute(
                text(
                    "SELECT id, email FROM users "
                    "WHERE tenant_id = :tid AND 'owner' = ANY(roles) AND is_active "
                    "ORDER BY created_at"
                ),
                {"tid": str(tenant_id)},
            )
        ).all()
    owners = [(UUID(str(row.id)), str(row.email)) for row in rows]
    if owner_email is not None:
        wanted = owner_email.strip().lower()
        for owner_id, email in owners:
            if email.lower() == wanted:
                return owner_id, email
        raise ProvisioningRefusedError(
            f"tenant {subdomain!r} has no active owner with the e-mail address {owner_email!r}."
        )
    if not owners:
        raise ProvisioningRefusedError(
            f"tenant {subdomain!r} has no active owner; provision it with create-tenant first."
        )
    if len(owners) > 1:
        raise ProvisioningRefusedError(
            f"tenant {subdomain!r} has {len(owners)} active owners; "
            "name the one to act as with --owner-email."
        )
    return owners[0]


async def provision_workbook(
    engine: AsyncEngine,
    *,
    subdomain: str,
    workbook: pathlib.Path,
    owner_email: str | None = None,
) -> WorkbookProvisioningSummary:
    """Load a workbook into the tenant behind ``subdomain``, as its owner.

    Args:
        engine: An engine able to read the tenant registry and to open
            tenant-scoped sessions (the CLI's superuser engine).
        subdomain: The tenant's subdomain.
        workbook: The workbook to import.
        owner_email: The active owner to act as. Required only when the
            tenant has more than one.

    Returns:
        The summary of the load.

    Raises:
        TenantNotFoundError: If no tenant has the subdomain.
        ProvisioningRefusedError: If the workbook is missing, the tenant is
            the system tenant or deactivated, or the owner is not
            determined.
        DataImportError: If the workbook cannot be parsed or imported
            (``ImportFormatError`` included).
        ValidationError: If a sheet fails structural validation.
    """
    path = workbook
    if not path.is_file():
        raise ProvisioningRefusedError(f"workbook not found or not a regular file: {path}")

    tenant_id = await _resolve_tenant(engine, subdomain)
    owner_id, resolved_email = await _resolve_owner(engine, tenant_id, subdomain, owner_email)

    file_hash, size_bytes = hash_workbook_file(path)
    registration = await register_workbook_upload(
        engine,
        tenant_id=tenant_id,
        user_id=owner_id,
        path=path,
        filename=path.name,
        file_hash=file_hash,
        size_bytes=size_bytes,
    )

    async with tenant_context(engine, tenant_id, user_id=owner_id) as db:
        outcome = await import_workbook_upload(db, registration.upload.id, user_id=owner_id)

    watchpoints_created = await install_default_watchpoints_for_tenant(engine, tenant_id, owner_id)

    return WorkbookProvisioningSummary(
        tenant_id=tenant_id,
        owner_id=owner_id,
        owner_email=resolved_email,
        workbook=path,
        upload_id=registration.upload.id,
        upload_created=registration.created,
        sheet_count=registration.sheet_count,
        outcome=outcome,
        watchpoints_created=watchpoints_created,
    )
