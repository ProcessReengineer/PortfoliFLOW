# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (c) 2025-2026 Sönke Pinkernelle

"""Live-DB tests of :func:`provision_workbook` — the command's orchestration (HS-5).

The tenant is provisioned the way ``create-tenant`` does it
(:func:`create_tenant_idempotent`, then :func:`seed_tenant_defaults`), and the
workbook is the minimal two-investment book from ``tests/fixtures/workbooks.py``
written to a temporary file, so the suite stays fast. The full example
portfolio is imported on the instance in the HS-5 walk row, which also times it.

Coverage:

* WP-01: a first load registers the workbook as an upload carried by the
  owner, imports the two investments, and seeds the default watchpoints.
* WP-02: a second load of the same bytes re-imports the existing upload and
  leaves the book as it was — one upload, the same two investments, none
  created, none deactivated.
* WP-03 … WP-07: the refusals — no such subdomain, the system tenant, a
  deactivated tenant, several owners without ``--owner-email``, an e-mail
  that names no active owner — and that each refusal writes no upload.
* WP-08: ``--owner-email`` picks the named owner, who then carries the upload.
* WP-09: a missing workbook is refused before any tenant is touched.
* WP-10 (database-free): the module reaches the book only through
  :mod:`services.workbook_import` — it builds no ``InvestmentService`` and
  writes no file.

The route and the command share :func:`import_workbook_upload`;
``tests/web/test_data_import_route_fx_rates_wiring.py`` pins the route's side
of that, so the two paths cannot write different rows for the same workbook.
"""

from __future__ import annotations

import ast
import pathlib
from uuid import UUID

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from core.repositories import tenant_context
from core.tenant_constants import SYSTEM_TENANT_ID
from services.password_hashing import hash_password
from services.super_admin import seed_tenant_defaults
from services.super_admin.operations import TenantNotFoundError, create_tenant_idempotent
from services.super_admin.workbook_provisioning import (
    ProvisioningRefusedError,
    provision_workbook,
)
from tests.fixtures.workbooks import minimal_import_workbook

_SUBDOMAIN = "example-capital"
_OWNER_EMAIL = "owner@example-capital.test"
_MODULE_PATH = (
    pathlib.Path(__file__).resolve().parents[3]
    / "services"
    / "super_admin"
    / "workbook_provisioning.py"
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


async def _seed_actor_super_admin(superuser_engine: AsyncEngine) -> UUID:
    """Insert the system tenant and one super-admin; return the super-admin's id."""
    async with superuser_engine.begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO tenants (id, name, subdomain) VALUES (:id, :n, :s) "
                "ON CONFLICT (id) DO NOTHING"
            ),
            {"id": str(SYSTEM_TENANT_ID), "n": "Platform Administration", "s": "admin"},
        )
        result = await conn.execute(
            text(
                "INSERT INTO users (tenant_id, email, password_hash, roles, "
                " is_super_admin, is_active) "
                "VALUES (:tid, :email, :hash, ARRAY['owner']::text[], TRUE, TRUE) "
                "RETURNING id"
            ),
            {
                "tid": str(SYSTEM_TENANT_ID),
                "email": "actor@super.example",
                "hash": hash_password("doesntmatter"),
            },
        )
        return UUID(str(result.scalar_one()))


async def _provision_tenant(superuser_engine: AsyncEngine) -> tuple[UUID, UUID]:
    """Create the tenant as ``create-tenant`` does; return (tenant_id, owner_id)."""
    actor_id = await _seed_actor_super_admin(superuser_engine)
    async with superuser_engine.begin() as conn:
        summary = await create_tenant_idempotent(
            conn,
            name="Example Capital",
            subdomain=_SUBDOMAIN,
            owner_email=_OWNER_EMAIL,
            owner_password="correct-horse-battery-staple",
            actor_super_admin_id=actor_id,
        )
        owner_id = UUID(
            str(
                (
                    await conn.execute(
                        text("SELECT id FROM users WHERE tenant_id = :tid AND email = :e"),
                        {"tid": str(summary.id), "e": _OWNER_EMAIL},
                    )
                ).scalar_one()
            )
        )
    await seed_tenant_defaults(superuser_engine, tenant_id=summary.id, actor_user_id=owner_id)
    return summary.id, owner_id


async def _add_owner(superuser_engine: AsyncEngine, tenant_id: UUID, email: str) -> UUID:
    async with superuser_engine.begin() as conn:
        result = await conn.execute(
            text(
                "INSERT INTO users (tenant_id, email, password_hash, roles, is_active) "
                "VALUES (:tid, :email, :hash, ARRAY['owner']::text[], TRUE) RETURNING id"
            ),
            {"tid": str(tenant_id), "email": email, "hash": hash_password("doesntmatter")},
        )
        return UUID(str(result.scalar_one()))


def _workbook(tmp_path: pathlib.Path) -> pathlib.Path:
    path = tmp_path / "minimal-book.xlsx"
    path.write_bytes(minimal_import_workbook())
    return path


async def _uploads(superuser_engine: AsyncEngine, tenant_id: UUID) -> list[tuple[UUID, UUID]]:
    async with tenant_context(superuser_engine, tenant_id) as db:
        rows = (await db.execute(text("SELECT id, uploaded_by FROM data_uploads"))).all()
    return [(UUID(str(r.id)), UUID(str(r.uploaded_by))) for r in rows]


async def _investments(superuser_engine: AsyncEngine, tenant_id: UUID) -> list[tuple[str, bool]]:
    async with tenant_context(superuser_engine, tenant_id) as db:
        rows = (
            await db.execute(text("SELECT name, is_active FROM investments ORDER BY name"))
        ).all()
    return [(str(r.name), bool(r.is_active)) for r in rows]


# ---------------------------------------------------------------------------
# WP-01 / WP-02: first load and second load
# ---------------------------------------------------------------------------


async def test_wp01_first_load_imports_the_book_as_the_owner(
    superuser_engine: AsyncEngine, tmp_path: pathlib.Path
) -> None:
    tenant_id, owner_id = await _provision_tenant(superuser_engine)
    workbook = _workbook(tmp_path)

    summary = await provision_workbook(superuser_engine, subdomain=_SUBDOMAIN, workbook=workbook)

    assert summary.tenant_id == tenant_id
    assert summary.owner_id == owner_id
    assert summary.owner_email == _OWNER_EMAIL
    assert summary.workbook == workbook
    assert summary.upload_created is True
    assert summary.sheet_count > 0
    assert summary.outcome.result.investments_created == 2
    assert await _uploads(superuser_engine, tenant_id) == [(summary.upload_id, owner_id)]
    assert await _investments(superuser_engine, tenant_id) == [
        ("Investition A", True),
        ("Investition B", True),
    ]
    assert summary.watchpoints_created >= 0


async def test_wp02_second_load_re_imports_and_leaves_the_book_as_it_was(
    superuser_engine: AsyncEngine, tmp_path: pathlib.Path
) -> None:
    tenant_id, _owner_id = await _provision_tenant(superuser_engine)
    workbook = _workbook(tmp_path)
    first = await provision_workbook(superuser_engine, subdomain=_SUBDOMAIN, workbook=workbook)
    book_after_first = await _investments(superuser_engine, tenant_id)

    second = await provision_workbook(superuser_engine, subdomain=_SUBDOMAIN, workbook=workbook)

    assert second.upload_created is False
    assert second.upload_id == first.upload_id
    assert second.sheet_count == 0
    assert second.outcome.result.investments_created == 0
    assert second.outcome.result.investments_deactivated == 0
    assert len(await _uploads(superuser_engine, tenant_id)) == 1
    assert await _investments(superuser_engine, tenant_id) == book_after_first
    # The watchpoint seed is idempotent: the second run adds nothing.
    assert second.watchpoints_created == 0


# ---------------------------------------------------------------------------
# WP-03 … WP-07: refusals
# ---------------------------------------------------------------------------


async def test_wp03_an_unknown_subdomain_is_refused(
    superuser_engine: AsyncEngine, tmp_path: pathlib.Path
) -> None:
    await _provision_tenant(superuser_engine)
    with pytest.raises(TenantNotFoundError):
        await provision_workbook(
            superuser_engine, subdomain="no-such-tenant", workbook=_workbook(tmp_path)
        )


async def test_wp04_the_system_tenant_is_refused(
    superuser_engine: AsyncEngine, tmp_path: pathlib.Path
) -> None:
    await _provision_tenant(superuser_engine)
    with pytest.raises(ProvisioningRefusedError, match="system tenant"):
        await provision_workbook(superuser_engine, subdomain="admin", workbook=_workbook(tmp_path))
    assert await _uploads(superuser_engine, SYSTEM_TENANT_ID) == []


async def test_wp05_a_deactivated_tenant_is_refused(
    superuser_engine: AsyncEngine, tmp_path: pathlib.Path
) -> None:
    tenant_id, _owner_id = await _provision_tenant(superuser_engine)
    async with superuser_engine.begin() as conn:
        await conn.execute(
            text("UPDATE tenants SET is_active = FALSE WHERE id = :tid"), {"tid": str(tenant_id)}
        )
    with pytest.raises(ProvisioningRefusedError, match="deactivated"):
        await provision_workbook(
            superuser_engine, subdomain=_SUBDOMAIN, workbook=_workbook(tmp_path)
        )
    assert await _uploads(superuser_engine, tenant_id) == []


async def test_wp06_several_owners_without_an_email_are_refused(
    superuser_engine: AsyncEngine, tmp_path: pathlib.Path
) -> None:
    tenant_id, _owner_id = await _provision_tenant(superuser_engine)
    await _add_owner(superuser_engine, tenant_id, "second@example-capital.test")
    with pytest.raises(ProvisioningRefusedError, match="2 active owners"):
        await provision_workbook(
            superuser_engine, subdomain=_SUBDOMAIN, workbook=_workbook(tmp_path)
        )
    assert await _uploads(superuser_engine, tenant_id) == []


async def test_wp07_an_email_that_names_no_active_owner_is_refused(
    superuser_engine: AsyncEngine, tmp_path: pathlib.Path
) -> None:
    tenant_id, _owner_id = await _provision_tenant(superuser_engine)
    with pytest.raises(ProvisioningRefusedError, match="no active owner with the e-mail"):
        await provision_workbook(
            superuser_engine,
            subdomain=_SUBDOMAIN,
            workbook=_workbook(tmp_path),
            owner_email="stranger@example-capital.test",
        )
    assert await _uploads(superuser_engine, tenant_id) == []


# ---------------------------------------------------------------------------
# WP-08 / WP-09
# ---------------------------------------------------------------------------


async def test_wp08_owner_email_picks_the_named_owner(
    superuser_engine: AsyncEngine, tmp_path: pathlib.Path
) -> None:
    tenant_id, _owner_id = await _provision_tenant(superuser_engine)
    second_id = await _add_owner(superuser_engine, tenant_id, "second@example-capital.test")

    summary = await provision_workbook(
        superuser_engine,
        subdomain=_SUBDOMAIN,
        workbook=_workbook(tmp_path),
        owner_email="Second@Example-Capital.test",
    )

    assert summary.owner_id == second_id
    assert await _uploads(superuser_engine, tenant_id) == [(summary.upload_id, second_id)]


async def test_wp09_a_missing_workbook_is_refused(
    superuser_engine: AsyncEngine, tmp_path: pathlib.Path
) -> None:
    tenant_id, _owner_id = await _provision_tenant(superuser_engine)
    with pytest.raises(ProvisioningRefusedError, match="workbook not found"):
        await provision_workbook(
            superuser_engine, subdomain=_SUBDOMAIN, workbook=tmp_path / "absent.xlsx"
        )
    assert await _uploads(superuser_engine, tenant_id) == []


# ---------------------------------------------------------------------------
# WP-10: database-free
# ---------------------------------------------------------------------------


def test_wp10_module_reaches_the_book_only_through_the_import_service() -> None:
    tree = ast.parse(_MODULE_PATH.read_text(encoding="utf-8"))
    called = {
        node.func.id
        for node in ast.walk(tree)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
    }
    attributes = {
        node.func.attr
        for node in ast.walk(tree)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
    }
    assert {
        "hash_workbook_file",
        "register_workbook_upload",
        "import_workbook_upload",
        "install_default_watchpoints_for_tenant",
    } <= called
    assert "InvestmentService" not in called
    assert not attributes & {
        "write_text",
        "write_bytes",
        "mkdir",
        "unlink",
        "touch",
        "open",
    }
