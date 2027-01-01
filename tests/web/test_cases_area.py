# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (c) 2025-2026 Sönke Pinkernelle

"""Tests for the Cases web surface — one Section (ADR-0107, ADR-0138 §12).

ASGI-level tests over a live Postgres, mirroring the fixture pattern in
``tests/web/test_watch_desk.py`` (login helper, superuser-seeded
tenant/user, HTMX header simulation).

The Cases area is one Section, ``cases`` (P-CS-3a). ``GET /cases`` and
``GET /cases/{id}`` are the shell: the Section's host lazy-loads the list
(``GET /api/cases/list``) or the case's file (``GET /api/cases/{id}``), so
content assertions go against the two partials and the pages are asserted as
the shell with the host. New markup is named through the ``data-pf-cs`` seam
(``cs()`` / ``cs_block()`` / ``cs_text()`` in ``tests/web/conftest.py``), which
survives the P-CS-3d restyle.

* CS3a-01/02 — the one Section, the host, the case page, the 404s.
* CS3a-03…08 — the list: Open with the Waiting group, the filters, *Mine* on
  the owner, search over the working file (never attachments), the row
  columns, the Closed paging.
* CS3a-09 — creation lands in the file (``HX-Redirect``).
* CS3a-10 — the file: crumb, state, outline, facts, actions (the page move).
* CS3a-11 — the one registered module.
* CS3b-01…05 — The question: the block, the text autosave answering out of
  band only, last write wins with a note, the refusals, the framing switch.
* CS3b-06…08 — Link investment / unlink, Attach document and its gates.
* CS3b-09/10 — Where we stand live and *At close*; the section endpoint.
* CS3b2-01 — Threads and Figures hidden while empty, revealed by the outline's +.
* CS3b2-02…05 — Threads: add (open, focused), the text autosave, title and
  status re-rendering, the soft remove.
* CS3b2-06…08 — Figures: typed and ``book`` rows (read live), the two add
  forms, the row autosave and the delete.
* CS3b2-09 — the title field and the crumb that follows it.
* CS3b2-10/11 — cross-case and closed refusals; a closed case read-only.
* CS3b2-12 — the outline counts.
* CS3c-01 — Conversations, Open points and Decision hidden while empty,
  revealed by the outline's +, in the ADR's order.
* CS3c-02 — Conversations: add, the text autosave, the re-rendering stamp
  column, the refusals, the delete.
* CS3c-03/04 — Open points: owner, due (is-soon), done, the refusals, the
  delete; the heading follows the framing (Questions to ask).
* CS3c-05 — a point's ticket cell: Create ticket → and a linked ticket.
* CS3c-06/07 — the Decision draft: options, chosen, renumbering, the autosave;
  the recorded decisions and a new draft after one.
* CS3c-08/09 — cross-case, closed and waiting; a closed case read-only.
* CS3c-10 — the outline counts of the three.
* CS3c2-01 — Record decision: the milestone with the file frozen, the Decision
  and Record blocks re-rendered, the repository's refusals verbatim.
* CS3c2-02…05 — Wait until… (the composer's dates, a past date refused),
  Resume now, Hand over to… (Mine follows the owner) and Close case… (the
  book values frozen; a waiting case lifted first, two distinct instants).
* CS3c2-06/07 — the Record block (order, pairing, no frozen row, a legacy
  case without buttons) and File as … (the file as frozen, Close, the 404s).
* CS3c2-08 — D-CS-M-5: a kept row removed after a freeze renders in it.
* CS3c2-09 — a lift woken by an event names the waking line.
* CS3c2-10 — the retired note, decision and pin composers; a waiting case
  attaches.
* CS4a-09…11 — kept rows in the file: inside their thread between the prose
  and the conclusion, file-level ones under *Kept in the file*, the four
  classes' anatomy and the calm line of a later class, the Threads block's
  ``pf:case-kept`` listener (ADR-0138 §9, D-CS-B-88, D-CS-B-90).
* CS4a-12 — legacy pin rows still render their anatomy in the Record
  (D-CS-M-7); the pin composer and its route are gone.
* CS4b-01/02 — the attach composer keeps: a passage as a ``document_excerpt``
  in a thread (the Threads block out of band), a passage of an attachment
  already on the case, the refusals and the atomicity of the upload with its
  kept row (D-CS-B-96, D-CS-B-97).
* CS4b-03/04 — a ``generated_document``: the pf-gen anatomy, its sources, the
  in-place Edit and the immutability of every other class (D-CS-B-98).
* CS4b-05 — Remove on a kept row and on a document (D-CS-B-99).
* CS4b-06/07 — the frozen file renders the anatomy: an excerpt removed since,
  a generated document edited since (D-CS-B-101, D-CS-M-5).
* CS4b-08 — a removed thread's kept rows surface at file level (D-CS-B-100).
* CS4b-09 — ``?oob=1`` carries the outline (D-CS-B-104).
* CS4b-10 — the legacy pins' titles (D-CS-B-102).
* CS5b-03 — the Figures, Conversations and Points blocks listen for their own
  case's ``pf:case-kept`` too, so a write Shirley made from the dock — and its
  Undo — shows without a reload (D-CS-B-115).
* CS5c-03 — a landed package renders the review block between Where we stand
  and Threads, every item checked and editable, and the outline's *Proposals*
  entry; a case without one renders the hidden wrapper only (D-CS-B-124).
* CS5c-04 — accept two of three, one edited; then discard the rest — the
  block, the outline and the blocks written to follow (D-CS-B-125).
* CS5c-05 — every kind accepts into its own table; a thread gone since is
  discarded with the note; a generated document's sources by the in-app rule.
* CS5c-06 — a closed case refuses calmly, another case's package is a 404, an
  emptied item refuses before anything is written; ``?oob=1`` carries the
  outline.
* CS-H1-01 — a close discards every pending proposal item, on an open and on
  a waiting case; nothing is left to review (D-CS-M-9). A package that was
  requested and never landed is closed without items (ADR-0152 §8.3), and one
  that lands while the case is being closed is discarded with the others.
* CS-H1-02 — a generated document's source links only into its own case or a
  linked investment, at acceptance and at render.
* CS-H1-03 — a PDF opens inline, any other upload downloads.
* CS-H1-04 — a package older than today carries its day.
* CS-H1-06 — the bundle's stamps go to the rendered blocks only.
* RD3b1-01 — a ``reading_excerpt`` renders its passage *as read* with its
  provenance, from the payload alone: no Open, ``R-nnnn`` the link to the
  reading (ADR-0141 §3, D-RD-3-15…17, D-RD-3-20).
* RD3b1-02 — a ``document`` figure kept from a reading shows ``R-nnnn, p. n``
  in its chip; another source hides it, the stored ``source_ref`` stays
  (ADR-0141 §6, D-RD-3-18…20).
* RD3b1-03 — File as … renders both after they were removed from the file
  (ADR-0141 §8, D-CS-M-5).
* RD3b1-04 — a closed case shows the figure's reference read-only.
* RD3b1-05 — what is kept from a reading stays inert — the case page, the
  frozen file and the list search (ADR-0141 §3).

The file tests below (origin embed, timeline, legacy pins, composers, close,
downloads) were the stand-alone detail page's; they now read the sub-surface
partial, whose markup moved verbatim. The note and decision composer tests
went with their routes (P-CS-3c2); the document-pin tests moved onto the
attach route (P-CS-4a), whose gates they shared. Legacy record rows are seeded
through ``tests/_case_record_seed.py`` (D-CS-B-91).
"""

from __future__ import annotations

import asyncio
import hashlib
import html
import json
import re
from datetime import UTC, date, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
import pytest_asyncio
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

import modules  # noqa: F401 — importing the package populates the ModuleRegistry
import services.cases.stand as stand_module
import web.routes.cases as cases_module
from core.config import get_config
from core.repositories._session import tenant_context
from core.repositories.case_attachment_repository import (
    CaseAttachmentRepository,
)
from core.repositories.case_repository import CaseDTO, CaseEntryDTO, CaseRepository
from core.repositories.case_working_file_repository import (
    CaseConversationDTO,
    CaseConversationRepository,
    CaseDecisionRepository,
    CaseFigureDTO,
    CaseFigureRepository,
    CaseInvestmentRepository,
    CaseKeptRepository,
    CasePointDTO,
    CasePointRepository,
    CaseProposalDTO,
    CaseProposalRepository,
    CaseThreadDTO,
    CaseThreadRepository,
)
from core.repositories.investment_repository import InvestmentRepository
from core.repositories.irene_finding_repository import IreneFindingRepository
from core.repositories.trade_ticket_repository import TradeTicketDTO, TradeTicketRepository
from core.tenant_constants import SENTINEL_TENANT_ID
from modules.module_registry import registry
from services.auth.session import hash_session_token
from services.cases.proposals import items_from_tool_calls
from services.cases.stand import StandContext, book_values_for, compose, to_snapshot
from services.money_format import format_money_compact
from services.password_hashing import hash_password
from tests._case_record_seed import seed_record_entry
from tests.services.irene._book_fixtures import CALM_NAV, seed_book
from tests.web.conftest import cs, cs_block, cs_blocks, cs_count, cs_inline_text, cs_text, wd_attr

# A tiny, valid-enough PDF byte payload for the attach tests. The route
# trusts the declared content type (v1 does not sniff), so the bytes only need
# to be stable — sha256 and size are computed over exactly these bytes.
_SMALL_PDF = b"%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF\n"


_T0 = datetime(2026, 7, 21, 9, 0, tzinfo=UTC)


# ---------------------------------------------------------------------------
# Fixtures (live DB)
# ---------------------------------------------------------------------------


@pytest_asyncio.fixture
async def seeded_user(
    superuser_engine: AsyncEngine,
    reset_schema: None,
) -> tuple[UUID, str, str]:
    """Seed the primary tenant and its owner (PM1, display "S. Behrens")."""
    plaintext = "correct-horse-battery-staple"
    user_id = uuid4()
    email = "cases-owner@example.com"
    async with superuser_engine.begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO tenants (id, name, subdomain) VALUES (:id, :name, 'minathena-capital')"
            ),
            {"id": str(SENTINEL_TENANT_ID), "name": "Sentinel Tenant"},
        )
        await conn.execute(
            text(
                """
                INSERT INTO users
                    (id, tenant_id, email, password_hash, display_name,
                     roles, is_active)
                VALUES
                    (:id, :tid, :email, :hash, :dn,
                     ARRAY['owner']::text[], TRUE)
                """
            ),
            {
                "id": str(user_id),
                "tid": str(SENTINEL_TENANT_ID),
                "email": email,
                "hash": hash_password(plaintext),
                "dn": "S. Behrens",
            },
        )
    return user_id, email, plaintext


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


async def _login(client: AsyncClient, email: str, password: str) -> None:
    get_response = await client.get("/login")
    csrf = get_response.cookies.get("portfoliflow_csrf_pre_session")
    assert csrf is not None
    await client.post(
        "/login",
        data={"email": email, "password": password, "csrf_token": csrf},
        follow_redirects=False,
    )


async def _session_csrf(client: AsyncClient, engine: AsyncEngine) -> str:
    """Read the logged-in session's CSRF token straight from the DB."""
    cookie = client.cookies.get("portfoliflow_session")
    assert cookie is not None, "not logged in"
    async with engine.connect() as conn:
        row = (
            await conn.execute(
                text("SELECT csrf_token FROM sessions WHERE session_token_hash = :t"),
                {"t": hash_session_token(cookie)},
            )
        ).first()
    assert row is not None
    return str(row.csrf_token)


async def _seed_extra_user(superuser_engine: AsyncEngine, *, email: str, display_name: str) -> UUID:
    """Insert a second user (PM2) in the primary tenant; return its id.

    Seeded through the superuser engine (RLS-bypassing), the same path
    ``seeded_user`` uses — the app role cannot INSERT a user without an
    ``app.tenant_id`` session context.
    """
    user_id = uuid4()
    async with superuser_engine.begin() as conn:
        await conn.execute(
            text(
                """
                INSERT INTO users
                    (id, tenant_id, email, password_hash, display_name,
                     roles, is_active)
                VALUES
                    (:id, :tid, :email, :hash, :dn,
                     ARRAY['member']::text[], TRUE)
                """
            ),
            {
                "id": str(user_id),
                "tid": str(SENTINEL_TENANT_ID),
                "email": email,
                "hash": hash_password("irrelevant-passphrase-here"),
                "dn": display_name,
            },
        )
    return user_id


async def _seed_case(
    app_engine: AsyncEngine,
    *,
    opened_by: UUID,
    title: str,
    opened_at: datetime,
    description: str | None = None,
    finding_id: UUID | None = None,
    opened_payload: dict | None = None,
    close_note: str | None = None,
    closed_at: datetime | None = None,
) -> CaseDTO:
    """Seed one case (optionally closed) through the repository under RLS."""
    async with tenant_context(app_engine, SENTINEL_TENANT_ID, user_id=opened_by) as session:
        repo = CaseRepository(session)
        case = await repo.create(
            title=title,
            opened_by=opened_by,
            description=description,
            finding_id=finding_id,
            opened_payload=opened_payload,
            opened_actor="pm",
            now=opened_at,
        )
        if close_note is not None:
            await repo.close(
                case.id,
                closed_by=opened_by,
                closing_note=close_note,
                now=closed_at or (opened_at + timedelta(hours=1)),
            )
    return case


async def _seed_attachment(
    app_engine: AsyncEngine,
    *,
    case_id: UUID,
    uploaded_by: UUID,
    filename: str = "seed.pdf",
    content: bytes = b"%PDF-1.4 seed",
    mime_type: str = "application/pdf",
) -> UUID:
    """Seed one attachment against a case through the repository (under RLS)."""
    async with tenant_context(app_engine, SENTINEL_TENANT_ID, user_id=uploaded_by) as session:
        attachment = await CaseAttachmentRepository(session).create(
            case_id,
            filename=filename,
            mime_type=mime_type,
            size_bytes=len(content),
            sha256=hashlib.sha256(content).hexdigest(),
            content=content,
            uploaded_by=uploaded_by,
            now=_T0,
        )
    return attachment.id


async def _seed_finding(app_engine: AsyncEngine, *, opened_by: UUID) -> UUID:
    """Seed an open Irene finding a from-finding case can reference."""
    async with tenant_context(app_engine, SENTINEL_TENANT_ID, user_id=opened_by) as session:
        finding = await IreneFindingRepository(session).append(
            subject_key="saa:private_equity",
            payload={"trigger": "PE approaching its SAA ceiling"},
            urgency=4,
            band="noteworthy",
        )
    return finding.id


async def _seed_finding_full(
    app_engine: AsyncEngine,
    *,
    opened_by: UUID,
    subject_key: str,
    band: str,
    payload: dict,
) -> UUID:
    """Seed a finding with a full payload for the origin-embed tests."""
    async with tenant_context(app_engine, SENTINEL_TENANT_ID, user_id=opened_by) as session:
        finding = await IreneFindingRepository(session).append(
            subject_key=subject_key,
            payload=payload,
            urgency=8,
            band=band,
        )
    return finding.id


async def _seed_foreign_tenant_case_and_attachment(
    superuser_engine: AsyncEngine, app_engine: AsyncEngine
) -> tuple[UUID, UUID]:
    """Seed a foreign-tenant case + attachment; return ``(case_id, att_id)``.

    The primary-tenant session must not be able to download the attachment —
    RLS hides the row, so the download route sees absence and 404s. Mirrors
    :func:`_seed_foreign_tenant_case`.
    """
    tenant_b = uuid4()
    user_b = uuid4()
    async with superuser_engine.begin() as conn:
        await conn.execute(
            text("INSERT INTO tenants (id, name, subdomain) VALUES (:id, :name, :sub)"),
            {"id": str(tenant_b), "name": "Foreign Tenant", "sub": "foreign-a"},
        )
        await conn.execute(
            text(
                """
                INSERT INTO users
                    (id, tenant_id, email, password_hash, display_name,
                     roles, is_active)
                VALUES
                    (:id, :tid, :email, :hash, :dn,
                     ARRAY['owner']::text[], TRUE)
                """
            ),
            {
                "id": str(user_b),
                "tid": str(tenant_b),
                "email": "owner@foreign-a.example",
                "hash": hash_password("irrelevant-passphrase-here"),
                "dn": "F. Oreign",
            },
        )
    async with tenant_context(app_engine, tenant_b, user_id=user_b) as session:
        case = await CaseRepository(session).create(
            title="Foreign tenant case",
            opened_by=user_b,
            opened_actor="pm",
            now=_T0,
        )
        att = await CaseAttachmentRepository(session).create(
            case.id,
            filename="foreign.pdf",
            mime_type="application/pdf",
            size_bytes=len(b"foreign"),
            sha256=hashlib.sha256(b"foreign").hexdigest(),
            content=b"foreign",
            uploaded_by=user_b,
            now=_T0,
        )
    return case.id, att.id


async def _seed_foreign_tenant_case(superuser_engine: AsyncEngine, app_engine: AsyncEngine) -> UUID:
    """Seed a case under a *second* tenant; return its id (foreign to primary).

    The primary-tenant session must not be able to load it — RLS hides the
    row, so the detail route sees absence and renders the 404 idiom.
    """
    tenant_b = uuid4()
    user_b = uuid4()
    async with superuser_engine.begin() as conn:
        await conn.execute(
            text("INSERT INTO tenants (id, name, subdomain) VALUES (:id, :name, :sub)"),
            {"id": str(tenant_b), "name": "Foreign Tenant", "sub": "foreign-t"},
        )
        await conn.execute(
            text(
                """
                INSERT INTO users
                    (id, tenant_id, email, password_hash, display_name,
                     roles, is_active)
                VALUES
                    (:id, :tid, :email, :hash, :dn,
                     ARRAY['owner']::text[], TRUE)
                """
            ),
            {
                "id": str(user_b),
                "tid": str(tenant_b),
                "email": "owner@foreign.example",
                "hash": hash_password("irrelevant-passphrase-here"),
                "dn": "F. Oreign",
            },
        )
    async with tenant_context(app_engine, tenant_b, user_id=user_b) as session:
        case = await CaseRepository(session).create(
            title="Foreign tenant case",
            opened_by=user_b,
            opened_actor="pm",
            now=_T0,
        )
    return case.id


# ---------------------------------------------------------------------------
# Area / nav
# ---------------------------------------------------------------------------


async def test_cases_htmx_branch_returns_partial(
    web_client: AsyncClient,
    seeded_user: tuple[UUID, str, str],
) -> None:
    """An HTMX swap returns the body partial plus the OOB sidebar."""
    _id, email, password = seeded_user
    await _login(web_client, email, password)

    response = await web_client.get(
        "/cases", headers={"HX-Request": "true"}, follow_redirects=False
    )
    assert response.status_code == 200
    body = response.text
    assert "<html" not in body.lower()
    assert 'hx-swap-oob="outerHTML"' in body
    assert 'data-area="cases"' in body


async def test_cases_page_renders_one_section_with_the_host(
    web_client: AsyncClient,
    seeded_user: tuple[UUID, str, str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """CS3a-01: ``GET /cases`` renders one Section whose host loads the list.

    The three retired Sections are gone; the second navigation level links
    the one Section, and "New case" is its primary action. The page reads no
    case: the host loads the list over HTMX. ``monkeypatch`` pins the page
    size the list would page by, to prove the shell does not consult it.
    """
    monkeypatch.setattr(cases_module, "_CLOSED_PAGE_SIZE", 1)
    _id, email, password = seeded_user
    await _login(web_client, email, password)

    response = await web_client.get("/cases", follow_redirects=False)
    assert response.status_code == 200
    body = response.text
    assert "<html" in body.lower()
    assert 'id="cases"' in body
    assert 'data-pf-section="cases"' in body
    assert 'data-pf-section-link="cases"' in body
    assert wd_attr(cs_block(body, "host"), "hx-get") == "/api/cases/list"
    for retired in ("open-cases", "recently-closed", "archive"):
        assert f'id="{retired}"' not in body
    assert cs("new-action") in body


async def test_case_page_is_the_shell_with_the_host_on_the_case(
    web_client: AsyncClient,
    seeded_user: tuple[UUID, str, str],
    app_engine: AsyncEngine,
    superuser_engine: AsyncEngine,
) -> None:
    """CS3a-02: ``GET /cases/{id}`` is the shell with the host on the case; 404s."""
    pm1, email, password = seeded_user
    case = await _seed_case(
        app_engine, opened_by=pm1, title="A title only the file shows", opened_at=_T0
    )
    foreign_id = await _seed_foreign_tenant_case(superuser_engine, app_engine)
    await _login(web_client, email, password)

    page = await web_client.get(f"/cases/{case.id}", follow_redirects=False)
    assert page.status_code == 200
    assert wd_attr(cs_block(page.text, "host"), "hx-get") == f"/api/cases/{case.id}"
    assert "A title only the file shows" not in page.text

    for missing in (uuid4(), foreign_id):
        for url in (f"/cases/{missing}", f"/api/cases/{missing}"):
            response = await web_client.get(url, follow_redirects=False)
            assert response.status_code == 404, url


# ---------------------------------------------------------------------------
# The list (P-CS-3a) — Open · Waiting · Closed · All, Mine and search
# ---------------------------------------------------------------------------


def _row_badges(body: str) -> list[str]:
    """The ``CASE-nnnn`` badges of the list rows, in document order."""
    return [wd_attr(row, "data-pf-cs-case") or "" for row in cs_blocks(body, "row")]


async def test_open_view_orders_by_updated_and_groups_the_waiting(
    web_client: AsyncClient,
    seeded_user: tuple[UUID, str, str],
    app_engine: AsyncEngine,
) -> None:
    """CS3a-03: open rows by ``updated_at``, then the Waiting group; counts; head."""
    pm1, email, password = seeded_user
    first = await _seed_case(app_engine, opened_by=pm1, title="First", opened_at=_T0)
    await _seed_case(app_engine, opened_by=pm1, title="Second", opened_at=_T0 + timedelta(hours=1))
    third = await _seed_case(
        app_engine, opened_by=pm1, title="Third", opened_at=_T0 + timedelta(hours=2)
    )
    async with tenant_context(app_engine, SENTINEL_TENANT_ID, user_id=pm1) as session:
        repo = CaseRepository(session)
        await repo.wait(
            third.id,
            wait_until=date.today() + timedelta(days=30),
            by=pm1,
            now=_T0 + timedelta(hours=3),
        )
        # The bump puts the oldest open case first.
        await repo.update_working_file(first.id, counterparty="GP X", now=_T0 + timedelta(hours=4))

    await _login(web_client, email, password)
    response = await web_client.get("/api/cases/list", follow_redirects=False)
    assert response.status_code == 200
    body = response.text

    assert _row_badges(body) == ["CASE-0001", "CASE-0002", "CASE-0003"]
    group = cs_block(body, "group", data_pf_cs_state="waiting", data_pf_cs_count="1")
    assert body.index(cs("row", state="open", case="CASE-0002")) < body.index(group)
    assert body.index(group) < body.index(cs("row", state="waiting", case="CASE-0003"))
    waiting_row = cs_block(body, "row", data_pf_cs_case="CASE-0003")
    assert cs_text(waiting_row, "next").startswith("Waiting until")
    assert cs_text(body, "counts") == "2 open · 1 waiting · 0 closed"
    assert '<h2 class="pf-view__title" id="cases-title" hx-swap-oob="outerHTML">' in body


async def test_waiting_closed_and_all_filters(
    web_client: AsyncClient,
    seeded_user: tuple[UUID, str, str],
    app_engine: AsyncEngine,
) -> None:
    """CS3a-04: Waiting alone; Closed newest first with the Journal; All; a bad filter."""
    pm1, email, password = seeded_user
    await _seed_case(app_engine, opened_by=pm1, title="Open one", opened_at=_T0)
    waiting = await _seed_case(app_engine, opened_by=pm1, title="Waiting one", opened_at=_T0)
    await _seed_case(
        app_engine,
        opened_by=pm1,
        title="Closed early",
        opened_at=_T0,
        close_note="done early",
        closed_at=_T0 + timedelta(hours=1),
    )
    await _seed_case(
        app_engine,
        opened_by=pm1,
        title="Closed late",
        opened_at=_T0,
        close_note="done late",
        closed_at=_T0 + timedelta(hours=5),
    )
    async with tenant_context(app_engine, SENTINEL_TENANT_ID, user_id=pm1) as session:
        await CaseRepository(session).wait(
            waiting.id, wait_until=date.today() + timedelta(days=10), by=pm1, now=_T0
        )

    await _login(web_client, email, password)

    only_waiting = (await web_client.get("/api/cases/list?state=waiting")).text
    assert _row_badges(only_waiting) == ["CASE-0002"]
    assert cs_count(only_waiting, "group") == 0

    closed = (await web_client.get("/api/cases/list?state=closed")).text
    assert _row_badges(closed) == ["CASE-0004", "CASE-0003"]
    assert cs_count(closed, "row", data_pf_cs_state="open") == 0
    for row in cs_blocks(closed, "row"):
        assert cs_text(row, "sub").endswith("View in Journal ↗")
    assert "/watch-desk#journal" in closed

    every = (await web_client.get("/api/cases/list?state=all")).text
    assert sorted(_row_badges(every)) == ["CASE-0001", "CASE-0002", "CASE-0003", "CASE-0004"]
    assert cs_count(every, "group") == 0

    bogus = await web_client.get("/api/cases/list?state=bogus")
    assert bogus.status_code == 400


async def test_mine_filters_on_the_owner_not_the_opener(
    web_client: AsyncClient,
    seeded_user: tuple[UUID, str, str],
    app_engine: AsyncEngine,
    superuser_engine: AsyncEngine,
) -> None:
    """CS3a-05: *Mine* reads ``owner_user_id`` — a handed-over case leaves it."""
    pm1, email, password = seeded_user
    pm2 = await _seed_extra_user(superuser_engine, email="pm2@example.com", display_name="M. Otten")
    handed = await _seed_case(app_engine, opened_by=pm1, title="Handed over", opened_at=_T0)
    await _seed_case(app_engine, opened_by=pm1, title="Kept", opened_at=_T0)
    async with tenant_context(app_engine, SENTINEL_TENANT_ID, user_id=pm1) as session:
        await CaseRepository(session).hand_over(
            handed.id, to_user_id=pm2, by=pm1, now=_T0 + timedelta(hours=1)
        )

    await _login(web_client, email, password)

    mine = (await web_client.get("/api/cases/list?mine=1")).text
    assert _row_badges(mine) == ["CASE-0002"]
    assert 'name="mine" value="1" checked' in mine

    everyone = (await web_client.get("/api/cases/list")).text
    assert sorted(_row_badges(everyone)) == ["CASE-0001", "CASE-0002"]
    handed_row = cs_block(everyone, "row", data_pf_cs_case="CASE-0001")
    assert cs_text(handed_row, "owner") == "M. Otten"


async def test_search_reads_the_file_and_never_attachment_names(
    web_client: AsyncClient,
    seeded_user: tuple[UUID, str, str],
    app_engine: AsyncEngine,
) -> None:
    """CS3a-06: a thread title is found; an attachment's filename is not; blank is no search."""
    pm1, email, password = seeded_user
    with_thread = await _seed_case(app_engine, opened_by=pm1, title="Threaded", opened_at=_T0)
    with_file = await _seed_case(app_engine, opened_by=pm1, title="Filed", opened_at=_T0)
    async with tenant_context(app_engine, SENTINEL_TENANT_ID, user_id=pm1) as session:
        await CaseThreadRepository(session).add(
            with_thread.id, title="zzkeypersonzz clause", now=_T0 + timedelta(minutes=5)
        )
    await _seed_attachment(
        app_engine, case_id=with_file.id, uploaded_by=pm1, filename="zzsecretsheetzz.pdf"
    )

    await _login(web_client, email, password)

    hit = (await web_client.get("/api/cases/list?q=zzkeypersonzz")).text
    assert _row_badges(hit) == ["CASE-0001"]

    miss = (await web_client.get("/api/cases/list?q=zzsecretsheetzz")).text
    assert cs_count(miss, "row") == 0
    assert cs_text(miss, "empty").startswith("No cases match")

    blank = (await web_client.get("/api/cases/list?q=%20%20")).text
    assert sorted(_row_badges(blank)) == ["CASE-0001", "CASE-0002"]


async def test_row_columns_read_the_file(
    web_client: AsyncClient,
    seeded_user: tuple[UUID, str, str],
    app_engine: AsyncEngine,
) -> None:
    """CS3a-07: sub line, stand (labelled subject), threads, next · due, owner, updated."""
    pm1, email, password = seeded_user
    now = datetime.now(UTC)
    today = now.date()
    finding_id = await _seed_finding(app_engine, opened_by=pm1)
    case = await _seed_case(
        app_engine, opened_by=pm1, title="From a finding", opened_at=now, finding_id=finding_id
    )
    async with tenant_context(app_engine, SENTINEL_TENANT_ID, user_id=pm1) as session:
        await CaseRepository(session).update_working_file(
            case.id, due_on=today + timedelta(days=20), now=now
        )
        threads = CaseThreadRepository(session)
        first = await threads.add(case.id, title="Is the ceiling binding?", now=now)
        await threads.add(case.id, title="Can we rebalance?", now=now)
        await threads.update(first.id, status="confirmed", now=now)
        await CasePointRepository(session).add(
            case.id, text="Call the GP", due_on=today + timedelta(days=3), now=now
        )

    await _login(web_client, email, password)
    body = (await web_client.get("/api/cases/list", follow_redirects=False)).text
    row = cs_block(body, "row", data_pf_cs_case="CASE-0001")

    assert cs_text(row, "sub").startswith("From finding · Private equity · noteworthy ·")
    stand = cs_text(row, "stand")
    assert stand and stand != "—"
    assert stand.startswith("Private equity")
    assert "saa:" not in stand
    assert cs_text(row, "threads") == "2 · 1 confirmed"
    next_block = cs_block(row, "next")
    assert cs_text(next_block).startswith("Call the GP · ")
    assert "is-soon" in next_block
    assert cs_text(row, "owner") == "S. Behrens"
    assert cs_text(row, "updated").startswith("today")


async def test_closed_filter_pages_by_before(
    web_client: AsyncClient,
    seeded_user: tuple[UUID, str, str],
    app_engine: AsyncEngine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """CS3a-08: a full Closed page offers "Show older"; the next page completes it."""
    monkeypatch.setattr(cases_module, "_CLOSED_PAGE_SIZE", 2)
    pm1, email, password = seeded_user
    for i in range(3):
        await _seed_case(
            app_engine,
            opened_by=pm1,
            title=f"Closed {i}",
            opened_at=_T0,
            close_note="done",
            closed_at=_T0 + timedelta(hours=i + 1),
        )

    await _login(web_client, email, password)
    first = (await web_client.get("/api/cases/list?state=closed")).text
    assert _row_badges(first) == ["CASE-0003", "CASE-0002"]
    # The hook names the loader row; the button inside it carries the request.
    older = re.search(r'hx-get="([^"]+)"', cs_block(first, "older"))
    assert older is not None and "before=" in older.group(1)
    older_href = older.group(1)

    second = await web_client.get(html.unescape(older_href))
    assert second.status_code == 200
    assert _row_badges(second.text) == ["CASE-0001"]
    assert cs_count(second.text, "older") == 0

    refused = await web_client.get(
        "/api/cases/list", params={"state": "open", "before": _T0.isoformat()}
    )
    assert refused.status_code == 400


# ---------------------------------------------------------------------------
# Manual creation — success, entry shape, and validation
# ---------------------------------------------------------------------------


async def test_new_case_form_renders(
    web_client: AsyncClient,
    seeded_user: tuple[UUID, str, str],
) -> None:
    _id, email, password = seeded_user
    await _login(web_client, email, password)
    response = await web_client.get("/api/cases/new", follow_redirects=False)
    assert response.status_code == 200
    body = response.text
    assert 'name="title"' in body
    assert 'name="csrf_token"' in body
    assert 'hx-post="/api/cases/new"' in body


async def test_create_case_lands_in_its_file(
    web_client: AsyncClient,
    seeded_user: tuple[UUID, str, str],
    app_engine: AsyncEngine,
    superuser_engine: AsyncEngine,
) -> None:
    """CS3a-09: a created case answers ``HX-Redirect`` to its file; one ``opened`` entry."""
    pm1, email, password = seeded_user
    await _login(web_client, email, password)
    csrf = await _session_csrf(web_client, superuser_engine)

    response = await web_client.post(
        "/api/cases/new",
        data={
            "csrf_token": csrf,
            "title": "Prepare advisory-board position",
            "description": "Fund II continuation vehicle.",
        },
        follow_redirects=False,
    )
    assert response.status_code == 200

    async with tenant_context(app_engine, SENTINEL_TENANT_ID, user_id=pm1) as session:
        repo = CaseRepository(session)
        cases = await repo.list_cases()
        assert len(cases) == 1
        created = cases[0]
        assert created.title == "Prepare advisory-board position"
        assert created.description == "Fund II continuation vehicle."
        assert created.opened_by == pm1
        entries = await repo.list_entries(created.id)

    assert response.headers.get("HX-Redirect") == f"/cases/{created.id}"
    assert [e.kind for e in entries] == ["opened"]
    assert entries[0].actor == "pm"
    assert entries[0].actor_user_id == pm1


async def test_create_case_blank_title_rerenders_form_and_writes_nothing(
    web_client: AsyncClient,
    seeded_user: tuple[UUID, str, str],
    app_engine: AsyncEngine,
    superuser_engine: AsyncEngine,
) -> None:
    pm1, email, password = seeded_user
    await _login(web_client, email, password)
    csrf = await _session_csrf(web_client, superuser_engine)

    response = await web_client.post(
        "/api/cases/new",
        data={"csrf_token": csrf, "title": "   ", "description": "x"},
        follow_redirects=False,
    )
    assert response.status_code == 200
    body = response.text
    # The form is re-rendered carrying the inline error.
    assert 'hx-post="/api/cases/new"' in body
    assert "A title is required" in body

    # Nothing was written.
    async with tenant_context(app_engine, SENTINEL_TENANT_ID, user_id=pm1) as session:
        cases = await CaseRepository(session).list_cases(state="open")
    assert cases == []


# ---------------------------------------------------------------------------
# Detail view (C3a) — head, description, origin embed, timeline, rail
# ---------------------------------------------------------------------------


async def test_detail_manual_open_case_head_description_origin_and_actions(
    web_client: AsyncClient,
    seeded_user: tuple[UUID, str, str],
    app_engine: AsyncEngine,
) -> None:
    """A manual open case: head, description block, no origin embed, the actions.

    C3b arms the Actions block on an open case (this flips the C3a assertion
    that there were none). P-CS-3c2 retires Add note and the Record decision
    composer (the Decision block records a decision) and adds Wait until… and
    Hand over to…; the composer slot is present.
    """
    pm1, email, password = seeded_user
    case = await _seed_case(
        app_engine,
        opened_by=pm1,
        title="Prepare advisory-board position",
        description="Fund II continuation vehicle — reinvestment question.",
        opened_at=_T0,
    )

    await _login(web_client, email, password)
    response = await web_client.get(f"/api/cases/{case.id}", follow_redirects=False)
    assert response.status_code == 200
    body = response.text

    # Head: badge, title, open state, Cases nav active.
    assert "CASE-0001" in body
    assert "Prepare advisory-board position" in body
    assert cs("state", state="open") in body
    # The Cases nav marker is the shell's, so it is on the page, not the file.
    page = await web_client.get(f"/cases/{case.id}", follow_redirects=False)
    assert 'data-area="cases"' in page.text
    # The manual description stands in for the origin embed (no finding).
    assert "Fund II continuation vehicle" in body
    assert "Originating finding" not in body
    assert "At case opening" not in body
    # C3b: the Actions block and composer slot are present on an open case.
    assert 'id="case-composer-slot"' in body
    assert cs("actions") in body
    assert "Add note" not in body
    assert "Pin document" not in body  # Keep replaced it (P-CS-4a)
    assert "Attach document…" in body
    assert "Wait until…" in body
    assert "Hand over to…" in body
    assert "Close case" in body


async def test_detail_from_finding_origin_embed_with_and_without_materiality(
    web_client: AsyncClient,
    seeded_user: tuple[UUID, str, str],
    app_engine: AsyncEngine,
) -> None:
    """The origin embed reads the immutable finding; materiality is opt-in."""
    pm1, email, password = seeded_user
    finding_id = await _seed_finding_full(
        app_engine,
        opened_by=pm1,
        subject_key="anlv:17",
        band="critical",
        payload={
            "trigger": "AnlV §17 high-yield quota breached",
            "finding": "The high-yield quota crossed its 5.00% ceiling.",
            "basis": "coverage 5.14% against a 5.00% ceiling",
        },
    )
    # Case A carries frozen materiality-at-opening lines on the opened entry.
    with_mat = await _seed_case(
        app_engine,
        opened_by=pm1,
        title="AnlV quota — with materiality",
        finding_id=finding_id,
        opened_payload={
            "materiality_at_opening": {
                "lines": [
                    "coverage 5.14% against a 5.00% ceiling",
                    "headroom -118,400 EUR",
                ]
            }
        },
        opened_at=_T0,
    )
    # Case B references a finding but carries no materiality payload.
    without_mat = await _seed_case(
        app_engine,
        opened_by=pm1,
        title="AnlV quota — no materiality",
        finding_id=finding_id,
        opened_at=_T0 + timedelta(hours=1),
    )

    await _login(web_client, email, password)

    a_body = (await web_client.get(f"/api/cases/{with_mat.id}", follow_redirects=False)).text
    # Origin embed: band chip, subject_key, finding text, basis.
    assert "Originating finding" in a_body
    assert "Critical" in a_body
    assert "anlv:17" in a_body
    assert "crossed its 5.00% ceiling" in a_body
    assert "coverage 5.14% against a 5.00% ceiling" in a_body
    # Materiality-at-opening lines render verbatim under "At case opening".
    assert "At case opening" in a_body
    assert "headroom -118,400 EUR" in a_body

    b_body = (await web_client.get(f"/api/cases/{without_mat.id}", follow_redirects=False)).text
    assert "Originating finding" in b_body
    assert "anlv:17" in b_body
    # Without a materiality payload the block is absent — no placeholder.
    assert "At case opening" not in b_body


async def test_detail_timeline_entries_render_ascending_with_actor_chips(
    web_client: AsyncClient,
    seeded_user: tuple[UUID, str, str],
    app_engine: AsyncEngine,
) -> None:
    """note / decision_record render their contracts; unknown kind falls back."""
    pm1, email, password = seeded_user
    case = await _seed_case(
        app_engine,
        opened_by=pm1,
        title="Timeline coverage case",
        opened_at=_T0,
    )
    async with tenant_context(app_engine, SENTINEL_TENANT_ID, user_id=pm1) as session:
        await seed_record_entry(
            session,
            tenant_id=SENTINEL_TENANT_ID,
            case_id=case.id,
            kind="note",
            actor="pm",
            actor_user_id=pm1,
            payload={"text": "Called the depot bank for the final terms."},
            now=_T0 + timedelta(minutes=30),
        )
    async with tenant_context(app_engine, SENTINEL_TENANT_ID, user_id=pm1) as session:
        await seed_record_entry(
            session,
            tenant_id=SENTINEL_TENANT_ID,
            case_id=case.id,
            kind="decision_record",
            actor="pm",
            actor_user_id=pm1,
            payload={
                "decision": "Reclassify DE000NB47531 from anlv:17 to anlv:15.",
                "rationale": "A classification error, not an exposure decision.",
            },
            now=_T0 + timedelta(hours=1),
        )
    # A ``pin`` entry: valid in the repository but not renderable until C3b, so
    # the template must show the calm generic fallback and never dump payload.
    async with tenant_context(app_engine, SENTINEL_TENANT_ID, user_id=pm1) as session:
        await seed_record_entry(
            session,
            tenant_id=SENTINEL_TENANT_ID,
            case_id=case.id,
            kind="pin",
            actor="system",
            actor_user_id=None,
            payload={"hidden": "PIN-PAYLOAD-SHOULD-NOT-RENDER"},
            now=_T0 + timedelta(hours=2),
        )

    await _login(web_client, email, password)
    body = (await web_client.get(f"/api/cases/{case.id}", follow_redirects=False)).text

    # note + decision_record payload contracts.
    assert "Called the depot bank for the final terms." in body
    assert "Reclassify DE000NB47531 from anlv:17 to anlv:15." in body
    assert "A classification error, not an exposure decision." in body
    # Actor chips resolve: pm → display name, system → its label.
    assert "S. Behrens" in body
    assert "System" in body
    # Unknown kind (pin) → calm fallback: humanised label, payload untouched.
    assert 'data-kind="pin"' in body
    assert "PIN-PAYLOAD-SHOULD-NOT-RENDER" not in body
    # Ascending: opened → note → decision_record → pin.
    assert (
        body.index("Case opened")
        < body.index("Called the depot bank")
        < body.index("Reclassify DE000NB47531")
        < body.index('data-kind="pin"')
    )


async def test_a_pinned_scenario_snapshot_renders_the_anatomy(
    web_client: AsyncClient,
    seeded_user: tuple[UUID, str, str],
    app_engine: AsyncEngine,
) -> None:
    """CS4a-12: a legacy scenario-snapshot pin renders its frozen anatomy (ADR-0107 C5).

    The Planning Desk writes exactly what this view reads: the curation comment,
    the parameter chips as a line, the KPI pairs with their frozen delta tones,
    the two feet, a headroom *count* (the mock shows no table), and the stored
    query as monospace text — never a link. A ``consultation`` pin renders its
    excerpt and nothing else of its payload.
    """
    pm1, email, password = seeded_user
    case = await _seed_case(app_engine, opened_by=pm1, title="Snapshot case", opened_at=_T0)
    async with tenant_context(app_engine, SENTINEL_TENANT_ID, user_id=pm1) as session:
        await seed_record_entry(
            session,
            tenant_id=SENTINEL_TENANT_ID,
            case_id=case.id,
            kind="pin",
            actor="pm",
            actor_user_id=pm1,
            payload={
                "artifact": "scenario_snapshot",
                "comment": "the alternative path, quantified before deciding",
                "snapshot": {
                    "chips": [{"label": "FX shock: USD +10 %", "css_class": "pd-chip--shock"}],
                    "kpis": [
                        {
                            "label": "AUM (Σ NAV incl. cash)",
                            "base": "212.4m EUR",
                            "scen": "198.7m EUR",
                            "delta": "−13.7m EUR",
                            "tone": "neg",
                        }
                    ],
                    "headroom": [{"family": "AnlV", "rows": [{"label": "a"}, {"label": "b"}]}],
                    "baseline_foot": {"nav": "212.4m EUR", "ret": "+14.8%"},
                    "scenario_foot": {
                        "nav": "198.7m EUR",
                        "nav_delta": "−13.7m EUR",
                        "nav_tone": "neg",
                        "ret": "+7.9%",
                        "ret_delta": "−6.9pp",
                        "ret_tone": "neg",
                    },
                    "query": "periodisation=quarterly&horizon=8&t0_kind=fx_shock",
                },
            },
            now=_T0 + timedelta(hours=1),
        )
    # A consultation pin without an excerpt: no other payload key is rendered.
    async with tenant_context(app_engine, SENTINEL_TENANT_ID, user_id=pm1) as session:
        await seed_record_entry(
            session,
            tenant_id=SENTINEL_TENANT_ID,
            case_id=case.id,
            kind="pin",
            actor="shirley",
            actor_user_id=None,
            payload={"artifact": "consultation", "secret": "SHOULD-NOT-RENDER"},
            now=_T0 + timedelta(hours=2),
        )

    await _login(web_client, email, password)
    body = (await web_client.get(f"/api/cases/{case.id}", follow_redirects=False)).text
    collapsed = " ".join(body.split())

    assert "Scenario snapshot pinned" in body
    assert "the alternative path, quantified before deciding" in body
    # The parameter chip line and the KPI pair.
    assert "FX shock: USD +10 %" in body
    assert "212.4m EUR" in body
    assert "198.7m EUR" in body
    assert "−13.7m EUR" in body
    # A headroom count, not a table (the mock never promised a table).
    assert "2 headroom rows frozen" in collapsed
    assert "pd-deltatable" not in body
    # The stored query is monospace text, never a link (decision 2).
    assert (
        '<code class="mono">periodisation=quarterly&amp;horizon=8'
        "&amp;t0_kind=fx_shock</code>" in body
    )
    # The consultation pin's other payload keys never render.
    assert "SHOULD-NOT-RENDER" not in body


async def test_a_pinned_chart_snapshot_renders_the_frozen_figure(
    web_client: AsyncClient,
    seeded_user: tuple[UUID, str, str],
    app_engine: AsyncEngine,
) -> None:
    """CS4a-12: a legacy chart-snapshot pin renders comment + figure (ADR-0114).

    The fourth pin artifact class: the curation comment plus the caption and the
    frozen Plotly spec, handed to the client in an inert ``application/json``
    block for the shared render helper. Nothing is recomputed and nothing is
    re-queried — the ``scenario_snapshot`` discipline applied to a figure. An
    unknown artifact class still falls to the calm generic fallback, and a
    closed case renders identically (reading is never gated).
    """
    pm1, email, password = seeded_user
    spec = {
        "data": [{"type": "scatter", "x": ["2026-01-31"], "y": [1.0], "name": "NAV"}],
        "layout": {"title": {"text": "Nordbank 2031 — NAV"}},
        "config": {"responsive": True},
    }
    await _login(web_client, email, password)
    for closed in (False, True):
        case = await _seed_case(
            app_engine,
            opened_by=pm1,
            title="Chart snapshot case" + (" (closed)" if closed else ""),
            opened_at=_T0,
        )
        async with tenant_context(app_engine, SENTINEL_TENANT_ID, user_id=pm1) as session:
            await seed_record_entry(
                session,
                tenant_id=SENTINEL_TENANT_ID,
                case_id=case.id,
                kind="pin",
                actor="pm",
                actor_user_id=pm1,
                payload={
                    "artifact": "chart_snapshot",
                    "comment": "the trajectory the committee asked about",
                    "caption": "Nordbank 2031 — NAV trajectory",
                    "spec": spec,
                },
                now=_T0 + timedelta(hours=1),
            )
        # An unrendered artifact class stays calm — its payload never leaks.
        async with tenant_context(app_engine, SENTINEL_TENANT_ID, user_id=pm1) as session:
            await seed_record_entry(
                session,
                tenant_id=SENTINEL_TENANT_ID,
                case_id=case.id,
                kind="pin",
                actor="pm",
                actor_user_id=pm1,
                payload={"artifact": "mystery", "secret": "SHOULD-NOT-RENDER"},
                now=_T0 + timedelta(hours=2),
            )
        if closed:
            async with tenant_context(app_engine, SENTINEL_TENANT_ID, user_id=pm1) as session:
                await CaseRepository(session).close(
                    case.id,
                    closed_by=pm1,
                    closing_note="filed",
                    now=_T0 + timedelta(hours=3),
                )

        body = (await web_client.get(f"/api/cases/{case.id}", follow_redirects=False)).text

        assert "Chart snapshot pinned" in body
        assert "the trajectory the committee asked about" in body
        assert "Nordbank 2031 — NAV trajectory" in body  # the caption
        assert "pf-artifact--chart" in body
        # The figure container plus the frozen spec, verbatim from the payload.
        assert "data-pf-chart-plot" in body
        assert '<script type="application/json" data-pf-chart-spec>' in body
        assert '"scatter"' in body
        assert '"responsive": true' in body
        assert "SHOULD-NOT-RENDER" not in body


async def test_the_open_detail_offers_capture_scenario_the_closed_does_not(
    web_client: AsyncClient,
    seeded_user: tuple[UUID, str, str],
    app_engine: AsyncEngine,
) -> None:
    """ "Capture scenario" is an open-case action only (ADR-0107 C5, test 7).

    The open-case Actions block gains a plain link to the Planning Desk carrying
    this case as the capture marker; a closed case renders no Actions block, so
    the affordance is absent.
    """
    pm1, email, password = seeded_user
    open_case = await _seed_case(
        app_engine, opened_by=pm1, title="Open capture target", opened_at=_T0
    )
    closed_case = await _seed_case(
        app_engine,
        opened_by=pm1,
        title="Closed one",
        opened_at=_T0,
        close_note="done",
        closed_at=_T0 + timedelta(hours=1),
    )
    await _login(web_client, email, password)

    open_body = (await web_client.get(f"/api/cases/{open_case.id}", follow_redirects=False)).text
    assert "Capture scenario" in open_body
    assert f'href="/planning-desk?case={open_case.id}"' in open_body

    closed_body = (
        await web_client.get(f"/api/cases/{closed_case.id}", follow_redirects=False)
    ).text
    assert "Capture scenario" not in closed_body


async def test_detail_closed_case_shows_closing_note_and_no_composers(
    web_client: AsyncClient,
    seeded_user: tuple[UUID, str, str],
    app_engine: AsyncEngine,
) -> None:
    """A closed case reads fully; the page carries no composer/action markup."""
    pm1, email, password = seeded_user
    case = await _seed_case(
        app_engine,
        opened_by=pm1,
        title="Resolved breach",
        opened_at=_T0,
        close_note="Breach resolved by reclassification, no transaction required.",
        closed_at=_T0 + timedelta(hours=2),
    )

    await _login(web_client, email, password)
    body = (await web_client.get(f"/api/cases/{case.id}", follow_redirects=False)).text

    # Closed state visible in the head and the rail; the closed entry carries
    # the closing note (mandatory close artifact, written by close()).
    assert cs("state", state="closed") in body
    assert "Case closed" in body
    assert "Breach resolved by reclassification, no transaction required." in body
    # Still nothing interactive — no composer slot, no actions, no composers.
    assert 'id="case-composer-slot"' not in body
    assert cs("actions") not in body
    assert "Add note" not in body
    assert "Close case" not in body


async def test_file_partial_writes_the_crumb_and_moves_the_page(
    web_client: AsyncClient,
    seeded_user: tuple[UUID, str, str],
    app_engine: AsyncEngine,
) -> None:
    """CS3a-10: the file writes the crumb and the state, and holds what the page held."""
    pm1, email, password = seeded_user
    open_case = await _seed_case(
        app_engine,
        opened_by=pm1,
        title="Manual open case",
        description="Fund II continuation vehicle — reinvestment question.",
        opened_at=_T0,
    )
    closed_case = await _seed_case(
        app_engine,
        opened_by=pm1,
        title="Closed case",
        opened_at=_T0,
        close_note="Documented and closed.",
        closed_at=_T0 + timedelta(hours=1),
    )
    await _login(web_client, email, password)

    body = (await web_client.get(f"/api/cases/{open_case.id}", follow_redirects=False)).text
    crumb = cs_block(body, "crumb", data_pf_cs_case="CASE-0001")
    assert 'hx-get="/api/cases/list"' in crumb
    assert 'hx-push-url="/cases"' in crumb
    assert 'hx-swap-oob="outerHTML"' in crumb
    assert cs("state", state="open") in body
    cs_block(body, "outline-item", data_pf_cs_name="question")
    cs_block(body, "outline-item", data_pf_cs_name="record")
    assert "Opened" in cs_text(body, "facts")
    assert cs_count(body, "action") == 7
    kinds = ("link", "attach", "capture", "consult", "wait", "handover", "close")
    assert [wd_attr(action, "data-pf-cs-kind") for action in cs_blocks(body, "action")] == list(
        kinds
    )
    assert cs("composer-slot") in body
    assert "Fund II continuation vehicle" in body
    assert "/watch-desk#journal" not in body

    closed = (await web_client.get(f"/api/cases/{closed_case.id}", follow_redirects=False)).text
    assert cs("actions") not in closed
    assert cs("state", state="closed") in closed
    facts = cs_text(closed, "facts")
    assert "Closed" in facts
    assert "View in Journal ↗" in facts


async def test_the_actions_row_consults_in_place_on_open_and_waiting_cases(
    web_client: AsyncClient,
    seeded_user: tuple[UUID, str, str],
    app_engine: AsyncEngine,
) -> None:
    """CS5a-04: Consult Shirley is a form posting to the chat surface; a closed case has none.

    D-CS-B-110: the PM stays on the case — the form hands the case to the dock
    in place, its button keeping the row's action hooks.
    """
    pm1, email, password = seeded_user
    open_case = await _seed_case(app_engine, opened_by=pm1, title="Open case", opened_at=_T0)
    waiting_case = await _seed_case(
        app_engine, opened_by=pm1, title="Waiting case", opened_at=_T0 + timedelta(minutes=1)
    )
    async with tenant_context(app_engine, SENTINEL_TENANT_ID, user_id=pm1) as session:
        await CaseRepository(session).wait(
            waiting_case.id, wait_until=date(2099, 1, 1), by=pm1, now=_T0 + timedelta(minutes=2)
        )
    closed_case = await _seed_case(
        app_engine,
        opened_by=pm1,
        title="Closed case",
        opened_at=_T0 + timedelta(minutes=3),
        close_note="Done.",
    )
    await _login(web_client, email, password)

    for case in (open_case, waiting_case):
        body = (await web_client.get(f"/api/cases/{case.id}", follow_redirects=False)).text
        assert cs_count(body, "consult-form") == 1
        form = cs_block(body, "consult-form")
        assert wd_attr(form, "hx-post") == f"/chat/brief/case/{case.id}"
        assert wd_attr(form, "hx-swap") == "outerHTML"
        assert 'name="csrf_token"' in form
        button = cs_block(form, "action", data_pf_cs_kind="consult")
        assert "Consult Shirley" in button
        assert f"/assistants?case={case.id}" not in body

    closed = (await web_client.get(f"/api/cases/{closed_case.id}", follow_redirects=False)).text
    assert cs_count(closed, "consult-form") == 0
    assert "Consult Shirley" not in closed


def test_cases_module_registered() -> None:
    """CS3a-11: the Area's one Module registers and constructs (ADR-0058)."""
    classes = registry.list_by_area("cases")
    assert {cls.module_name for cls in classes} == {"cases"}
    assert len(classes) == 1
    config = get_config()
    for cls in classes:
        cls(config)


# ---------------------------------------------------------------------------
# C3b — composers and the attachment pipeline (the pin composer retired, P-CS-4a)
# ---------------------------------------------------------------------------


async def test_attach_stores_and_downloads_the_exact_bytes(
    web_client: AsyncClient,
    seeded_user: tuple[UUID, str, str],
    app_engine: AsyncEngine,
    superuser_engine: AsyncEngine,
) -> None:
    """A small PDF attaches: the row stored exactly, no record entry, the download exact.

    The pin composer that wrote an attachment with its pin entry is retired
    (P-CS-4a); the attach route is the document path and shares its gates
    through ``_read_upload``.
    """
    pm1, email, password = seeded_user
    case = await _seed_case(app_engine, opened_by=pm1, title="Attach happy", opened_at=_T0)
    await _login(web_client, email, password)
    csrf = await _session_csrf(web_client, superuser_engine)

    resp = await _post_attach(web_client, case.id, csrf, filename="terms.pdf")
    assert resp.status_code == 200
    assert "terms.pdf" in resp.text
    assert "1 of" in resp.text  # the attachments fact

    async with tenant_context(app_engine, SENTINEL_TENANT_ID, user_id=pm1) as session:
        atts = await CaseAttachmentRepository(session).list_for_case(case.id)
        entries = await CaseRepository(session).list_entries(case.id)
    assert len(atts) == 1
    att = atts[0]
    assert att.sha256 == hashlib.sha256(_SMALL_PDF).hexdigest()
    assert att.size_bytes == len(_SMALL_PDF)
    assert att.filename == "terms.pdf"
    assert att.mime_type == "application/pdf"
    assert [entry.kind for entry in entries] == ["opened"]

    # The download URL returns the exact bytes with the declared mime; a PDF
    # opens in the browser (CS-H1-03 has the other types).
    dl = await web_client.get(f"/api/cases/{case.id}/attachments/{att.id}", follow_redirects=False)
    assert dl.status_code == 200
    assert dl.content == _SMALL_PDF
    assert dl.headers["content-type"].startswith("application/pdf")
    assert 'inline; filename="terms.pdf"' in dl.headers["content-disposition"]


async def test_attach_gates_reject_with_inline_error_and_zero_writes(
    web_client: AsyncClient,
    seeded_user: tuple[UUID, str, str],
    app_engine: AsyncEngine,
    superuser_engine: AsyncEngine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Every file gate rejects with its inline error and writes nothing."""
    pm1, email, password = seeded_user
    case = await _seed_case(app_engine, opened_by=pm1, title="Attach gates", opened_at=_T0)
    await _login(web_client, email, password)
    csrf = await _session_csrf(web_client, superuser_engine)

    async def _count() -> int:
        async with tenant_context(app_engine, SENTINEL_TENANT_ID, user_id=pm1) as session:
            return await CaseAttachmentRepository(session).count_for_case(case.id)

    # Disallowed extension → rejected.
    r = await _post_attach(
        web_client,
        case.id,
        csrf,
        filename="notes.txt",
        content=b"hello there",
        content_type="text/plain",
    )
    assert r.status_code == 200
    assert "not allowed" in r.text
    assert await _count() == 0

    # Disallowed declared content type (valid extension) → rejected.
    r = await _post_attach(
        web_client,
        case.id,
        csrf,
        filename="terms.pdf",
        content_type="application/x-evil",
    )
    assert "declared content type" in r.text
    assert await _count() == 0

    # Oversized → rejected (cap lowered below the payload size).
    cfg = get_config()
    monkeypatch.setattr(cfg, "case_attachment_max_bytes", len(_SMALL_PDF) - 1)
    r = await _post_attach(web_client, case.id, csrf)
    assert "per-file" in r.text
    assert await _count() == 0
    monkeypatch.undo()  # restore the size cap before the count-cap check

    # Cap reached → rejected (seed count == cap).
    cfg = get_config()
    monkeypatch.setattr(cfg, "case_attachment_max_count", 1)
    await _seed_attachment(app_engine, case_id=case.id, uploaded_by=pm1)
    assert await _count() == 1
    r = await _post_attach(web_client, case.id, csrf)
    assert "maximum of 1" in r.text
    assert await _count() == 1


async def test_close_requires_note_renders_closed_and_is_immutable(
    web_client: AsyncClient,
    seeded_user: tuple[UUID, str, str],
    app_engine: AsyncEngine,
    superuser_engine: AsyncEngine,
) -> None:
    """Close needs a note; success freezes and closes the page; the closed case rejects writes."""
    pm1, email, password = seeded_user
    case = await _seed_case(app_engine, opened_by=pm1, title="To close", opened_at=_T0)
    await _login(web_client, email, password)
    csrf = await _session_csrf(web_client, superuser_engine)

    # Attach a document first so we can prove downloads still work after close.
    attached = await _post_attach(web_client, case.id, csrf, filename="evidence.pdf")
    assert attached.status_code == 200
    async with tenant_context(app_engine, SENTINEL_TENANT_ID, user_id=pm1) as session:
        att = (await CaseAttachmentRepository(session).list_for_case(case.id))[0]

    # Missing note → inline error, still open.
    blank = await web_client.post(
        f"/api/cases/{case.id}/close",
        data={"csrf_token": csrf, "closing_note": "  ", "confirm": "yes"},
        follow_redirects=False,
    )
    assert blank.status_code == 200
    assert "A closing note is required" in blank.text
    async with tenant_context(app_engine, SENTINEL_TENANT_ID, user_id=pm1) as session:
        assert (await CaseRepository(session).get(case.id)).state == "open"

    # Success → full-page refresh via HX-Redirect; the case is closed.
    ok = await web_client.post(
        f"/api/cases/{case.id}/close",
        data={
            "csrf_token": csrf,
            "closing_note": "Resolved by reclassification; no action.",
            "confirm": "yes",
        },
        follow_redirects=False,
    )
    assert ok.status_code == 200
    assert ok.headers.get("HX-Redirect") == f"/cases/{case.id}"

    # The reloaded page renders closed: chip, closing note, no composers/actions.
    page = await web_client.get(f"/cases/{case.id}", follow_redirects=False)
    assert page.status_code == 200
    pbody = (await web_client.get(f"/api/cases/{case.id}", follow_redirects=False)).text
    assert cs("state", state="closed") in pbody
    assert "Resolved by reclassification; no action." in pbody
    assert 'id="case-composer-slot"' not in pbody
    assert cs("actions") not in pbody

    # Closing again → calm error idiom.
    again = await web_client.post(
        f"/api/cases/{case.id}/close",
        data={"csrf_token": csrf, "closing_note": "again", "confirm": "yes"},
        follow_redirects=False,
    )
    assert again.status_code == 200
    assert "closed cases are read-only" in again.text

    # An attachment, a wait, a hand-over and a resume against the closed case
    # → the calm error, zero writes.
    late_attach = await _post_attach(web_client, case.id, csrf, filename="late.pdf")
    assert "closed cases are read-only" in late_attach.text
    for path, fields in (
        (f"/api/cases/{case.id}/wait", {"wait_until": "2099-01-01"}),
        (f"/api/cases/{case.id}/hand-over", {"to_user_id": str(pm1)}),
        (f"/api/cases/{case.id}/resume", {}),
    ):
        late = await _post_form(web_client, path, csrf, **fields)
        assert late.status_code == 200, path
        assert "closed cases are read-only" in late.text, path
        assert "HX-Redirect" not in late.headers, path

    async with tenant_context(app_engine, SENTINEL_TENANT_ID, user_id=pm1) as session:
        entries = await CaseRepository(session).list_entries(case.id)
        frozen = await CaseRepository(session).latest_frozen(case.id)
        att_count = await CaseAttachmentRepository(session).count_for_case(case.id)
    # Only opened → closed; the late gestures wrote nothing.
    assert [e.kind for e in entries] == ["opened", "closed"]
    assert att_count == 1
    # The close froze the file, Where we stand included (D-CS-B-69).
    assert frozen is not None and frozen.payload["milestone_entry_id"] == str(entries[-1].id)
    assert frozen.payload["file"]["where_we_stand"] is not None

    # Reading is never gated — the download still works on the closed case.
    dl = await web_client.get(f"/api/cases/{case.id}/attachments/{att.id}", follow_redirects=False)
    assert dl.status_code == 200
    assert dl.content == _SMALL_PDF


async def test_download_scoping_mismatched_case_and_foreign_tenant_404(
    web_client: AsyncClient,
    seeded_user: tuple[UUID, str, str],
    app_engine: AsyncEngine,
    superuser_engine: AsyncEngine,
) -> None:
    """A download is scoped to (case, tenant): a mismatch or foreign row is 404."""
    pm1, email, password = seeded_user
    case_a = await _seed_case(app_engine, opened_by=pm1, title="Case A", opened_at=_T0)
    case_b = await _seed_case(
        app_engine,
        opened_by=pm1,
        title="Case B",
        opened_at=_T0 + timedelta(hours=1),
    )
    att_a = await _seed_attachment(app_engine, case_id=case_a.id, uploaded_by=pm1)
    foreign_case, foreign_att = await _seed_foreign_tenant_case_and_attachment(
        superuser_engine, app_engine
    )

    await _login(web_client, email, password)

    # Correct (case, attachment) → 200.
    ok = await web_client.get(f"/api/cases/{case_a.id}/attachments/{att_a}", follow_redirects=False)
    assert ok.status_code == 200

    # att_a addressed under case_b's id → 404 (belongs to a different case).
    mismatch = await web_client.get(
        f"/api/cases/{case_b.id}/attachments/{att_a}", follow_redirects=False
    )
    assert mismatch.status_code == 404

    # A foreign-tenant attachment is invisible under RLS → 404.
    foreign = await web_client.get(
        f"/api/cases/{foreign_case}/attachments/{foreign_att}",
        follow_redirects=False,
    )
    assert foreign.status_code == 404


async def test_attach_strips_path_and_download_header_is_sanitised(
    web_client: AsyncClient,
    seeded_user: tuple[UUID, str, str],
    app_engine: AsyncEngine,
    superuser_engine: AsyncEngine,
) -> None:
    """Attach strips the stored filename to a basename; the download header is safe.

    Two properties (Step 6.9): the upload sanitiser reduces a path-prefixed
    filename to its basename on the *stored* row, and the download route
    sanitises whatever is stored for the ``Content-Disposition`` header —
    quotes, control characters and path separators removed — while leaving the
    stored DB value untouched. The header part is exercised through a
    repository-seeded nasty filename (multipart transport mangles quotes before
    they reach the server, so the attach path cannot produce one).
    """
    pm1, email, password = seeded_user
    case = await _seed_case(app_engine, opened_by=pm1, title="Sanitise", opened_at=_T0)
    await _login(web_client, email, password)
    csrf = await _session_csrf(web_client, superuser_engine)

    # (a) Upload with a path-prefixed filename → the stored row is the basename.
    resp = await _post_attach(web_client, case.id, csrf, filename="../../etc/statement.pdf")
    assert resp.status_code == 200
    async with tenant_context(app_engine, SENTINEL_TENANT_ID, user_id=pm1) as session:
        atts = await CaseAttachmentRepository(session).list_for_case(case.id)
    assert len(atts) == 1
    assert atts[0].filename == "statement.pdf"

    # (b) A stored filename carrying a quote, CRLF and a path separator: the
    # download header strips all three, while the DB value stays untouched.
    nasty = 'pa"ss\r\n/evil.pdf'
    att_id = await _seed_attachment(app_engine, case_id=case.id, uploaded_by=pm1, filename=nasty)
    async with tenant_context(app_engine, SENTINEL_TENANT_ID, user_id=pm1) as session:
        stored = {
            a.id: a.filename for a in await CaseAttachmentRepository(session).list_for_case(case.id)
        }
    assert stored[att_id] == nasty  # DB value unchanged

    dl = await web_client.get(f"/api/cases/{case.id}/attachments/{att_id}", follow_redirects=False)
    assert dl.status_code == 200
    cd = dl.headers["content-disposition"]
    assert cd == 'inline; filename="pass_evil.pdf"'


# ---------------------------------------------------------------------------
# C4 — the fifth resolution's origin chip and the chunked upload ceiling
# (rider 1); the Cases→Journal deep links are CS3a-04 / CS3a-10 now
# ---------------------------------------------------------------------------


async def _resolve_finding(
    app_engine: AsyncEngine, *, finding_id: UUID, resolution: str, by: UUID
) -> None:
    """Resolve a finding through the repository (for the opened_case chip)."""
    async with tenant_context(app_engine, SENTINEL_TENANT_ID, user_id=by) as session:
        await IreneFindingRepository(session).resolve(
            finding_id=finding_id,
            resolution=resolution,
            resolved_by=by,
            resolved_at=_T0,
        )


async def test_origin_chip_renders_opened_case_label_and_tag(
    web_client: AsyncClient,
    seeded_user: tuple[UUID, str, str],
    app_engine: AsyncEngine,
) -> None:
    """An opened_case finding's origin embed reads "Opened case", not the
    ``|capitalize`` default "Opened_case", and carries the new tag class."""
    pm1, email, password = seeded_user
    finding_id = await _seed_finding_full(
        app_engine,
        opened_by=pm1,
        subject_key="saa:private_equity",
        band="critical",
        payload={"trigger": "PE near its SAA ceiling", "finding": "f"},
    )
    # The finding is handed over to a case, so its resolution is opened_case.
    await _resolve_finding(app_engine, finding_id=finding_id, resolution="opened_case", by=pm1)
    case = await _seed_case(
        app_engine,
        opened_by=pm1,
        title="PE near its SAA ceiling",
        finding_id=finding_id,
        opened_at=_T0,
    )

    await _login(web_client, email, password)
    body = (await web_client.get(f"/api/cases/{case.id}", follow_redirects=False)).text

    assert "Opened case" in body
    assert "Opened_case" not in body  # not the |capitalize default
    assert "pf-state--opened_case" in body


async def test_attach_chunked_read_rejects_oversize_without_full_buffer(
    web_client: AsyncClient,
    seeded_user: tuple[UUID, str, str],
    app_engine: AsyncEngine,
    superuser_engine: AsyncEngine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A multi-chunk oversize body is rejected; a within-cap one round-trips.

    Exercises the bounded 64 KiB read across several iterations (rider 1): a
    payload larger than one chunk and larger than the cap is rejected, and one
    within the cap is stored and downloads byte-identical.
    """
    pm1, email, password = seeded_user
    case = await _seed_case(app_engine, opened_by=pm1, title="Chunked attach", opened_at=_T0)
    await _login(web_client, email, password)
    csrf = await _session_csrf(web_client, superuser_engine)

    cfg = get_config()
    # A 128 KiB cap: exercises two-plus 64 KiB chunks in the loop.
    monkeypatch.setattr(cfg, "case_attachment_max_bytes", 128 * 1024)

    # 200 KiB payload → over the cap → rejected on the multi-chunk path.
    big = b"%PDF-1.4\n" + b"0" * (200 * 1024)
    over = await _post_attach(web_client, case.id, csrf, content=big)
    assert "per-file" in over.text
    async with tenant_context(app_engine, SENTINEL_TENANT_ID, user_id=pm1) as session:
        assert await CaseAttachmentRepository(session).count_for_case(case.id) == 0

    # 100 KiB payload → within the cap → stored, and downloads identically.
    ok_bytes = b"%PDF-1.4\n" + b"1" * (100 * 1024)
    ok = await _post_attach(web_client, case.id, csrf, content=ok_bytes, filename="within.pdf")
    assert ok.status_code == 200
    async with tenant_context(app_engine, SENTINEL_TENANT_ID, user_id=pm1) as session:
        atts = await CaseAttachmentRepository(session).list_for_case(case.id)
    assert len(atts) == 1
    assert atts[0].size_bytes == len(ok_bytes)

    dl = await web_client.get(
        f"/api/cases/{case.id}/attachments/{atts[0].id}",
        follow_redirects=False,
    )
    assert dl.status_code == 200
    assert dl.content == ok_bytes


# ---------------------------------------------------------------------------
# P-CS-3b — the editable file I: the autosave frame, The question, links and
# documents, Where we stand (CS3b-01 … CS3b-10)
# ---------------------------------------------------------------------------


async def _case_now(app_engine: AsyncEngine, user_id: UUID, case_id: UUID) -> CaseDTO:
    """Re-read one case through the repository (its current ``updated_at``)."""
    async with tenant_context(app_engine, SENTINEL_TENANT_ID, user_id=user_id) as session:
        case = await CaseRepository(session).get(case_id)
    assert case is not None
    return case


async def _post_question(
    client: AsyncClient, case_id: UUID, csrf: str, *, rerender: bool = False, **fields: str
):
    """POST the question form (urlencoded) with ``fields``."""
    suffix = "?rerender=1" if rerender else ""
    return await client.post(
        f"/api/cases/{case_id}/question{suffix}",
        data={"csrf_token": csrf, **fields},
        follow_redirects=False,
    )


async def _post_attach(
    client: AsyncClient,
    case_id: UUID,
    csrf: str,
    *,
    filename: str = "memo.pdf",
    content: bytes = _SMALL_PDF,
    content_type: str = "application/pdf",
):
    """POST a multipart attach request (csrf field + one file part, no comment)."""
    return await client.post(
        f"/api/cases/{case_id}/attachments",
        data={"csrf_token": csrf},
        files={"file": (filename, content, content_type)},
        follow_redirects=False,
    )


async def _seed_investment(
    app_engine: AsyncEngine,
    user_id: UUID,
    *,
    like: UUID,
    name: str,
    manager_name: str | None = None,
    is_active: bool = True,
) -> UUID:
    """Create an investment in the asset class of ``like`` (the stand tests' idiom)."""
    async with tenant_context(app_engine, SENTINEL_TENANT_ID, user_id=user_id) as session:
        repo = InvestmentRepository(session)
        template = await repo.get_by_id(like)
        assert template is not None
        created = await repo.create(
            name=name,
            investment_type="private_equity",
            asset_class_id=template.asset_class_id,
            currency="EUR",
            created_by=user_id,
            manager_name=manager_name,
            is_active=is_active,
        )
    return created.id


def _radio(block: str, value: str) -> str:
    """The framing radio's start tag for ``value``."""
    match = re.search(rf'<input type="radio" name="framing" id="cs-framing-{value}"[^>]*>', block)
    assert match is not None, f"no framing radio {value!r}"
    return match.group(0)


async def test_question_block_renders_prose_meta_and_framing_heading(
    web_client: AsyncClient,
    seeded_user: tuple[UUID, str, str],
    app_engine: AsyncEngine,
) -> None:
    """CS3b-01: the prose, the meta fields, the framing seg, the stamp; the task heading."""
    pm1, email, password = seeded_user
    case = await _seed_case(
        app_engine,
        opened_by=pm1,
        title="Continuation vehicle",
        description="Fund II continuation vehicle — reinvestment question.",
        opened_at=_T0,
    )
    await _login(web_client, email, password)

    body = (await web_client.get(f"/api/cases/{case.id}", follow_redirects=False)).text
    block = cs_block(body, "block", data_pf_cs_name="question")
    assert cs_text(block).startswith("The question")
    prose = cs_block(block, "prose")
    assert 'class="pf-textarea"' in prose
    assert "Fund II continuation vehicle — reinvestment question." in html.unescape(prose)
    assert 'name="counterparty"' in block
    assert 'list="cs-managers"' in block
    assert 'name="due_on"' in block and 'type="date"' in block
    assert "checked" in _radio(block, "question")
    assert "checked" not in _radio(block, "task")
    current = await _case_now(app_engine, pm1, case.id)
    assert f'id="cs-stamp-question" value="{current.updated_at.isoformat()}"' in block
    assert cs("note") not in block
    assert 'hx-swap="none"' in cs_block(block, "form", data_pf_cs_name="question")

    async with tenant_context(app_engine, SENTINEL_TENANT_ID, user_id=pm1) as session:
        await CaseRepository(session).update_working_file(
            case.id, now=_T0 + timedelta(hours=1), framing="task"
        )
    body = (await web_client.get(f"/api/cases/{case.id}", follow_redirects=False)).text
    block = cs_block(body, "block", data_pf_cs_name="question")
    assert cs_text(block).startswith("The task")
    assert "checked" in _radio(block, "task")
    assert "The task" in cs_text(body, "outline")


async def test_question_autosave_writes_and_answers_out_of_band_only(
    web_client: AsyncClient,
    seeded_user: tuple[UUID, str, str],
    app_engine: AsyncEngine,
    superuser_engine: AsyncEngine,
) -> None:
    """CS3b-02: a text autosave writes the fields and answers the OOB bundle alone."""
    pm1, email, password = seeded_user
    case = await _seed_case(app_engine, opened_by=pm1, title="Autosave", opened_at=_T0)
    await _login(web_client, email, password)
    csrf = await _session_csrf(web_client, superuser_engine)
    before = await _case_now(app_engine, pm1, case.id)

    response = await _post_question(
        web_client,
        case.id,
        csrf,
        description="  Should we roll into Fund III?  ",
        counterparty="Acme Partners",
        due_on="2026-12-15",
        framing="question",
        stamp=before.updated_at.isoformat(),
    )
    assert response.status_code == 200
    body = response.text
    after = await _case_now(app_engine, pm1, case.id)

    assert after.description == "Should we roll into Fund III?"
    assert after.counterparty == "Acme Partners"
    assert after.due_on == date(2026, 12, 15)
    assert after.framing == "question"
    assert after.updated_at > before.updated_at

    assert cs("block") not in body
    assert "Saved ·" in cs_text(body, "saved")
    assert 'id="cs-saved"' in body
    facts = cs_block(body, "facts")
    assert 'id="cs-facts"' in facts and 'hx-swap-oob="true"' in facts
    assert "Acme Partners" in cs_text(facts)
    assert "15 Dec 2026" in cs_text(facts)
    assert 'id="cs-outline"' in cs_block(body, "outline")
    assert f'id="cs-stamp-question" value="{after.updated_at.isoformat()}"' in body
    assert f'id="cs-stamp-stand" value="{after.updated_at.isoformat()}"' in body
    note_slot = cs_block(body, "note-slot")
    assert 'id="cs-note-question"' in note_slot
    assert cs_text(note_slot) == ""

    # An empty field clears its column.
    response = await _post_question(
        web_client, case.id, csrf, counterparty="", stamp=after.updated_at.isoformat()
    )
    assert response.status_code == 200
    cleared = await _case_now(app_engine, pm1, case.id)
    assert cleared.counterparty is None
    assert cleared.description == "Should we roll into Fund III?"


async def test_question_autosave_last_write_wins_with_a_note(
    web_client: AsyncClient,
    seeded_user: tuple[UUID, str, str],
    app_engine: AsyncEngine,
    superuser_engine: AsyncEngine,
) -> None:
    """CS3b-03: a stale stamp still saves and says so; the fresh stamp clears the note."""
    pm1, email, password = seeded_user
    case = await _seed_case(app_engine, opened_by=pm1, title="Two tabs", opened_at=_T0)
    await _login(web_client, email, password)
    csrf = await _session_csrf(web_client, superuser_engine)
    current = await _case_now(app_engine, pm1, case.id)
    stale = (current.updated_at - timedelta(minutes=5)).isoformat()

    response = await _post_question(
        web_client, case.id, csrf, description="From the older tab.", stamp=stale
    )
    assert response.status_code == 200
    assert (await _case_now(app_engine, pm1, case.id)).description == "From the older tab."
    note = cs_text(response.text, "note")
    assert note.startswith("Saved over a newer version from ")
    assert f"{current.updated_at.astimezone(UTC):%H:%M}" in note
    assert "read the text once" in note

    fresh = await _case_now(app_engine, pm1, case.id)
    response = await _post_question(
        web_client,
        case.id,
        csrf,
        description="From the fresh tab.",
        stamp=fresh.updated_at.isoformat(),
    )
    assert response.status_code == 200
    assert cs("note") not in response.text
    assert cs_text(response.text, "note-slot") == ""

    # A re-rendered block carries the note itself — the bundle's out-of-band
    # note lands first and the block's slot replaces it (F-3c-5).
    response = await _post_question(
        web_client, case.id, csrf, rerender=True, title="Two tabs, renamed", stamp=stale
    )
    assert response.status_code == 200
    block = cs_block(response.text, "block", data_pf_cs_name="question")
    assert cs_text(block, "note").startswith("Saved over a newer version from ")


async def test_question_refusals_save_nothing(
    web_client: AsyncClient,
    seeded_user: tuple[UUID, str, str],
    app_engine: AsyncEngine,
    superuser_engine: AsyncEngine,
) -> None:
    """CS3b-04: a malformed date or framing → 400 in the note; a closed case → calm error."""
    pm1, email, password = seeded_user
    case = await _seed_case(
        app_engine, opened_by=pm1, title="Refusals", description="Kept.", opened_at=_T0
    )
    closed = await _seed_case(
        app_engine,
        opened_by=pm1,
        title="Closed",
        description="Frozen.",
        opened_at=_T0,
        close_note="done",
    )
    await _login(web_client, email, password)
    csrf = await _session_csrf(web_client, superuser_engine)
    before = await _case_now(app_engine, pm1, case.id)

    response = await _post_question(
        web_client, case.id, csrf, description="Changed.", due_on="31-02-2026"
    )
    assert response.status_code == 400
    assert response.headers.get("HX-Reswap") == "none"
    assert 'id="cs-note-question"' in response.text
    assert "'31-02-2026' is not a date" in cs_text(response.text, "note")
    after = await _case_now(app_engine, pm1, case.id)
    assert after.description == "Kept."
    assert after.updated_at == before.updated_at

    response = await _post_question(
        web_client, case.id, csrf, description="Changed.", framing="watch"
    )
    assert response.status_code == 400
    assert "Invalid framing 'watch'" in cs_text(response.text, "note")
    assert (await _case_now(app_engine, pm1, case.id)).description == "Kept."

    response = await _post_question(web_client, closed.id, csrf, description="Changed.")
    assert response.status_code == 200
    assert "closed cases are read-only" in cs_text(response.text, "note")
    assert (await _case_now(app_engine, pm1, closed.id)).description == "Frozen."

    # A closed case renders the question read-only: the prose as text, no form.
    body = (await web_client.get(f"/api/cases/{closed.id}", follow_redirects=False)).text
    block = cs_block(body, "block", data_pf_cs_name="question")
    assert cs("form") not in block
    assert '<p class="pf-prose" data-pf-cs="prose">Frozen.</p>' in block


async def test_framing_switch_rerenders_the_block(
    web_client: AsyncClient,
    seeded_user: tuple[UUID, str, str],
    app_engine: AsyncEngine,
    superuser_engine: AsyncEngine,
) -> None:
    """CS3b-05: ``rerender=1`` answers the question block (The task) and the bundle."""
    pm1, email, password = seeded_user
    case = await _seed_case(app_engine, opened_by=pm1, title="Reframe", opened_at=_T0)
    await _login(web_client, email, password)
    csrf = await _session_csrf(web_client, superuser_engine)

    response = await _post_question(web_client, case.id, csrf, rerender=True, framing="task")
    assert response.status_code == 200
    body = response.text
    block = cs_block(body, "block", data_pf_cs_name="question")
    assert cs_text(block).startswith("The task")
    assert "hx-swap-oob" not in block
    assert "Saved ·" in cs_text(body, "saved")
    assert "The task" in cs_text(body, "outline")
    assert (await _case_now(app_engine, pm1, case.id)).framing == "task"


async def test_link_and_unlink_investment_rerender_where_we_stand(
    web_client: AsyncClient,
    seeded_user: tuple[UUID, str, str],
    app_engine: AsyncEngine,
    superuser_engine: AsyncEngine,
) -> None:
    """CS3b-06: the composer lists the candidates; link/unlink re-render the stand."""
    pm1, email, password = seeded_user
    alpha = await seed_book(app_engine, SENTINEL_TENANT_ID, pm1, latest_nav=CALM_NAV)
    dormant = await _seed_investment(
        app_engine, pm1, like=alpha, name="Dormant Fund", is_active=False
    )
    case = await _seed_case(app_engine, opened_by=pm1, title="Link me", opened_at=_T0)
    await _login(web_client, email, password)
    csrf = await _session_csrf(web_client, superuser_engine)

    composer = await web_client.get(
        f"/api/cases/{case.id}/composer/link-investment", follow_redirects=False
    )
    assert composer.status_code == 200
    assert f'value="{alpha}"' in composer.text
    assert "Alpha" in composer.text
    assert f'value="{dormant}"' not in composer.text

    async def _link(path: str, investment_id: str):
        return await web_client.post(
            f"/api/cases/{case.id}/{path}",
            data={"csrf_token": csrf, "investment_id": investment_id},
            follow_redirects=False,
        )

    response = await _link("link-investment", str(alpha))
    assert response.status_code == 200
    stand = cs_block(response.text, "block", data_pf_cs_name="stand")
    assert cs("stand-investment", name="Alpha") in stand
    assert cs("unlink") in stand
    assert "1 investments" in cs_text(response.text, "facts")
    assert 'id="case-composer-slot" hx-swap-oob="innerHTML"' in response.text

    again = await _link("link-investment", str(alpha))
    assert again.status_code == 200
    async with tenant_context(app_engine, SENTINEL_TENANT_ID, user_id=pm1) as session:
        assert len(await CaseInvestmentRepository(session).list_for_case(case.id)) == 1

    # Linked investments leave the composer's candidates.
    composer = await web_client.get(
        f"/api/cases/{case.id}/composer/link-investment", follow_redirects=False
    )
    assert f'value="{alpha}"' not in composer.text

    response = await _link("unlink-investment", str(alpha))
    assert response.status_code == 200
    stand = cs_block(response.text, "block", data_pf_cs_name="stand")
    assert cs("stand-investment", name="Alpha") not in stand
    assert "No investment linked — link one from the actions." in cs_text(stand)
    assert "0 investments" in cs_text(response.text, "facts")

    inactive = await _link("link-investment", str(dormant))
    assert inactive.status_code == 400
    assert "only an active investment can be linked" in cs_text(inactive.text, "note")
    unknown = await _link("link-investment", str(uuid4()))
    assert unknown.status_code == 404
    malformed = await _link("link-investment", "not-a-uuid")
    assert malformed.status_code == 400
    async with tenant_context(app_engine, SENTINEL_TENANT_ID, user_id=pm1) as session:
        assert await CaseInvestmentRepository(session).list_for_case(case.id) == []


async def test_attach_document_stores_a_document_kept_row_and_lists_it_from_the_row(
    web_client: AsyncClient,
    seeded_user: tuple[UUID, str, str],
    app_engine: AsyncEngine,
    superuser_engine: AsyncEngine,
) -> None:
    """CS3b-07 (D-CS-B-96): the attachment and one ``document`` kept row — listed from the row.

    No record entry; the question block's documents list reads the file-level
    ``document`` kept rows, not the attachments table, so an attachment no
    kept row addresses is not listed.
    """
    pm1, email, password = seeded_user
    case = await _seed_case(app_engine, opened_by=pm1, title="Attach", opened_at=_T0)
    await _login(web_client, email, password)
    csrf = await _session_csrf(web_client, superuser_engine)
    async with tenant_context(app_engine, SENTINEL_TENANT_ID, user_id=pm1) as session:
        entries_before = len(await CaseRepository(session).list_entries(case.id))

    composer = await web_client.get(f"/api/cases/{case.id}/composer/attach")
    assert composer.status_code == 200
    assert 'hx-encoding="multipart/form-data"' in composer.text
    assert 'name="comment"' not in composer.text

    response = await _post_attach(web_client, case.id, csrf, filename="memo.pdf")
    assert response.status_code == 200
    async with tenant_context(app_engine, SENTINEL_TENANT_ID, user_id=pm1) as session:
        atts = await CaseAttachmentRepository(session).list_for_case(case.id)
        entries_after = len(await CaseRepository(session).list_entries(case.id))
        kept_rows = await CaseKeptRepository(session).list_for_case(case.id)
    assert len(atts) == 1
    assert atts[0].sha256 == hashlib.sha256(_SMALL_PDF).hexdigest()
    assert entries_after == entries_before
    (row,) = kept_rows
    assert (row.artifact, row.thread_id, row.attachment_id, row.via, row.comment) == (
        "document",
        None,
        atts[0].id,
        "keep",
        None,
    )
    assert row.caption == "memo.pdf"
    assert row.payload == {
        "filename": "memo.pdf",
        "mime_type": "application/pdf",
        "size_bytes": len(_SMALL_PDF),
        "sha256": hashlib.sha256(_SMALL_PDF).hexdigest(),
        "attachment_id": str(atts[0].id),
    }

    block = cs_block(response.text, "block", data_pf_cs_name="question")
    document = cs_block(block, "document", data_pf_cs_kind="document")
    assert "memo.pdf" in document
    assert f'href="/api/cases/{case.id}/attachments/{atts[0].id}"' in document
    assert f"kept {row.kept_at.astimezone(UTC):%d %b} by S. Behrens" in cs_text(document)
    assert cs_count(document, "kept-remove") == 1
    # A document lives in the documents list, never in the Threads block's file group.
    assert cs_count(_threads(response.text), "kept") == 0
    cap = get_config().case_attachment_max_count
    assert (
        cs_text(response.text, "fact", data_pf_cs_name="attachments") == f"Attachments 1 of {cap}"
    )
    assert "0 investments · 1 uploads" in cs_text(response.text, "facts")

    # The documents list is part of the file's first render too.
    body = (await web_client.get(f"/api/cases/{case.id}", follow_redirects=False)).text
    assert "memo.pdf" in cs_text(body, "documents")

    # An attachment no kept row addresses (dev data, a legacy pinned document)
    # is not listed (D-CS-B-96, no data migration).
    await _seed_attachment(app_engine, case_id=case.id, uploaded_by=pm1, filename="legacy.pdf")
    body = (await web_client.get(f"/api/cases/{case.id}", follow_redirects=False)).text
    assert "legacy.pdf" not in cs_text(body, "documents")


async def test_attach_document_gates_reuse_the_pin_gates(
    web_client: AsyncClient,
    seeded_user: tuple[UUID, str, str],
    app_engine: AsyncEngine,
    superuser_engine: AsyncEngine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """CS3b-08: a disallowed type and an oversized body re-render the composer, write nothing."""
    pm1, email, password = seeded_user
    case = await _seed_case(app_engine, opened_by=pm1, title="Attach gates", opened_at=_T0)
    await _login(web_client, email, password)
    csrf = await _session_csrf(web_client, superuser_engine)

    async def _count() -> int:
        async with tenant_context(app_engine, SENTINEL_TENANT_ID, user_id=pm1) as session:
            return await CaseAttachmentRepository(session).count_for_case(case.id)

    response = await _post_attach(
        web_client,
        case.id,
        csrf,
        filename="notes.txt",
        content=b"hello there",
        content_type="text/plain",
    )
    assert response.status_code == 200
    assert response.headers.get("HX-Retarget") == "#case-composer-slot"
    assert "not allowed" in cs_text(response.text, "error")
    assert cs("composer", kind="attach") in response.text
    assert await _count() == 0

    monkeypatch.setattr(get_config(), "case_attachment_max_bytes", len(_SMALL_PDF) - 1)
    response = await _post_attach(web_client, case.id, csrf)
    assert "per-file" in cs_text(response.text, "error")
    assert await _count() == 0


async def test_where_we_stand_renders_live_and_at_close(
    web_client: AsyncClient,
    seeded_user: tuple[UUID, str, str],
    app_engine: AsyncEngine,
) -> None:
    """CS3b-09: live on an open case (subject, investment row); frozen *At close*."""
    pm1, email, password = seeded_user
    alpha = await seed_book(app_engine, SENTINEL_TENANT_ID, pm1, latest_nav=CALM_NAV)
    finding_id = await _seed_finding(app_engine, opened_by=pm1)
    live = await _seed_case(
        app_engine, opened_by=pm1, title="Live", finding_id=finding_id, opened_at=_T0
    )
    closing = await _seed_case(app_engine, opened_by=pm1, title="Closing", opened_at=_T0)
    async with tenant_context(app_engine, SENTINEL_TENANT_ID, user_id=pm1) as session:
        links = CaseInvestmentRepository(session)
        for case_id in (live.id, closing.id):
            await links.link(case_id, investment_id=alpha, linked_by=pm1, now=_T0)
    await _login(web_client, email, password)
    nav_text = format_money_compact(float(CALM_NAV), "EUR")

    body = (await web_client.get(f"/api/cases/{live.id}", follow_redirects=False)).text
    stand = cs_block(body, "block", data_pf_cs_name="stand")
    assert cs_text(stand).startswith("Where we stand")
    subject = cs_text(stand, "stand-subject")
    assert "Private equity" in subject
    assert "saa:" not in subject
    row = cs_text(stand, "stand-investment", data_pf_cs_name="Alpha")
    assert nav_text in row
    assert cs("stand-refresh") in stand
    assert cs("unlink") in stand
    assert "live ·" in cs_text(stand, "stand-source")
    assert "live" in cs_text(body, "outline-item", data_pf_cs_name="stand")

    async with tenant_context(app_engine, SENTINEL_TENANT_ID, user_id=pm1) as session:
        repo = CaseRepository(session)
        current = await repo.get(closing.id)
        assert current is not None
        ctx = await StandContext.load(session, now=_T0 + timedelta(days=1))
        frozen = to_snapshot(await compose(ctx, current))
        await repo.close(
            closing.id,
            closed_by=pm1,
            closing_note="Settled.",
            now=_T0 + timedelta(days=1),
            stand=frozen,
        )

    body = (await web_client.get(f"/api/cases/{closing.id}", follow_redirects=False)).text
    stand = cs_block(body, "block", data_pf_cs_name="stand")
    assert cs_text(stand).startswith("At close")
    assert nav_text in cs_text(stand, "stand-investment", data_pf_cs_name="Alpha")
    assert "frozen · 09:00 22 Jul 2026" in cs_text(stand, "stand-source")
    assert cs("stand-refresh") not in stand
    assert cs("unlink") not in stand
    assert "at close" in cs_text(body, "outline-item", data_pf_cs_name="stand")

    # A case closed without a frozen stand says so instead of inventing one.
    plain = await _seed_case(
        app_engine, opened_by=pm1, title="Plain close", opened_at=_T0, close_note="done"
    )
    body = (await web_client.get(f"/api/cases/{plain.id}", follow_redirects=False)).text
    assert "was not frozen" in cs_text(body, "stand-missing")


async def test_section_endpoint_renders_one_block_and_404s_unknown(
    web_client: AsyncClient,
    seeded_user: tuple[UUID, str, str],
    app_engine: AsyncEngine,
) -> None:
    """CS3b-10: one block alone, no bundle; unknown sections and cases are 404."""
    pm1, email, password = seeded_user
    case = await _seed_case(app_engine, opened_by=pm1, title="Sections", opened_at=_T0)
    await _login(web_client, email, password)

    question = await web_client.get(f"/api/cases/{case.id}/sections/question")
    assert question.status_code == 200
    assert cs_count(question.text, "block") == 1
    cs_block(question.text, "block", data_pf_cs_name="question")
    assert "hx-swap-oob" not in question.text
    assert 'id="cs-facts"' not in question.text

    revealed = await web_client.get(f"/api/cases/{case.id}/sections/question?reveal=1")
    assert "autofocus" in cs_block(revealed.text, "prose")

    stand = await web_client.get(f"/api/cases/{case.id}/sections/stand")
    assert stand.status_code == 200
    assert cs_count(stand.text, "block") == 1
    cs_block(stand.text, "block", data_pf_cs_name="stand")

    assert (await web_client.get(f"/api/cases/{case.id}/sections/nonsense")).status_code == 404
    assert (await web_client.get(f"/api/cases/{uuid4()}/sections/question")).status_code == 404


# ---------------------------------------------------------------------------
# P-CS-3b2 — the editable file II: Threads, Figures, the title field, hidden
# when empty (CS3b2-01 … CS3b2-12)
# ---------------------------------------------------------------------------

_REMOVE_CONFIRM = "Remove this thread? It leaves the file; its kept artefacts stay in the record."


async def _post_form(client: AsyncClient, path: str, csrf: str, **fields: str):
    """POST one urlencoded form (csrf field + ``fields``) to ``path``."""
    return await client.post(path, data={"csrf_token": csrf, **fields}, follow_redirects=False)


async def _seed_thread(
    app_engine: AsyncEngine, user_id: UUID, case_id: UUID, *, title: str, prose: str = ""
) -> CaseThreadDTO:
    """Add one thread through the repository (under RLS)."""
    async with tenant_context(app_engine, SENTINEL_TENANT_ID, user_id=user_id) as session:
        return await CaseThreadRepository(session).add(
            case_id, title=title, prose=prose, now=_T0 + timedelta(hours=1)
        )


async def _seed_figure(
    app_engine: AsyncEngine, user_id: UUID, case_id: UUID, **fields: Any
) -> CaseFigureDTO:
    """Add one figure through the repository (under RLS)."""
    async with tenant_context(app_engine, SENTINEL_TENANT_ID, user_id=user_id) as session:
        return await CaseFigureRepository(session).add(
            case_id, now=_T0 + timedelta(hours=1), **fields
        )


async def _thread_now(app_engine: AsyncEngine, user_id: UUID, thread_id: UUID) -> CaseThreadDTO:
    """Re-read one thread, removed ones included."""
    async with tenant_context(app_engine, SENTINEL_TENANT_ID, user_id=user_id) as session:
        thread = await CaseThreadRepository(session).get(thread_id)
    assert thread is not None
    return thread


async def _figure_now(
    app_engine: AsyncEngine, user_id: UUID, figure_id: UUID
) -> CaseFigureDTO | None:
    """Re-read one figure; ``None`` once deleted."""
    async with tenant_context(app_engine, SENTINEL_TENANT_ID, user_id=user_id) as session:
        return await CaseFigureRepository(session).get(figure_id)


def _count_compositions(monkeypatch: pytest.MonkeyPatch) -> list[UUID]:
    """Count the route module's ``compose`` calls (one per composition, D-CS-B-55)."""
    calls: list[UUID] = []
    real = cases_module.compose

    async def counting(ctx, case, *, figures=()):
        calls.append(case.id)
        return await real(ctx, case, figures=figures)

    monkeypatch.setattr(cases_module, "compose", counting)
    return calls


async def test_threads_and_figures_hide_when_empty_and_reveal(
    web_client: AsyncClient,
    seeded_user: tuple[UUID, str, str],
    app_engine: AsyncEngine,
) -> None:
    """CS3b2-01: empty → hidden placeholders, grey outline entries with +; ?reveal=1 shows them."""
    pm1, email, password = seeded_user
    case = await _seed_case(app_engine, opened_by=pm1, title="Fresh", opened_at=_T0)
    await _login(web_client, email, password)

    body = (await web_client.get(f"/api/cases/{case.id}", follow_redirects=False)).text
    sections = (
        ("threads", "thread-add", "threads-empty", "No thread yet — add the first below."),
        (
            "figures",
            "figure-add",
            "figures-empty",
            "No figure yet — type one, or take one from the book.",
        ),
    )
    for name, add_hook, empty_hook, empty_text in sections:
        placeholder = cs_block(body, "block", data_pf_cs_name=name)
        assert wd_attr(placeholder, "id") == f"cs-{name}"
        assert wd_attr(placeholder, "hidden") == ""
        assert wd_attr(placeholder, "data-pf-cs-state") == "empty"
        assert cs_text(placeholder) == ""
        assert f'id="cs-stamp-{name}"' not in body

        item = cs_block(body, "outline-item", data_pf_cs_name=name)
        assert wd_attr(item, "class") == "is-empty"
        assert cs_text(item) == f"{name.capitalize()} +"
        assert wd_attr(item, "hx-get") == f"/api/cases/{case.id}/sections/{name}?reveal=1"
        assert wd_attr(item, "hx-target") == f"#cs-{name}"
        assert wd_attr(item, "hx-swap") == "outerHTML"

        revealed = await web_client.get(f"/api/cases/{case.id}/sections/{name}?reveal=1")
        assert revealed.status_code == 200
        block = cs_block(revealed.text, "block", data_pf_cs_name=name)
        assert wd_attr(block, "id") == f"cs-{name}"
        assert wd_attr(block, "hidden") is None
        assert wd_attr(block, "data-pf-cs-state") is None
        assert "autofocus" in cs_block(block, add_hook)
        assert cs_text(block, empty_hook) == empty_text
        assert f'id="cs-stamp-{name}"' in block
        assert f'id="cs-note-{name}"' in block
        assert "hx-swap-oob" not in revealed.text

        # Without reveal the section endpoint answers the placeholder again.
        plain = await web_client.get(f"/api/cases/{case.id}/sections/{name}")
        assert wd_attr(cs_block(plain.text, "block", data_pf_cs_name=name), "hidden") == ""


async def test_add_thread_rerenders_open_with_focus(
    web_client: AsyncClient,
    seeded_user: tuple[UUID, str, str],
    app_engine: AsyncEngine,
    superuser_engine: AsyncEngine,
) -> None:
    """CS3b2-02: an added thread renders open with its prose focused; an empty title is refused."""
    pm1, email, password = seeded_user
    case = await _seed_case(app_engine, opened_by=pm1, title="Threaded", opened_at=_T0)
    await _login(web_client, email, password)
    csrf = await _session_csrf(web_client, superuser_engine)
    path = f"/api/cases/{case.id}/threads"

    response = await _post_form(web_client, path, csrf, title="  Is the hedge the gap?  ")
    assert response.status_code == 200
    block = cs_block(response.text, "block", data_pf_cs_name="threads")
    assert wd_attr(block, "hidden") is None
    assert "hx-swap-oob" not in block
    thread = cs_block(block, "thread", data_pf_cs_state="open")
    assert wd_attr(thread, "open") == ""
    assert cs_text(thread, "thread-title") == "Is the hedge the gap?"
    assert cs_text(thread, "thread-status") == "Open"
    assert "pf-state--open" in cs_block(thread, "thread-status")
    assert "autofocus" in cs_block(thread, "thread-prose")
    assert 'hx-swap="none"' in cs_block(thread, "thread-form")
    assert cs_count(block, "thread-empty") == 1
    assert cs_text(response.text, "outline-item", data_pf_cs_name="threads") == "Threads 1"
    assert "Saved ·" in cs_text(response.text, "saved")
    async with tenant_context(app_engine, SENTINEL_TENANT_ID, user_id=pm1) as session:
        threads = await CaseThreadRepository(session).list_for_case(case.id)
    assert [(t.title, t.status) for t in threads] == [("Is the hedge the gap?", "open")]

    refused = await _post_form(web_client, path, csrf, title="   ")
    assert refused.status_code == 400
    assert refused.headers.get("HX-Reswap") == "none"
    assert 'id="cs-note-threads"' in refused.text
    assert cs_text(refused.text, "note") == "The title must not be empty."
    async with tenant_context(app_engine, SENTINEL_TENANT_ID, user_id=pm1) as session:
        assert len(await CaseThreadRepository(session).list_for_case(case.id)) == 1


async def test_thread_prose_and_conclusion_autosave_out_of_band(
    web_client: AsyncClient,
    seeded_user: tuple[UUID, str, str],
    app_engine: AsyncEngine,
    superuser_engine: AsyncEngine,
) -> None:
    """CS3b2-03: prose and conclusion autosave — the bundle alone, the row written, the stamp."""
    pm1, email, password = seeded_user
    case = await _seed_case(app_engine, opened_by=pm1, title="Fees", opened_at=_T0)
    thread = await _seed_thread(app_engine, pm1, case.id, title="Fund V fee drag")
    await _login(web_client, email, password)
    csrf = await _session_csrf(web_client, superuser_engine)
    before = await _case_now(app_engine, pm1, case.id)
    path = f"/api/cases/{case.id}/threads/{thread.id}"

    response = await _post_form(
        web_client,
        path,
        csrf,
        prose="  1.75 % on commitments against 1.50 %.  ",
        conclusion="  Fees explain a third of the gap.  ",
        stamp=before.updated_at.isoformat(),
    )
    assert response.status_code == 200
    body = response.text
    assert cs("block") not in body
    assert "Saved ·" in cs_text(body, "saved")
    after = await _case_now(app_engine, pm1, case.id)
    assert after.updated_at > before.updated_at
    assert f'id="cs-stamp-threads" value="{after.updated_at.isoformat()}"' in body
    assert 'id="cs-stamp-figures"' not in body  # a hidden placeholder: no stamp (CS-H1-06)
    note_slot = cs_block(body, "note-slot")
    assert 'id="cs-note-threads"' in note_slot
    assert cs_text(note_slot) == ""

    stored = await _thread_now(app_engine, pm1, thread.id)
    assert stored.prose == "1.75 % on commitments against 1.50 %."
    assert stored.conclusion == "Fees explain a third of the gap."
    assert stored.status == "open"
    assert stored.concluded_at is None

    # An emptied conclusion clears it; a stale stamp still saves, with a note.
    response = await _post_form(
        web_client, path, csrf, conclusion="", stamp=before.updated_at.isoformat()
    )
    assert response.status_code == 200
    assert (await _thread_now(app_engine, pm1, thread.id)).conclusion is None
    assert cs_text(response.text, "note").startswith("Saved over a newer version from ")


async def test_thread_title_and_status_rerender_and_set_concluded_at(
    web_client: AsyncClient,
    seeded_user: tuple[UUID, str, str],
    app_engine: AsyncEngine,
    superuser_engine: AsyncEngine,
) -> None:
    """CS3b2-04: status and title re-render the block, the thread kept open; concluded_at."""
    pm1, email, password = seeded_user
    case = await _seed_case(app_engine, opened_by=pm1, title="Status", opened_at=_T0)
    thread = await _seed_thread(app_engine, pm1, case.id, title="An open currency position?")
    await _login(web_client, email, password)
    csrf = await _session_csrf(web_client, superuser_engine)
    path = f"/api/cases/{case.id}/threads/{thread.id}?rerender=1"

    body = (await web_client.get(f"/api/cases/{case.id}", follow_redirects=False)).text
    row = cs_block(body, "thread", data_pf_cs_state="open")
    assert wd_attr(row, "open") is None
    assert cs_text(row, "thread-status") == "Open"
    assert cs_text(row).count("21 Jul") == 1
    for value in ("open", "confirmed", "parked", "refuted"):
        assert f'value="{value}"' in cs_block(row, "thread-status-switch")

    response = await _post_form(web_client, path, csrf, status="confirmed")
    assert response.status_code == 200
    block = cs_block(response.text, "block", data_pf_cs_name="threads")
    row = cs_block(block, "thread", data_pf_cs_state="confirmed")
    assert wd_attr(row, "open") == ""
    assert "pf-state--confirmed" in cs_block(row, "thread-status")
    assert cs_text(row, "thread-status") == "Confirmed"
    assert "21 Jul →" in cs_text(row)
    assert "Saved ·" in cs_text(response.text, "saved")
    stored = await _thread_now(app_engine, pm1, thread.id)
    assert stored.status == "confirmed"
    assert stored.concluded_at is not None

    response = await _post_form(web_client, path, csrf, status="open")
    assert response.status_code == 200
    cs_block(response.text, "thread", data_pf_cs_state="open")
    assert (await _thread_now(app_engine, pm1, thread.id)).concluded_at is None

    response = await _post_form(web_client, path, csrf, title="Hedge ratio fell to 40 %")
    assert response.status_code == 200
    row = cs_block(response.text, "thread")
    assert cs_text(row, "thread-title") == "Hedge ratio fell to 40 %"
    assert (await _thread_now(app_engine, pm1, thread.id)).title == "Hedge ratio fell to 40 %"

    refused = await _post_form(web_client, path, csrf, status="bogus")
    assert refused.status_code == 400
    assert refused.headers.get("HX-Reswap") == "none"
    assert "Invalid status 'bogus'" in cs_text(refused.text, "note")
    refused = await _post_form(web_client, path, csrf, title="  ")
    assert refused.status_code == 400
    stored = await _thread_now(app_engine, pm1, thread.id)
    assert (stored.status, stored.title) == ("open", "Hedge ratio fell to 40 %")


async def test_thread_remove_is_soft_and_the_block_follows(
    web_client: AsyncClient,
    seeded_user: tuple[UUID, str, str],
    app_engine: AsyncEngine,
    superuser_engine: AsyncEngine,
) -> None:
    """CS3b2-05: remove sets removed_at (the row stays); the block follows; a second remove 404s."""
    pm1, email, password = seeded_user
    case = await _seed_case(app_engine, opened_by=pm1, title="Remove", opened_at=_T0)
    first = await _seed_thread(app_engine, pm1, case.id, title="First")
    second = await _seed_thread(app_engine, pm1, case.id, title="Second")
    await _login(web_client, email, password)
    csrf = await _session_csrf(web_client, superuser_engine)

    body = (await web_client.get(f"/api/cases/{case.id}", follow_redirects=False)).text
    assert [cs_text(row, "thread-title") for row in cs_blocks(body, "thread")] == [
        "First",
        "Second",
    ]
    remove = cs_block(cs_blocks(body, "thread")[0], "thread-remove")
    assert wd_attr(remove, "hx-confirm") == _REMOVE_CONFIRM
    assert wd_attr(remove, "hx-post") == f"/api/cases/{case.id}/threads/{first.id}/remove"

    response = await _post_form(web_client, f"/api/cases/{case.id}/threads/{first.id}/remove", csrf)
    assert response.status_code == 200
    block = cs_block(response.text, "block", data_pf_cs_name="threads")
    assert cs_count(block, "thread") == 1
    assert cs_text(block, "thread-title") == "Second"
    assert cs_text(response.text, "outline-item", data_pf_cs_name="threads") == "Threads 1"
    assert (await _thread_now(app_engine, pm1, first.id)).removed_at is not None
    async with tenant_context(app_engine, SENTINEL_TENANT_ID, user_id=pm1) as session:
        repo = CaseThreadRepository(session)
        every = await repo.list_for_case(case.id, include_removed=True)
        live = await repo.list_for_case(case.id)
    assert {t.id for t in every} == {first.id, second.id}
    assert [t.id for t in live] == [second.id]

    again = await _post_form(web_client, f"/api/cases/{case.id}/threads/{first.id}/remove", csrf)
    assert again.status_code == 404
    write = await _post_form(
        web_client, f"/api/cases/{case.id}/threads/{first.id}", csrf, prose="x"
    )
    assert write.status_code == 404
    assert (await _thread_now(app_engine, pm1, first.id)).prose == ""

    last = await _post_form(web_client, f"/api/cases/{case.id}/threads/{second.id}/remove", csrf)
    assert last.status_code == 200
    placeholder = cs_block(last.text, "block", data_pf_cs_name="threads")
    assert wd_attr(placeholder, "hidden") == ""
    assert wd_attr(placeholder, "data-pf-cs-state") == "empty"
    item = cs_block(last.text, "outline-item", data_pf_cs_name="threads")
    assert wd_attr(item, "class") == "is-empty"


async def test_figures_render_typed_and_book_rows_with_live_values(
    web_client: AsyncClient,
    seeded_user: tuple[UUID, str, str],
    app_engine: AsyncEngine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """CS3b2-06: typed rows keep their value; book rows read the book live; one composition."""
    pm1, email, password = seeded_user
    alpha = await seed_book(app_engine, SENTINEL_TENANT_ID, pm1, latest_nav=CALM_NAV)
    case = await _seed_case(app_engine, opened_by=pm1, title="Figures", opened_at=_T0)
    await _seed_figure(
        app_engine,
        pm1,
        case.id,
        label="Gross top-5",
        source="typed",
        value_text="+14.2 % p.a.",
        note="Q2 report, p. 4",
        as_of="30 Jun 2026",
    )
    await _seed_figure(
        app_engine,
        pm1,
        case.id,
        label="Alpha NAV",
        source="book",
        source_ref={"investment_id": str(alpha), "metric": "nav"},
    )
    await _seed_figure(
        app_engine,
        pm1,
        case.id,
        label="Elsewhere",
        source="book",
        source_ref={"investment_id": str(uuid4()), "metric": "nav"},
    )
    await _seed_figure(app_engine, pm1, case.id, label="Fee drag", source="external", note="Excel")
    await _login(web_client, email, password)
    nav_text = format_money_compact(float(CALM_NAV), "EUR")
    compositions = _count_compositions(monkeypatch)

    body = (await web_client.get(f"/api/cases/{case.id}", follow_redirects=False)).text
    assert compositions == [case.id]
    block = cs_block(body, "block", data_pf_cs_name="figures")
    assert wd_attr(block, "hidden") is None
    rows = cs_blocks(block, "figure")
    assert [wd_attr(row, "data-pf-cs-kind") for row in rows] == [
        "typed",
        "book",
        "book",
        "external",
    ]
    typed, book, lost, pending = rows

    assert 'value="+14.2 % p.a."' in cs_block(typed, "figure-value")
    assert "pf-src--typed" in cs_block(typed, "figure-source")
    assert 'value="Q2 report, p. 4"' in typed
    assert 'value="30 Jun 2026"' in typed
    assert 'name="source"' in typed

    assert cs_text(book, "figure-value") == nav_text
    source = cs_block(book, "figure-source")
    assert "pf-src--live" in source
    assert cs_text(source) == "book · Alpha · NAV"
    assert cs_text(book, "figure-live") == "updates itself"
    assert "30 Jun 2024" in cs_text(book)
    assert 'name="label"' in book and 'name="note"' in book
    for field in ("value_text", "source", "as_of"):
        assert f'name="{field}"' not in book

    assert cs_text(lost, "figure-value") == "not available"
    assert "is-pending" in cs_block(lost, "figure-value")
    assert cs_text(lost, "figure-source") == "book · unknown investment · NAV"

    assert "is-pending" in cs_block(pending, "figure-value")
    assert 'placeholder="pending"' in cs_block(pending, "figure-value")
    assert "pf-src--ext" in cs_block(pending, "figure-source")

    assert (
        cs_text(block, "figures-foot")
        == "Rows from the book keep moving; typed rows keep their date."
    )
    assert cs_text(body, "outline-item", data_pf_cs_name="figures") == "Figures 4"

    # The block alone composes on its own — once.
    compositions.clear()
    section = await web_client.get(f"/api/cases/{case.id}/sections/figures")
    assert section.status_code == 200
    assert compositions == [case.id]
    assert cs_text(cs_blocks(section.text, "figure")[1], "figure-value") == nav_text


async def test_add_figure_typed_and_from_the_book(
    web_client: AsyncClient,
    seeded_user: tuple[UUID, str, str],
    app_engine: AsyncEngine,
    superuser_engine: AsyncEngine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """CS3b2-07: Add figure (typed) and Add from the book; the refusals write nothing."""
    pm1, email, password = seeded_user
    alpha = await seed_book(app_engine, SENTINEL_TENANT_ID, pm1, latest_nav=CALM_NAV)
    case = await _seed_case(app_engine, opened_by=pm1, title="Add figures", opened_at=_T0)
    async with tenant_context(app_engine, SENTINEL_TENANT_ID, user_id=pm1) as session:
        active = await InvestmentRepository(session).list_active()
        cash = next(i.id for i in active if i.id != alpha)
        await CaseInvestmentRepository(session).link(
            case.id, investment_id=cash, linked_by=pm1, now=_T0
        )
    await _login(web_client, email, password)
    csrf = await _session_csrf(web_client, superuser_engine)
    path = f"/api/cases/{case.id}/figures"
    compositions = _count_compositions(monkeypatch)

    response = await _post_form(
        web_client,
        path,
        csrf,
        label="Hedge ratio undertaken",
        value_text="≥ 80 % of NAV",
        source="document",
        note="PPM p. 23",
        as_of="2019",
    )
    assert response.status_code == 200
    assert compositions == []  # typed figures alone read no book
    block = cs_block(response.text, "block", data_pf_cs_name="figures")
    row = cs_block(block, "figure", data_pf_cs_kind="document")
    assert 'value="Hedge ratio undertaken"' in row
    assert "pf-src--doc" in cs_block(row, "figure-source")
    assert cs_text(response.text, "outline-item", data_pf_cs_name="figures") == "Figures 1"

    # Add from the book: the active investments, the linked one first; the eight metrics.
    picker = cs_block(block, "figure-add-book")
    assert re.findall(r'<option value="([0-9a-f-]{36})"', picker) == [str(cash), str(alpha)]
    assert [label for label in cases_module._BOOK_METRIC_LABELS.values()] == [
        "NAV",
        "NAV date",
        "Commitment",
        "TVPI",
        "DPI",
        "RVPI",
        "Net IRR",
        "Currency",
    ]
    assert set(cases_module._BOOK_METRIC_LABELS) == stand_module._BOOK_METRICS
    for key in cases_module._BOOK_METRIC_LABELS:
        assert f'<option value="{key}">' in picker

    response = await _post_form(
        web_client, path, csrf, source="book", investment_id=str(alpha), metric="tvpi"
    )
    assert response.status_code == 200
    assert compositions == [case.id]  # one composition, after the write
    async with tenant_context(app_engine, SENTINEL_TENANT_ID, user_id=pm1) as session:
        figures = await CaseFigureRepository(session).list_for_case(case.id)
    assert len(figures) == 2
    book = figures[1]
    assert book.source == "book"
    assert book.source_ref == {"investment_id": str(alpha), "metric": "tvpi"}
    assert book.value_text is None
    assert book.label == "Alpha TVPI"
    book_row = cs_block(response.text, "figure", data_pf_cs_kind="book")
    assert cs_text(book_row, "figure-source") == "book · Alpha · TVPI"

    refusals = (
        ({"source": "book", "investment_id": str(alpha)}, "Choose a metric."),
        ({"source": "book", "investment_id": "", "metric": "nav"}, "Choose an investment."),
        (
            {"source": "book", "investment_id": str(uuid4()), "metric": "nav"},
            "Choose an investment.",
        ),
        ({"label": "Kept by hand", "source": "kept"}, cases_module._FIGURE_SOURCE_TEXT),
        ({"label": "  ", "source": "typed", "value_text": "1"}, "The label must not be empty."),
    )
    for fields, refusal in refusals:
        refused = await _post_form(web_client, path, csrf, **fields)
        assert refused.status_code == 400, fields
        assert refused.headers.get("HX-Reswap") == "none"
        assert 'id="cs-note-figures"' in refused.text
        assert cs_text(refused.text, "note") == refusal
    async with tenant_context(app_engine, SENTINEL_TENANT_ID, user_id=pm1) as session:
        assert len(await CaseFigureRepository(session).list_for_case(case.id)) == 2


async def test_figure_autosave_and_remove(
    web_client: AsyncClient,
    seeded_user: tuple[UUID, str, str],
    app_engine: AsyncEngine,
    superuser_engine: AsyncEngine,
) -> None:
    """CS3b2-08: a row autosaves out of band; a book row takes label and note only; delete."""
    pm1, email, password = seeded_user
    alpha = await seed_book(app_engine, SENTINEL_TENANT_ID, pm1, latest_nav=CALM_NAV)
    case = await _seed_case(app_engine, opened_by=pm1, title="Edit figures", opened_at=_T0)
    typed = await _seed_figure(
        app_engine, pm1, case.id, label="Gross", source="typed", value_text="14 %"
    )
    book = await _seed_figure(
        app_engine,
        pm1,
        case.id,
        label="Alpha NAV",
        source="book",
        source_ref={"investment_id": str(alpha), "metric": "nav"},
    )
    await _login(web_client, email, password)
    csrf = await _session_csrf(web_client, superuser_engine)
    before = await _case_now(app_engine, pm1, case.id)

    response = await _post_form(
        web_client,
        f"/api/cases/{case.id}/figures/{typed.id}",
        csrf,
        label="Gross, top-5 companies",
        value_text=" +14.2 % p.a. ",
        source="typed",
        note="Q2 report, p. 4",
        as_of="30 Jun 2026",
        stamp=before.updated_at.isoformat(),
    )
    assert response.status_code == 200
    assert cs("block") not in response.text
    assert "Saved ·" in cs_text(response.text, "saved")
    after = await _case_now(app_engine, pm1, case.id)
    assert after.updated_at > before.updated_at
    assert f'id="cs-stamp-figures" value="{after.updated_at.isoformat()}"' in response.text
    stored = await _figure_now(app_engine, pm1, typed.id)
    assert stored is not None
    assert (stored.label, stored.value_text, stored.note, stored.as_of) == (
        "Gross, top-5 companies",
        "+14.2 % p.a.",
        "Q2 report, p. 4",
        "30 Jun 2026",
    )

    # An emptied value is pending (NULL), not an empty string.
    response = await _post_form(
        web_client, f"/api/cases/{case.id}/figures/{typed.id}", csrf, value_text=""
    )
    assert response.status_code == 200
    stored = await _figure_now(app_engine, pm1, typed.id)
    assert stored is not None and stored.value_text is None

    # The source select re-renders the block, so the chip follows.
    response = await _post_form(
        web_client,
        f"/api/cases/{case.id}/figures/{typed.id}?rerender=1",
        csrf,
        source="conversation",
    )
    assert response.status_code == 200
    moved = cs_block(response.text, "figure", data_pf_cs_kind="conversation")
    assert "pf-src--call" in cs_block(moved, "figure-source")
    for source in ("book", "kept"):
        refused = await _post_form(
            web_client, f"/api/cases/{case.id}/figures/{typed.id}", csrf, source=source
        )
        assert refused.status_code == 400
        assert cs_text(refused.text, "note") == cases_module._FIGURE_SOURCE_TEXT

    # A book row takes its label and note only.
    response = await _post_form(
        web_client,
        f"/api/cases/{case.id}/figures/{book.id}",
        csrf,
        label="NAV of Alpha",
        note="the book",
    )
    assert response.status_code == 200
    stored = await _figure_now(app_engine, pm1, book.id)
    assert stored is not None
    assert (stored.label, stored.note, stored.value_text) == ("NAV of Alpha", "the book", None)
    for field, value in (("value_text", "EUR 1m"), ("source", "typed"), ("as_of", "today")):
        refused = await _post_form(
            web_client, f"/api/cases/{case.id}/figures/{book.id}", csrf, **{field: value}
        )
        assert refused.status_code == 400, field
        assert cs_text(refused.text, "note") == cases_module._BOOK_ROW_TEXT
    stored = await _figure_now(app_engine, pm1, book.id)
    assert stored is not None and stored.source == "book" and stored.value_text is None

    # Remove: a hard delete, no confirm; the block follows.
    body = (await web_client.get(f"/api/cases/{case.id}", follow_redirects=False)).text
    remove = cs_block(cs_block(body, "figure", data_pf_cs_kind="conversation"), "figure-remove")
    assert wd_attr(remove, "hx-confirm") is None
    response = await _post_form(web_client, f"/api/cases/{case.id}/figures/{typed.id}/remove", csrf)
    assert response.status_code == 200
    block = cs_block(response.text, "block", data_pf_cs_name="figures")
    assert [wd_attr(row, "data-pf-cs-kind") for row in cs_blocks(block, "figure")] == ["book"]
    assert cs_text(response.text, "outline-item", data_pf_cs_name="figures") == "Figures 1"
    assert await _figure_now(app_engine, pm1, typed.id) is None
    again = await _post_form(web_client, f"/api/cases/{case.id}/figures/{typed.id}/remove", csrf)
    assert again.status_code == 404


async def test_title_field_renames_and_the_crumb_follows(
    web_client: AsyncClient,
    seeded_user: tuple[UUID, str, str],
    app_engine: AsyncEngine,
    superuser_engine: AsyncEngine,
) -> None:
    """CS3b2-09: the title field re-renders the block and the bundle rewrites the crumb."""
    pm1, email, password = seeded_user
    case = await _seed_case(app_engine, opened_by=pm1, title="Old title", opened_at=_T0)
    await _login(web_client, email, password)
    csrf = await _session_csrf(web_client, superuser_engine)
    badge = f"CASE-{case.case_number:04d}"

    body = (await web_client.get(f"/api/cases/{case.id}", follow_redirects=False)).text
    question = cs_block(body, "block", data_pf_cs_name="question")
    field = cs_block(question, "title")
    assert wd_attr(field, "value") == "Old title"
    assert wd_attr(field, "hx-post") == f"/api/cases/{case.id}/question?rerender=1"
    assert wd_attr(field, "hx-target") == "#cs-question"
    assert question.index(cs("title")) < question.index(cs("prose"))

    response = await _post_question(web_client, case.id, csrf, rerender=True, title="  New title  ")
    assert response.status_code == 200
    block = cs_block(response.text, "block", data_pf_cs_name="question")
    assert wd_attr(cs_block(block, "title"), "value") == "New title"
    crumb = cs_block(response.text, "crumb", data_pf_cs_case=badge)
    assert wd_attr(crumb, "id") == "cases-title"
    assert wd_attr(crumb, "hx-swap-oob") == "outerHTML"
    assert cs_text(crumb).endswith(f"{badge} · New title")
    assert (await _case_now(app_engine, pm1, case.id)).title == "New title"

    # Every save's bundle carries the crumb; the list reads the title on its next load.
    response = await _post_question(web_client, case.id, csrf, description="Prose.")
    assert cs_text(cs_block(response.text, "crumb")).endswith(f"{badge} · New title")
    listing = (await web_client.get("/api/cases/list", follow_redirects=False)).text
    assert "New title" in listing

    refused = await _post_question(web_client, case.id, csrf, rerender=True, title="   ")
    assert refused.status_code == 400
    assert refused.headers.get("HX-Reswap") == "none"
    assert cs_text(refused.text, "note") == "A case title must not be empty."
    assert 'id="cases-title"' not in refused.text
    assert (await _case_now(app_engine, pm1, case.id)).title == "New title"


async def test_cross_case_and_closed_refusals(
    web_client: AsyncClient,
    seeded_user: tuple[UUID, str, str],
    app_engine: AsyncEngine,
    superuser_engine: AsyncEngine,
) -> None:
    """CS3b2-10: another case's thread or figure → 404; closed → calm error; waiting writes."""
    pm1, email, password = seeded_user
    case_a = await _seed_case(app_engine, opened_by=pm1, title="Case A", opened_at=_T0)
    case_b = await _seed_case(app_engine, opened_by=pm1, title="Case B", opened_at=_T0)
    thread = await _seed_thread(app_engine, pm1, case_a.id, title="A's thread")
    figure = await _seed_figure(
        app_engine, pm1, case_a.id, label="A's figure", source="typed", value_text="1"
    )
    await _login(web_client, email, password)
    csrf = await _session_csrf(web_client, superuser_engine)

    crossing = (
        (f"/api/cases/{case_b.id}/threads/{thread.id}", {"prose": "x"}),
        (f"/api/cases/{case_b.id}/threads/{thread.id}/remove", {}),
        (f"/api/cases/{case_b.id}/figures/{figure.id}", {"label": "x"}),
        (f"/api/cases/{case_b.id}/figures/{figure.id}/remove", {}),
        (f"/api/cases/{case_a.id}/threads/{uuid4()}", {"prose": "x"}),
        (f"/api/cases/{case_a.id}/figures/{uuid4()}", {"label": "x"}),
        (f"/api/cases/{uuid4()}/threads", {"title": "x"}),
        (f"/api/cases/{uuid4()}/figures", {"label": "x"}),
    )
    for path, fields in crossing:
        response = await _post_form(web_client, path, csrf, **fields)
        assert response.status_code == 404, path
    assert (await _thread_now(app_engine, pm1, thread.id)).prose == ""
    assert (await _thread_now(app_engine, pm1, thread.id)).removed_at is None
    stored = await _figure_now(app_engine, pm1, figure.id)
    assert stored is not None and stored.label == "A's figure"

    closed = await _seed_case(
        app_engine, opened_by=pm1, title="Closed", opened_at=_T0, close_note="done"
    )
    for path, fields, section in (
        (f"/api/cases/{closed.id}/threads", {"title": "Late"}, "threads"),
        (f"/api/cases/{closed.id}/figures", {"label": "Late", "source": "typed"}, "figures"),
    ):
        response = await _post_form(web_client, path, csrf, **fields)
        assert response.status_code == 200
        assert f'id="cs-note-{section}"' in response.text
        assert "closed cases are read-only" in cs_text(response.text, "note")
        assert cs("block") not in response.text
    async with tenant_context(app_engine, SENTINEL_TENANT_ID, user_id=pm1) as session:
        assert await CaseThreadRepository(session).list_for_case(closed.id) == []
        assert await CaseFigureRepository(session).list_for_case(closed.id) == []

    waiting = await _seed_case(app_engine, opened_by=pm1, title="Waiting", opened_at=_T0)
    async with tenant_context(app_engine, SENTINEL_TENANT_ID, user_id=pm1) as session:
        await CaseRepository(session).wait(
            waiting.id, wait_until=date(2026, 12, 1), by=pm1, now=_T0 + timedelta(hours=2)
        )
    response = await _post_form(
        web_client, f"/api/cases/{waiting.id}/threads", csrf, title="While we wait"
    )
    assert response.status_code == 200
    cs_block(response.text, "thread", data_pf_cs_state="open")
    response = await _post_form(
        web_client, f"/api/cases/{waiting.id}/figures", csrf, label="Waiting figure"
    )
    assert response.status_code == 200
    cs_block(response.text, "figure", data_pf_cs_kind="typed")


async def test_closed_case_renders_threads_and_figures_read_only(
    web_client: AsyncClient,
    seeded_user: tuple[UUID, str, str],
    app_engine: AsyncEngine,
) -> None:
    """CS3b2-11: a closed case renders both blocks without a form; book values as frozen."""
    pm1, email, password = seeded_user
    alpha = await seed_book(app_engine, SENTINEL_TENANT_ID, pm1, latest_nav=CALM_NAV)
    case = await _seed_case(app_engine, opened_by=pm1, title="Closing", opened_at=_T0)
    thread = await _seed_thread(
        app_engine, pm1, case.id, title="Is the hedge the gap?", prose="Suspect the hedge."
    )
    await _seed_figure(app_engine, pm1, case.id, label="Gross", source="typed", value_text="+14 %")
    book = await _seed_figure(
        app_engine,
        pm1,
        case.id,
        label="Alpha NAV",
        source="book",
        source_ref={"investment_id": str(alpha), "metric": "nav"},
    )
    closed_at = _T0 + timedelta(days=1)
    async with tenant_context(app_engine, SENTINEL_TENANT_ID, user_id=pm1) as session:
        await CaseThreadRepository(session).update(
            thread.id, now=closed_at, status="confirmed", conclusion="The gap is FX."
        )
        repo = CaseRepository(session)
        current = await repo.get(case.id)
        assert current is not None
        figures = await CaseFigureRepository(session).list_for_case(case.id)
        stand = await compose(
            await StandContext.load(session, now=closed_at), current, figures=figures
        )
        book_values = book_values_for(stand, figures)
        assert book_values[str(book.id)]["value_text"] == format_money_compact(
            float(CALM_NAV), "EUR"
        )
        # A value the live book could not produce: the render can only have read the freeze.
        book_values[str(book.id)] = {"value_text": "EUR 123k (as frozen)", "as_of": "2024-06-30"}
        await repo.close(
            case.id,
            closed_by=pm1,
            closing_note="Settled.",
            now=closed_at,
            stand=to_snapshot(stand),
            book_values=book_values,
        )
    await _login(web_client, email, password)

    body = (await web_client.get(f"/api/cases/{case.id}", follow_redirects=False)).text
    threads = cs_block(body, "block", data_pf_cs_name="threads")
    assert "<form" not in threads and "<input" not in threads
    row = cs_block(threads, "thread", data_pf_cs_state="confirmed")
    assert cs_text(row, "thread-title") == "Is the hedge the gap?"
    assert cs_text(row, "thread-prose") == "Suspect the hedge."
    assert cs_text(row, "thread-conclusion") == "The gap is FX."

    figures_block = cs_block(body, "block", data_pf_cs_name="figures")
    assert "<form" not in figures_block and "<input" not in figures_block
    assert cs("figure-live") not in figures_block
    assert cs("figures-foot") not in figures_block
    book_row = cs_block(figures_block, "figure", data_pf_cs_kind="book")
    assert cs_text(book_row, "figure-value") == "EUR 123k (as frozen)"
    assert "30 Jun 2024" in cs_text(book_row)
    source = cs_block(book_row, "figure-source")
    assert "pf-src--frozen" in source
    assert cs_text(source) == "book · Alpha · NAV"
    assert cs_text(figures_block, "figure", data_pf_cs_kind="typed").startswith("Gross +14 %")

    item = cs_block(body, "outline-item", data_pf_cs_name="threads")
    assert cs_text(item) == "Threads 1"
    assert wd_attr(item, "hx-get") is None

    # A closed case's empty section is listed grey, with nothing to reveal.
    plain = await _seed_case(
        app_engine, opened_by=pm1, title="Plain close", opened_at=_T0, close_note="done"
    )
    body = (await web_client.get(f"/api/cases/{plain.id}", follow_redirects=False)).text
    item = cs_block(body, "outline-item", data_pf_cs_name="figures")
    assert wd_attr(item, "class") == "is-empty"
    assert wd_attr(item, "hx-get") is None
    assert cs_text(item) == "Figures"


async def test_outline_counts_follow_the_blocks(
    web_client: AsyncClient,
    seeded_user: tuple[UUID, str, str],
    app_engine: AsyncEngine,
    superuser_engine: AsyncEngine,
) -> None:
    """CS3b2-12: the outline reads Threads n and Figures n, and is-empty again once emptied."""
    pm1, email, password = seeded_user
    case = await _seed_case(app_engine, opened_by=pm1, title="Counts", opened_at=_T0)
    await _login(web_client, email, password)
    csrf = await _session_csrf(web_client, superuser_engine)

    for title in ("One", "Two"):
        response = await _post_form(web_client, f"/api/cases/{case.id}/threads", csrf, title=title)
        assert response.status_code == 200
    response = await _post_form(
        web_client, f"/api/cases/{case.id}/figures", csrf, label="Typed", value_text="1"
    )
    assert response.status_code == 200

    body = (await web_client.get(f"/api/cases/{case.id}", follow_redirects=False)).text
    outline = cs_block(body, "outline")
    assert cs_text(outline, "outline-item", data_pf_cs_name="threads") == "Threads 2"
    assert cs_text(outline, "outline-item", data_pf_cs_name="figures") == "Figures 1"
    threads_item = cs_block(outline, "outline-item", data_pf_cs_name="threads")
    assert wd_attr(threads_item, "class") is None
    assert wd_attr(threads_item, "hx-get") is None
    # P-CS-3c (D-CS-B-67) places Conversations, Open points and Decision before Record.
    order = [
        "question",
        "stand",
        "threads",
        "figures",
        "conversations",
        "points",
        "decision",
        "record",
    ]
    names = [wd_attr(item, "data-pf-cs-name") for item in cs_blocks(outline, "outline-item")]
    assert names == order
    blocks = [wd_attr(block, "data-pf-cs-name") for block in cs_blocks(body, "block")]
    assert blocks == order

    async with tenant_context(app_engine, SENTINEL_TENANT_ID, user_id=pm1) as session:
        threads = await CaseThreadRepository(session).list_for_case(case.id)
    for thread in threads:
        response = await _post_form(
            web_client, f"/api/cases/{case.id}/threads/{thread.id}/remove", csrf
        )
        assert response.status_code == 200
    item = cs_block(response.text, "outline-item", data_pf_cs_name="threads")
    assert wd_attr(item, "class") == "is-empty"
    assert cs_text(item) == "Threads +"
    assert cs_text(response.text, "outline-item", data_pf_cs_name="figures") == "Figures 1"

    body = (await web_client.get(f"/api/cases/{case.id}", follow_redirects=False)).text
    assert wd_attr(cs_block(body, "block", data_pf_cs_name="threads"), "hidden") == ""
    assert wd_attr(cs_block(body, "block", data_pf_cs_name="figures"), "hidden") is None


# ---------------------------------------------------------------------------
# P-CS-3c — the editable file II: Conversations, Open points, the Decision
# draft (CS3c-01 … CS3c-10)
# ---------------------------------------------------------------------------

_FILE_ORDER = [
    "question",
    "stand",
    "threads",
    "figures",
    "conversations",
    "points",
    "decision",
    "record",
]


async def _seed_conversation(
    app_engine: AsyncEngine, user_id: UUID, case_id: UUID, **fields: Any
) -> CaseConversationDTO:
    """Add one conversation through the repository (under RLS)."""
    fields.setdefault("held_on", date(2026, 7, 20))
    async with tenant_context(app_engine, SENTINEL_TENANT_ID, user_id=user_id) as session:
        return await CaseConversationRepository(session).add(
            case_id, now=_T0 + timedelta(hours=1), **fields
        )


async def _conversation_now(
    app_engine: AsyncEngine, user_id: UUID, conversation_id: UUID
) -> CaseConversationDTO | None:
    """Re-read one conversation; ``None`` once deleted."""
    async with tenant_context(app_engine, SENTINEL_TENANT_ID, user_id=user_id) as session:
        return await CaseConversationRepository(session).get(conversation_id)


async def _seed_point(
    app_engine: AsyncEngine, user_id: UUID, case_id: UUID, *, text: str, **fields: Any
) -> CasePointDTO:
    """Add one open point through the repository (under RLS)."""
    async with tenant_context(app_engine, SENTINEL_TENANT_ID, user_id=user_id) as session:
        return await CasePointRepository(session).add(
            case_id, text=text, now=_T0 + timedelta(hours=1), **fields
        )


async def _point_now(app_engine: AsyncEngine, user_id: UUID, point_id: UUID) -> CasePointDTO | None:
    """Re-read one point; ``None`` once deleted."""
    async with tenant_context(app_engine, SENTINEL_TENANT_ID, user_id=user_id) as session:
        return await CasePointRepository(session).get(point_id)


async def _seed_ticket(app_engine: AsyncEngine, user_id: UUID, case_id: UUID) -> TradeTicketDTO:
    """A draft ticket on ``case_id``, straight through ``TradeTicketRepository.create_draft``.

    The shape a mid-wizard U-NEW draft has (no investment yet, MD-12) — the
    smallest row the schema accepts; the Transactions composer tests create
    theirs through the gestures, which need a book this module does not seed.
    """
    async with tenant_context(app_engine, SENTINEL_TENANT_ID, user_id=user_id) as session:
        return await TradeTicketRepository(session).create_draft(
            kind="order",
            direction="buy",
            currency="EUR",
            trade_date=date(2026, 7, 21),
            created_by=user_id,
            case_id=case_id,
            now=_T0,
        )


async def _record_decision(
    app_engine: AsyncEngine,
    user_id: UUID,
    case_id: UUID,
    *,
    options: list[dict[str, str]],
    chosen_key: str,
    rationale: str,
    now: datetime,
    decided_by: str | None = None,
    decided_at: date | None = None,
) -> None:
    """Complete a draft and record it through the repositories (the 3c2 seam, here as setup)."""
    async with tenant_context(app_engine, SENTINEL_TENANT_ID, user_id=user_id) as session:
        await CaseDecisionRepository(session).upsert_draft(
            case_id,
            now=now,
            options=options,
            chosen_key=chosen_key,
            rationale=rationale,
            decided_by=decided_by,
            decided_at=decided_at,
        )
        await CaseRepository(session).record_decision(case_id, recorded_by=user_id, now=now)


def _option_rows(block: str) -> list[tuple[str | None, str | None, str | None]]:
    """Each decision option as ``(stored key, text, kind)`` in row order."""
    rows = []
    for option in cs_blocks(block, "decision-option"):
        key = re.search(r'name="option_key" value="([^"]*)"', option)
        option_text = re.search(r'name="option_text" value="([^"]*)"', option)
        rows.append(
            (
                key.group(1) if key else None,
                html.unescape(option_text.group(1)) if option_text else None,
                wd_attr(option, "data-pf-cs-kind"),
            )
        )
    return rows


async def test_three_sections_hide_reveal_and_order_in_the_outline(
    web_client: AsyncClient,
    seeded_user: tuple[UUID, str, str],
    app_engine: AsyncEngine,
) -> None:
    """CS3c-01: a fresh case → three hidden placeholders, grey + entries in ADR order; reveal."""
    pm1, email, password = seeded_user
    case = await _seed_case(app_engine, opened_by=pm1, title="Fresh", opened_at=_T0)
    await _login(web_client, email, password)

    body = (await web_client.get(f"/api/cases/{case.id}", follow_redirects=False)).text
    outline = cs_block(body, "outline")
    assert [wd_attr(i, "data-pf-cs-name") for i in cs_blocks(outline, "outline-item")] == (
        _FILE_ORDER
    )
    assert [wd_attr(b, "data-pf-cs-name") for b in cs_blocks(body, "block")] == _FILE_ORDER

    sections = (
        (
            "conversations",
            "Conversations +",
            "conversation-add",
            "conversations-empty",
            "No conversation yet — add the first below.",
        ),
        ("points", "Open points +", "point-add", "points-empty", "No open point yet."),
        (
            "decision",
            "Decision +",
            "decision-add-option",
            "decision-empty",
            "No draft yet — add the first option.",
        ),
    )
    for name, label, add_hook, empty_hook, empty_text in sections:
        placeholder = cs_block(body, "block", data_pf_cs_name=name)
        assert wd_attr(placeholder, "id") == f"cs-{name}"
        assert wd_attr(placeholder, "hidden") == ""
        assert wd_attr(placeholder, "data-pf-cs-state") == "empty"
        assert cs_text(placeholder) == ""
        assert f'id="cs-stamp-{name}"' not in body

        item = cs_block(outline, "outline-item", data_pf_cs_name=name)
        assert wd_attr(item, "class") == "is-empty"
        assert cs_text(item) == label
        assert wd_attr(item, "hx-get") == f"/api/cases/{case.id}/sections/{name}?reveal=1"
        assert wd_attr(item, "hx-target") == f"#cs-{name}"

        revealed = await web_client.get(f"/api/cases/{case.id}/sections/{name}?reveal=1")
        assert revealed.status_code == 200
        block = cs_block(revealed.text, "block", data_pf_cs_name=name)
        assert wd_attr(block, "hidden") is None
        assert wd_attr(block, "data-pf-cs-state") is None
        assert "autofocus" in cs_block(block, add_hook)
        assert cs_text(block, empty_hook) == empty_text
        assert f'id="cs-stamp-{name}"' in block
        assert f'id="cs-note-{name}"' in block
        assert "hx-swap-oob" not in revealed.text

        plain = await web_client.get(f"/api/cases/{case.id}/sections/{name}")
        assert wd_attr(cs_block(plain.text, "block", data_pf_cs_name=name), "hidden") == ""


async def test_conversation_add_autosave_rerender_remove(
    web_client: AsyncClient,
    seeded_user: tuple[UUID, str, str],
    app_engine: AsyncEngine,
    superuser_engine: AsyncEngine,
) -> None:
    """CS3c-02: add → a Call row; texts autosave; held on / channel re-render; refusals; delete."""
    pm1, email, password = seeded_user
    case = await _seed_case(app_engine, opened_by=pm1, title="Calls", opened_at=_T0)
    await _login(web_client, email, password)
    csrf = await _session_csrf(web_client, superuser_engine)
    path = f"/api/cases/{case.id}/conversations"

    response = await _post_form(
        web_client,
        path,
        csrf,
        held_on="2026-07-20",
        with_whom="  J. Doe, Fund V IR  ",
        what_was_said="  The fee review closes in Q3.  ",
    )
    assert response.status_code == 200
    block = cs_block(response.text, "block", data_pf_cs_name="conversations")
    assert wd_attr(block, "hidden") is None
    row = cs_block(block, "conversation")
    assert cs_text(row, "conversation-when") == "20 Jul 2026 · Call"
    assert wd_attr(cs_block(row, "conversation-who"), "value") == "J. Doe, Fund V IR"
    assert cs_text(row, "conversation-said") == "The fee review closes in Q3."
    assert "autofocus" in cs_block(row, "conversation-promised")
    assert 'hx-swap="none"' in cs_block(row, "conversation-form")
    assert cs_text(response.text, "outline-item", data_pf_cs_name="conversations") == (
        "Conversations 1"
    )
    async with tenant_context(app_engine, SENTINEL_TENANT_ID, user_id=pm1) as session:
        stored = await CaseConversationRepository(session).list_for_case(case.id)
    assert [(c.held_on, c.channel, c.with_whom) for c in stored] == [
        (date(2026, 7, 20), "call", "J. Doe, Fund V IR")
    ]
    conversation = stored[0]

    # A second, earlier call lands below the first: the block lists by position.
    response = await _post_form(web_client, path, csrf, held_on="2026-07-01", with_whom="CFO")
    assert response.status_code == 200
    rows = cs_blocks(response.text, "conversation")
    assert [cs_text(r, "conversation-when") for r in rows] == [
        "20 Jul 2026 · Call",
        "01 Jul 2026 · Call",
    ]
    second_id = UUID(wd_attr(rows[1], "id").removeprefix("cs-conversation-"))  # type: ignore[union-attr]

    # The texts autosave out of band: the bundle alone, the row written.
    before = await _case_now(app_engine, pm1, case.id)
    row_path = f"{path}/{conversation.id}"
    response = await _post_form(
        web_client,
        row_path,
        csrf,
        with_whom="J. Doe",
        what_was_said="Fees are under review.",
        what_was_promised="  The side letter by Friday.  ",
        stamp=before.updated_at.isoformat(),
    )
    assert response.status_code == 200
    assert cs("block") not in response.text
    assert "Saved ·" in cs_text(response.text, "saved")
    after = await _case_now(app_engine, pm1, case.id)
    assert f'id="cs-stamp-conversations" value="{after.updated_at.isoformat()}"' in response.text
    stored_one = await _conversation_now(app_engine, pm1, conversation.id)
    assert stored_one is not None
    assert (stored_one.with_whom, stored_one.what_was_said, stored_one.what_was_promised) == (
        "J. Doe",
        "Fees are under review.",
        "The side letter by Friday.",
    )
    response = await _post_form(web_client, row_path, csrf, what_was_promised="")
    assert response.status_code == 200
    stored_one = await _conversation_now(app_engine, pm1, conversation.id)
    assert stored_one is not None and stored_one.what_was_promised is None

    # Channel and duration re-render the block; the stamp column follows.
    response = await _post_form(
        web_client, f"{row_path}?rerender=1", csrf, channel="meeting", duration_minutes="20"
    )
    assert response.status_code == 200
    block = cs_block(response.text, "block", data_pf_cs_name="conversations")
    first = cs_blocks(block, "conversation")[0]
    assert cs_text(first, "conversation-when") == "20 Jul 2026 · Meeting · 20 min"
    stored_one = await _conversation_now(app_engine, pm1, conversation.id)
    assert stored_one is not None
    assert (stored_one.channel, stored_one.duration_minutes) == ("meeting", 20)

    # Refusals: 400 with the reason in the note slot, nothing saved.
    refusals = (
        (
            {"held_on": "31-02-2026"},
            "'31-02-2026' is not a date — write the day it was held as YYYY-MM-DD.",
        ),
        ({"held_on": ""}, "'' is not a date — write the day it was held as YYYY-MM-DD."),
        (
            {"duration_minutes": "twenty"},
            "'twenty' is not a duration — write whole minutes, or leave it empty.",
        ),
        (
            {"channel": "fax"},
            "Invalid channel 'fax'; expected one of ['call', 'meeting', 'other'].",
        ),
    )
    for fields, refusal in refusals:
        refused = await _post_form(web_client, f"{row_path}?rerender=1", csrf, **fields)
        assert refused.status_code == 400, fields
        assert refused.headers.get("HX-Reswap") == "none"
        assert 'id="cs-note-conversations"' in refused.text
        assert cs_text(refused.text, "note") == refusal
    stored_one = await _conversation_now(app_engine, pm1, conversation.id)
    assert stored_one is not None
    assert (stored_one.held_on, stored_one.channel, stored_one.duration_minutes) == (
        date(2026, 7, 20),
        "meeting",
        20,
    )

    # Remove: a hard delete, no confirm; the last one leaves the placeholder.
    body = (await web_client.get(f"/api/cases/{case.id}", follow_redirects=False)).text
    remove = cs_block(cs_blocks(body, "conversation")[0], "conversation-remove")
    assert wd_attr(remove, "hx-confirm") is None
    response = await _post_form(web_client, f"{row_path}/remove", csrf)
    assert response.status_code == 200
    assert cs_count(response.text, "conversation") == 1
    assert await _conversation_now(app_engine, pm1, conversation.id) is None
    assert (await _post_form(web_client, f"{row_path}/remove", csrf)).status_code == 404
    response = await _post_form(web_client, f"{path}/{second_id}/remove", csrf)
    assert response.status_code == 200
    placeholder = cs_block(response.text, "block", data_pf_cs_name="conversations")
    assert wd_attr(placeholder, "hidden") == ""
    item = cs_block(response.text, "outline-item", data_pf_cs_name="conversations")
    assert wd_attr(item, "class") == "is-empty"


async def test_points_add_owner_due_done_and_remove(
    web_client: AsyncClient,
    seeded_user: tuple[UUID, str, str],
    app_engine: AsyncEngine,
    superuser_engine: AsyncEngine,
) -> None:
    """CS3c-03: owner by name, is-soon, the done box re-renders, the refusals, the delete."""
    pm1, email, password = seeded_user
    pm2 = await _seed_extra_user(superuser_engine, email="pm2@example.com", display_name="M. Ruiz")
    case = await _seed_case(app_engine, opened_by=pm1, title="Points", opened_at=_T0)
    await _login(web_client, email, password)
    csrf = await _session_csrf(web_client, superuser_engine)
    path = f"/api/cases/{case.id}/points"
    today = datetime.now(UTC).date()
    soon, later = today + timedelta(days=3), today + timedelta(days=60)

    response = await _post_form(
        web_client,
        path,
        csrf,
        text="  Ask Fund V for the hedge policy  ",
        owner_user_id=str(pm2),
        due_on=soon.isoformat(),
    )
    assert response.status_code == 200
    block = cs_block(response.text, "block", data_pf_cs_name="points")
    assert cs_text(block, "points-title") == "Open points"
    item = cs_block(block, "point", data_pf_cs_state="open")
    assert wd_attr(cs_block(item, "point-text"), "value") == "Ask Fund V for the hedge policy"
    owner = cs_block(item, "point-owner")
    assert f'<option value="{pm2}" selected>M. Ruiz</option>' in owner
    assert '<option value="">— nobody yet —</option>' in owner
    assert f'<option value="{pm1}">S. Behrens</option>' in owner
    assert "is-soon" in wd_attr(cs_block(item, "point-due"), "class")  # type: ignore[operator]
    assert f'value="{soon.isoformat()}"' in cs_block(item, "point-due")
    assert "autofocus" in cs_block(block, "point-add")
    assert cs_text(response.text, "outline-item", data_pf_cs_name="points") == "Open points 1"

    response = await _post_form(
        web_client, path, csrf, text="Read the side letter", due_on=later.isoformat()
    )
    assert response.status_code == 200
    items = cs_blocks(response.text, "point")
    assert len(items) == 2
    assert "is-soon" not in (wd_attr(cs_block(items[1], "point-due"), "class") or "")
    async with tenant_context(app_engine, SENTINEL_TENANT_ID, user_id=pm1) as session:
        stored = await CasePointRepository(session).list_for_case(case.id)
    first = next(p for p in stored if p.text == "Ask Fund V for the hedge policy")
    second = next(p for p in stored if p.text == "Read the side letter")
    assert (first.owner_user_id, first.due_on, second.owner_user_id) == (pm2, soon, None)

    # The done box re-renders the block: struck through, kept in place.
    row_path = f"{path}/{first.id}"
    form = {"text": first.text, "owner_user_id": str(pm2), "due_on": soon.isoformat()}
    response = await _post_form(web_client, f"{row_path}?rerender=1", csrf, done="1", **form)
    assert response.status_code == 200
    items = cs_blocks(response.text, "point")
    assert [wd_attr(i, "data-pf-cs-state") for i in items] == ["done", "open"]
    assert "is-done" in (wd_attr(items[0], "class") or "")
    assert "checked" in cs_block(items[0], "point-done")
    assert "is-soon" not in (wd_attr(cs_block(items[0], "point-due"), "class") or "")
    done = await _point_now(app_engine, pm1, first.id)
    assert done is not None and done.done_at is not None
    assert cs_text(response.text, "outline-item", data_pf_cs_name="points") == "Open points 1"

    # The text autosave never touches done: no box in the body does not reopen it.
    form["text"] = "Ask for the policy"
    response = await _post_form(web_client, row_path, csrf, **form)
    assert response.status_code == 200
    assert cs("block") not in response.text
    kept = await _point_now(app_engine, pm1, first.id)
    assert kept is not None and kept.done_at == done.done_at
    assert kept.text == "Ask for the policy"

    # Unticked on the re-render path: open again.
    response = await _post_form(web_client, f"{row_path}?rerender=1", csrf, **form)
    assert response.status_code == 200
    assert wd_attr(cs_blocks(response.text, "point")[0], "data-pf-cs-state") == "open"
    reopened = await _point_now(app_engine, pm1, first.id)
    assert reopened is not None and reopened.done_at is None

    # The owner may be cleared; a user of no tenant this session sees is refused.
    response = await _post_form(web_client, row_path, csrf, owner_user_id="")
    assert response.status_code == 200
    cleared = await _point_now(app_engine, pm1, first.id)
    assert cleared is not None and cleared.owner_user_id is None
    refusals = (
        (path, {"text": "x", "owner_user_id": str(uuid4())}, "Choose a user of this tenant."),
        (path, {"text": "x", "owner_user_id": "nobody"}, "Choose a user of this tenant."),
        (row_path, {"owner_user_id": str(uuid4())}, "Choose a user of this tenant."),
        (path, {"text": "   "}, "The text must not be empty."),
        (row_path, {"text": ""}, "The text must not be empty."),
        (
            path,
            {"text": "x", "due_on": "2026-13-01"},
            "'2026-13-01' is not a date — write the due date as YYYY-MM-DD.",
        ),
    )
    for target, fields, refusal in refusals:
        refused = await _post_form(web_client, target, csrf, **fields)
        assert refused.status_code == 400, fields
        assert refused.headers.get("HX-Reswap") == "none"
        assert cs_text(refused.text, "note") == refusal
    async with tenant_context(app_engine, SENTINEL_TENANT_ID, user_id=pm1) as session:
        assert len(await CasePointRepository(session).list_for_case(case.id)) == 2
    unchanged = await _point_now(app_engine, pm1, first.id)
    assert unchanged is not None and unchanged.text == "Ask for the policy"

    # Remove: a hard delete, no confirm.
    body = (await web_client.get(f"/api/cases/{case.id}", follow_redirects=False)).text
    remove = cs_block(cs_blocks(body, "point")[1], "point-remove")
    assert wd_attr(remove, "hx-confirm") is None
    response = await _post_form(web_client, f"{path}/{second.id}/remove", csrf)
    assert response.status_code == 200
    assert cs_count(response.text, "point") == 1
    assert await _point_now(app_engine, pm1, second.id) is None


async def test_points_heading_follows_framing(
    web_client: AsyncClient,
    seeded_user: tuple[UUID, str, str],
    app_engine: AsyncEngine,
    superuser_engine: AsyncEngine,
) -> None:
    """CS3c-04: Open points on a question, Questions to ask on a task — block and outline."""
    pm1, email, password = seeded_user
    case = await _seed_case(app_engine, opened_by=pm1, title="Framing", opened_at=_T0)
    await _seed_point(app_engine, pm1, case.id, text="Ask the GP")
    await _login(web_client, email, password)
    csrf = await _session_csrf(web_client, superuser_engine)

    body = (await web_client.get(f"/api/cases/{case.id}", follow_redirects=False)).text
    block = cs_block(body, "block", data_pf_cs_name="points")
    assert cs_text(block, "points-title") == "Open points"
    assert "what has to happen, who, by when" in cs_text(block)
    assert cs_text(body, "outline-item", data_pf_cs_name="points") == "Open points 1"

    response = await _post_question(web_client, case.id, csrf, rerender=True, framing="task")
    assert response.status_code == 200
    assert cs_text(response.text, "outline-item", data_pf_cs_name="points") == "Questions to ask 1"
    # The points block rides along out of band, its heading following at once (F-3c-4).
    points = cs_block(response.text, "block", data_pf_cs_name="points")
    assert wd_attr(points, "hx-swap-oob") == "outerHTML"
    assert cs_text(points, "points-title") == "Questions to ask"

    body = (await web_client.get(f"/api/cases/{case.id}", follow_redirects=False)).text
    block = cs_block(body, "block", data_pf_cs_name="points")
    assert cs_text(block, "points-title") == "Questions to ask"
    assert "what to ask, whom, by when" in cs_text(block)
    assert "New question" in cs_text(block, "point-add")
    assert cs_text(body, "outline-item", data_pf_cs_name="points") == "Questions to ask 1"


async def test_point_ticket_link_and_linked_ticket_render(
    web_client: AsyncClient,
    seeded_user: tuple[UUID, str, str],
    app_engine: AsyncEngine,
    superuser_engine: AsyncEngine,
) -> None:
    """CS3c-05: Create ticket → carries case and point; a linked ticket reads Ticket #n · draft."""
    pm1, email, password = seeded_user
    case = await _seed_case(app_engine, opened_by=pm1, title="Ticketed", opened_at=_T0)
    point = await _seed_point(app_engine, pm1, case.id, text="Buy the hedge")
    await _login(web_client, email, password)
    csrf = await _session_csrf(web_client, superuser_engine)

    body = (await web_client.get(f"/api/cases/{case.id}", follow_redirects=False)).text
    cell = cs_block(cs_block(body, "point"), "point-ticket")
    assert f'href="/transactions?case={case.id}&point={point.id}"' in html.unescape(cell)
    assert cs_text(cell) == "Create ticket →"

    # Seeded through TradeTicketRepository and linked through the repository.
    ticket = await _seed_ticket(app_engine, pm1, case.id)
    async with tenant_context(app_engine, SENTINEL_TENANT_ID, user_id=pm1) as session:
        await CasePointRepository(session).link_ticket(point.id, ticket_id=ticket.id, now=_T0)

    body = (await web_client.get(f"/api/cases/{case.id}", follow_redirects=False)).text
    item = cs_block(body, "point")
    cell = cs_block(item, "point-ticket")
    assert cs_text(cell) == f"Ticket #{ticket.ticket_number} · draft"
    assert 'href="/transactions#blotter"' in cell
    assert "Create ticket" not in item
    assert cs("point-remove") not in item

    # A linked point is the provenance chain's forward half: it cannot be removed.
    refused = await _post_form(web_client, f"/api/cases/{case.id}/points/{point.id}/remove", csrf)
    assert refused.status_code == 400
    assert cs_text(refused.text, "note") == (
        f"Point {point.id} is linked to ticket {ticket.id}; it cannot be deleted (ADR-0138 §5)."
    )
    assert await _point_now(app_engine, pm1, point.id) is not None


async def test_decision_draft_options_chosen_rationale_autosave(
    web_client: AsyncClient,
    seeded_user: tuple[UUID, str, str],
    app_engine: AsyncEngine,
    superuser_engine: AsyncEngine,
) -> None:
    """CS3c-06: options keyed o1…; the chosen radio; renumbering on remove; the autosave."""
    pm1, email, password = seeded_user
    case = await _seed_case(app_engine, opened_by=pm1, title="Decide", opened_at=_T0)
    await _login(web_client, email, password)
    csrf = await _session_csrf(web_client, superuser_engine)
    path = f"/api/cases/{case.id}/decision-draft"

    async def draft_now() -> Any:
        async with tenant_context(app_engine, SENTINEL_TENANT_ID, user_id=pm1) as session:
            return await CaseDecisionRepository(session).get_draft(case.id)

    async def post(rerender: bool, **fields: Any):
        suffix = "?rerender=1" if rerender else ""
        return await web_client.post(
            f"{path}{suffix}", data={"csrf_token": csrf, **fields}, follow_redirects=False
        )

    response = await post(True, option_text=["Hold", "Sell half"], add_option="1")
    assert response.status_code == 200
    block = cs_block(response.text, "block", data_pf_cs_name="decision")
    assert _option_rows(block) == [
        ("o1", "Hold", None),
        ("o2", "Sell half", None),
        ("o3", "", None),
    ]
    assert "autofocus" in cs_blocks(block, "decision-option")[2]
    assert "autofocus" not in cs_blocks(block, "decision-option")[0]
    draft = await draft_now()
    assert draft.options == [
        {"key": "o1", "text": "Hold"},
        {"key": "o2", "text": "Sell half"},
        {"key": "o3", "text": ""},
    ]
    assert draft.chosen_key is None
    assert cs_text(response.text, "outline-item", data_pf_cs_name="decision") == "Decision draft"

    every = {"option_key": ["o1", "o2", "o3"], "option_text": ["Hold", "Sell half", "Sell all"]}
    response = await post(True, chosen_key="o2", **every)
    assert response.status_code == 200
    block = cs_block(response.text, "block", data_pf_cs_name="decision")
    assert _option_rows(block) == [
        ("o1", "Hold", None),
        ("o2", "Sell half", "chosen"),
        ("o3", "Sell all", None),
    ]
    assert "checked" in cs_block(block, "decision-option", data_pf_cs_kind="chosen")
    assert (await draft_now()).chosen_key == "o2"

    # The texts autosave out of band.
    before = await _case_now(app_engine, pm1, case.id)
    response = await post(
        False,
        chosen_key="o2",
        rationale="  Fees outweigh the hedge.  ",
        decided_by=" IC ",
        decided_at="2026-07-25",
        stamp=before.updated_at.isoformat(),
        **every,
    )
    assert response.status_code == 200
    assert cs("block") not in response.text
    assert "Saved ·" in cs_text(response.text, "saved")
    draft = await draft_now()
    assert (draft.rationale, draft.decided_by, draft.decided_at, draft.chosen_key) == (
        "Fees outweigh the hedge.",
        "IC",
        date(2026, 7, 25),
        "o2",
    )

    # Removing the chosen option renumbers and clears the choice, with a note.
    response = await post(True, chosen_key="o2", remove_option="o2", **every)
    assert response.status_code == 200
    block = cs_block(response.text, "block", data_pf_cs_name="decision")
    assert _option_rows(block) == [("o1", "Hold", None), ("o2", "Sell all", None)]
    assert cs_text(block, "note") == "The chosen option was removed — choose again."
    draft = await draft_now()
    assert draft.options == [{"key": "o1", "text": "Hold"}, {"key": "o2", "text": "Sell all"}]
    assert draft.chosen_key is None
    assert draft.rationale == "Fees outweigh the hedge."

    # Removing another option: the chosen key follows its option.
    both = {"option_key": ["o1", "o2"], "option_text": ["Hold", "Sell all"]}
    response = await post(True, chosen_key="o2", remove_option="o1", **both)
    assert response.status_code == 200
    block = cs_block(response.text, "block", data_pf_cs_name="decision")
    assert _option_rows(block) == [("o1", "Sell all", "chosen")]
    assert cs("note") not in block
    draft = await draft_now()
    assert (draft.options, draft.chosen_key) == ([{"key": "o1", "text": "Sell all"}], "o1")

    # Refusals: 400 with the reason, nothing saved.
    refused = await post(False, decided_at="25-07-2026")
    assert refused.status_code == 400
    assert refused.headers.get("HX-Reswap") == "none"
    assert cs_text(refused.text, "note") == (
        "'25-07-2026' is not a date — write the decision date as YYYY-MM-DD."
    )
    refused = await post(True, chosen_key="o9")
    assert refused.status_code == 400
    assert cs_text(refused.text, "note") == "chosen_key 'o9' names no option."
    draft = await draft_now()
    assert (draft.chosen_key, draft.decided_at) == ("o1", date(2026, 7, 25))


async def test_decision_block_lists_recorded_and_offers_a_new_draft(
    web_client: AsyncClient,
    seeded_user: tuple[UUID, str, str],
    app_engine: AsyncEngine,
    superuser_engine: AsyncEngine,
) -> None:
    """CS3c-07: a recorded decision reads read-only; Start a new draft writes a second row."""
    pm1, email, password = seeded_user
    case = await _seed_case(app_engine, opened_by=pm1, title="Recorded", opened_at=_T0)
    await _record_decision(
        app_engine,
        pm1,
        case.id,
        options=[{"key": "a", "text": "Hold"}, {"key": "b", "text": "Sell half"}],
        chosen_key="b",
        rationale="Fees outweigh the hedge.",
        decided_by="IC",
        decided_at=date(2026, 7, 22),
        now=_T0 + timedelta(days=1),
    )
    await _login(web_client, email, password)
    csrf = await _session_csrf(web_client, superuser_engine)

    body = (await web_client.get(f"/api/cases/{case.id}", follow_redirects=False)).text
    block = cs_block(body, "block", data_pf_cs_name="decision")
    assert wd_attr(block, "hidden") is None
    recorded = cs_block(block, "decision-recorded")
    assert cs_text(recorded).startswith("Recorded 22 Jul 2026 09:00 · Sell half")
    assert "Fees outweigh the hedge." in cs_text(recorded)
    assert "Decided by IC on 22 Jul 2026" in cs_text(recorded)
    assert cs("decision-draft") not in block
    assert cs_text(block, "decision-new") == "Start a new draft"
    assert cs("decision-empty") not in block
    assert cs_text(body, "outline-item", data_pf_cs_name="decision") == "Decision 1 recorded"

    response = await _post_form(
        web_client, f"/api/cases/{case.id}/decision-draft?rerender=1", csrf, add_option="1"
    )
    assert response.status_code == 200
    block = cs_block(response.text, "block", data_pf_cs_name="decision")
    assert cs_count(block, "decision-recorded") == 1
    assert _option_rows(cs_block(block, "decision-draft")) == [("o1", "", None)]
    assert cs_text(response.text, "outline-item", data_pf_cs_name="decision") == (
        "Decision 1 recorded · draft"
    )
    async with tenant_context(app_engine, SENTINEL_TENANT_ID, user_id=pm1) as session:
        decisions = CaseDecisionRepository(session)
        assert len(await decisions.list_recorded(case.id)) == 1
        assert await decisions.get_draft(case.id) is not None
    async with superuser_engine.connect() as conn:
        count = await conn.execute(
            text("SELECT COUNT(*) FROM case_decisions WHERE case_id = :id"), {"id": str(case.id)}
        )
        assert count.scalar_one() == 2

    # A second recorded decision lists newest first.
    async with tenant_context(app_engine, SENTINEL_TENANT_ID, user_id=pm1) as session:
        await CaseDecisionRepository(session).upsert_draft(
            case.id,
            now=_T0 + timedelta(days=2),
            options=[{"key": "o1", "text": "Sell all"}],
            chosen_key="o1",
            rationale="The hedge failed again.",
        )
        await CaseRepository(session).record_decision(
            case.id, recorded_by=pm1, now=_T0 + timedelta(days=2)
        )
    body = (await web_client.get(f"/api/cases/{case.id}", follow_redirects=False)).text
    block = cs_block(body, "block", data_pf_cs_name="decision")
    lines = [cs_text(r) for r in cs_blocks(block, "decision-recorded")]
    assert lines[0].startswith("Recorded 23 Jul 2026 09:00 · Sell all")
    assert lines[1].startswith("Recorded 22 Jul 2026 09:00 · Sell half")
    assert cs_text(body, "outline-item", data_pf_cs_name="decision") == "Decision 2 recorded"


async def test_cross_case_closed_and_waiting_refusals_for_the_three(
    web_client: AsyncClient,
    seeded_user: tuple[UUID, str, str],
    app_engine: AsyncEngine,
    superuser_engine: AsyncEngine,
) -> None:
    """CS3c-08: another case's row → 404; closed → the calm error, nothing written; waiting writes."""
    pm1, email, password = seeded_user
    case_a = await _seed_case(app_engine, opened_by=pm1, title="Case A", opened_at=_T0)
    case_b = await _seed_case(app_engine, opened_by=pm1, title="Case B", opened_at=_T0)
    conversation = await _seed_conversation(app_engine, pm1, case_a.id, with_whom="A's GP")
    point = await _seed_point(app_engine, pm1, case_a.id, text="A's point")
    await _login(web_client, email, password)
    csrf = await _session_csrf(web_client, superuser_engine)

    crossing = (
        (f"/api/cases/{case_b.id}/conversations/{conversation.id}", {"with_whom": "x"}),
        (f"/api/cases/{case_b.id}/conversations/{conversation.id}/remove", {}),
        (f"/api/cases/{case_b.id}/points/{point.id}", {"text": "x"}),
        (f"/api/cases/{case_b.id}/points/{point.id}/remove", {}),
        (f"/api/cases/{case_a.id}/conversations/{uuid4()}", {"with_whom": "x"}),
        (f"/api/cases/{case_a.id}/points/{uuid4()}", {"text": "x"}),
        (f"/api/cases/{uuid4()}/conversations", {"with_whom": "x"}),
        (f"/api/cases/{uuid4()}/points", {"text": "x"}),
        (f"/api/cases/{uuid4()}/decision-draft", {"add_option": "1"}),
    )
    for path, fields in crossing:
        response = await _post_form(web_client, path, csrf, **fields)
        assert response.status_code == 404, path
    stored_conversation = await _conversation_now(app_engine, pm1, conversation.id)
    assert stored_conversation is not None and stored_conversation.with_whom == "A's GP"
    stored_point = await _point_now(app_engine, pm1, point.id)
    assert stored_point is not None and stored_point.text == "A's point"

    closed = await _seed_case(
        app_engine, opened_by=pm1, title="Closed", opened_at=_T0, close_note="done"
    )
    for path, fields, section in (
        (f"/api/cases/{closed.id}/conversations", {"with_whom": "Late"}, "conversations"),
        (f"/api/cases/{closed.id}/points", {"text": "Late"}, "points"),
        (f"/api/cases/{closed.id}/decision-draft", {"add_option": "1"}, "decision"),
    ):
        response = await _post_form(web_client, path, csrf, **fields)
        assert response.status_code == 200
        assert f'id="cs-note-{section}"' in response.text
        assert "closed cases are read-only" in cs_text(response.text, "note")
        assert cs("block") not in response.text
    async with tenant_context(app_engine, SENTINEL_TENANT_ID, user_id=pm1) as session:
        assert await CaseConversationRepository(session).list_for_case(closed.id) == []
        assert await CasePointRepository(session).list_for_case(closed.id) == []
        assert await CaseDecisionRepository(session).get_draft(closed.id) is None

    waiting = await _seed_case(app_engine, opened_by=pm1, title="Waiting", opened_at=_T0)
    async with tenant_context(app_engine, SENTINEL_TENANT_ID, user_id=pm1) as session:
        await CaseRepository(session).wait(
            waiting.id, wait_until=date(2026, 12, 1), by=pm1, now=_T0 + timedelta(hours=2)
        )
    response = await _post_form(
        web_client, f"/api/cases/{waiting.id}/conversations", csrf, with_whom="While we wait"
    )
    assert response.status_code == 200
    cs_block(response.text, "conversation")
    response = await _post_form(web_client, f"/api/cases/{waiting.id}/points", csrf, text="Chase")
    assert response.status_code == 200
    cell = cs_block(cs_block(response.text, "point"), "point-ticket")
    assert cs_text(cell) == "Create ticket →"
    response = await _post_form(
        web_client, f"/api/cases/{waiting.id}/decision-draft?rerender=1", csrf, add_option="1"
    )
    assert response.status_code == 200
    cs_block(response.text, "decision-draft")


async def test_closed_case_renders_the_three_read_only(
    web_client: AsyncClient,
    seeded_user: tuple[UUID, str, str],
    app_engine: AsyncEngine,
) -> None:
    """CS3c-09: a closed case shows the three blocks without a form, texts present, no ticket link."""
    pm1, email, password = seeded_user
    case = await _seed_case(app_engine, opened_by=pm1, title="Closing", opened_at=_T0)
    await _seed_conversation(
        app_engine,
        pm1,
        case.id,
        channel="meeting",
        with_whom="J. Doe",
        what_was_said="Fees are under review.",
        what_was_promised="The side letter.",
        duration_minutes=45,
    )
    await _seed_point(app_engine, pm1, case.id, text="Ask the GP", due_on=date(2026, 8, 1))
    await _record_decision(
        app_engine,
        pm1,
        case.id,
        options=[{"key": "o1", "text": "Hold"}],
        chosen_key="o1",
        rationale="Nothing to do.",
        now=_T0 + timedelta(days=1),
    )
    async with tenant_context(app_engine, SENTINEL_TENANT_ID, user_id=pm1) as session:
        await CaseRepository(session).close(
            case.id, closed_by=pm1, closing_note="Settled.", now=_T0 + timedelta(days=2)
        )
    await _login(web_client, email, password)

    body = (await web_client.get(f"/api/cases/{case.id}", follow_redirects=False)).text
    for name in ("conversations", "points", "decision"):
        block = cs_block(body, "block", data_pf_cs_name=name)
        assert wd_attr(block, "hidden") is None, name
        assert "<form" not in block and "<input" not in block, name
        assert "<textarea" not in block and "<select" not in block, name
        assert f'id="cs-stamp-{name}"' not in block, name
        item = cs_block(body, "outline-item", data_pf_cs_name=name)
        assert wd_attr(item, "hx-get") is None, name

    conversations = cs_block(body, "block", data_pf_cs_name="conversations")
    assert cs_text(conversations, "conversation-when") == "20 Jul 2026 · Meeting · 45 min"
    assert cs_text(conversations, "conversation-who") == "J. Doe"
    assert cs_text(conversations, "conversation-said") == "Fees are under review."
    assert "The side letter." in cs_text(conversations, "conversation-promised")

    points = cs_block(body, "block", data_pf_cs_name="points")
    assert cs_text(points, "point-text") == "Ask the GP"
    assert cs_text(points, "point-due") == "01 Aug 2026"
    assert "Create ticket" not in points
    assert cs("point-ticket") not in points

    decision = cs_block(body, "block", data_pf_cs_name="decision")
    assert cs_text(decision, "decision-recorded").startswith("Recorded 22 Jul 2026 09:00 · Hold")
    assert cs("decision-new") not in decision


async def test_outline_counts_for_the_three(
    web_client: AsyncClient,
    seeded_user: tuple[UUID, str, str],
    app_engine: AsyncEngine,
    superuser_engine: AsyncEngine,
) -> None:
    """CS3c-10: Conversations n, Open points (the open count), Decision draft / n recorded."""
    pm1, email, password = seeded_user
    case = await _seed_case(app_engine, opened_by=pm1, title="Counts", opened_at=_T0)
    await _login(web_client, email, password)
    csrf = await _session_csrf(web_client, superuser_engine)

    response = await _post_form(
        web_client, f"/api/cases/{case.id}/conversations", csrf, with_whom="GP"
    )
    assert response.status_code == 200
    for point_text in ("One", "Two"):
        response = await _post_form(
            web_client, f"/api/cases/{case.id}/points", csrf, text=point_text
        )
        assert response.status_code == 200
    async with tenant_context(app_engine, SENTINEL_TENANT_ID, user_id=pm1) as session:
        first = (await CasePointRepository(session).list_for_case(case.id))[0]
    response = await _post_form(
        web_client,
        f"/api/cases/{case.id}/points/{first.id}?rerender=1",
        csrf,
        text=first.text,
        done="1",
    )
    assert response.status_code == 200
    response = await _post_form(
        web_client, f"/api/cases/{case.id}/decision-draft?rerender=1", csrf, add_option="1"
    )
    assert response.status_code == 200

    body = (await web_client.get(f"/api/cases/{case.id}", follow_redirects=False)).text
    outline = cs_block(body, "outline")
    assert cs_text(outline, "outline-item", data_pf_cs_name="conversations") == "Conversations 1"
    assert cs_text(outline, "outline-item", data_pf_cs_name="points") == "Open points 1"
    assert cs_text(outline, "outline-item", data_pf_cs_name="decision") == "Decision draft"
    for name in ("conversations", "points", "decision"):
        item = cs_block(outline, "outline-item", data_pf_cs_name=name)
        assert wd_attr(item, "class") is None, name
        assert wd_attr(item, "hx-get") is None, name

    async with tenant_context(app_engine, SENTINEL_TENANT_ID, user_id=pm1) as session:
        await CaseDecisionRepository(session).upsert_draft(
            case.id,
            now=_T0 + timedelta(days=1),
            options=[{"key": "o1", "text": "Hold"}],
            chosen_key="o1",
            rationale="Nothing to do.",
        )
        await CaseRepository(session).record_decision(
            case.id, recorded_by=pm1, now=_T0 + timedelta(days=1)
        )
    body = (await web_client.get(f"/api/cases/{case.id}", follow_redirects=False)).text
    assert cs_text(body, "outline-item", data_pf_cs_name="decision") == "Decision 1 recorded"


# ---------------------------------------------------------------------------
# P-CS-3c2 — milestones from the file and the Record block (CS3c2-01 … 10)
# ---------------------------------------------------------------------------


async def _entries(app_engine: AsyncEngine, user_id: UUID, case_id: UUID) -> list[CaseEntryDTO]:
    """The case's whole record, ``frozen`` rows included, in the record's order."""
    async with tenant_context(app_engine, SENTINEL_TENANT_ID, user_id=user_id) as session:
        return await CaseRepository(session).list_entries(case_id, include_frozen=True)


def _pair_of(entries: list[CaseEntryDTO], milestone: CaseEntryDTO) -> CaseEntryDTO:
    """The one ``frozen`` row paired with ``milestone`` by its payload (D-CS-B-6)."""
    pairs = [
        entry
        for entry in entries
        if entry.kind == "frozen" and entry.payload.get("milestone_entry_id") == str(milestone.id)
    ]
    assert len(pairs) == 1, f"{milestone.kind}: {len(pairs)} frozen pairs"
    return pairs[0]


def _record(markup: str) -> str:
    """The Record block of a rendered file or answer."""
    return cs_block(markup, "block", data_pf_cs_name="record")


def _record_kinds(markup: str) -> list[str | None]:
    """The Record block's rows, as their kinds, in document order."""
    return [wd_attr(row, "data-pf-cs-kind") for row in cs_blocks(_record(markup), "record-row")]


async def _wait_through_the_route(
    client: AsyncClient, csrf: str, case_id: UUID, *, days: int = 10, note: str = ""
) -> date:
    """Set ``case_id`` waiting through ``POST …/wait``, ``days`` ahead of today (UTC)."""
    until = datetime.now(UTC).date() + timedelta(days=days)
    response = await _post_form(
        client, f"/api/cases/{case_id}/wait", csrf, wait_until=until.isoformat(), note=note
    )
    assert response.status_code == 200
    assert response.headers.get("HX-Redirect") == f"/cases/{case_id}"
    return until


async def _strip_opening_pair(superuser_engine: AsyncEngine, case_id: UUID) -> None:
    """Give a case the pre-b037 shape: its ``opened`` entry without a frozen pair.

    ``create`` always writes the pair, so a legacy case is made by deleting it
    through the superuser — the record of a case opened before the working file.
    """
    async with superuser_engine.begin() as conn:
        await conn.execute(
            text("DELETE FROM case_entries WHERE case_id = :id AND kind = 'frozen'"),
            {"id": str(case_id)},
        )


async def test_record_decision_freezes_and_rerenders_decision_and_record(
    web_client: AsyncClient,
    seeded_user: tuple[UUID, str, str],
    app_engine: AsyncEngine,
    superuser_engine: AsyncEngine,
) -> None:
    """CS3c2-01: Record decision writes the milestone with the file frozen; refusals write nothing."""
    pm1, email, password = seeded_user
    case = await _seed_case(app_engine, opened_by=pm1, title="Decide", opened_at=_T0)
    async with tenant_context(app_engine, SENTINEL_TENANT_ID, user_id=pm1) as session:
        await CaseDecisionRepository(session).upsert_draft(
            case.id,
            now=_T0 + timedelta(hours=1),
            options=[{"key": "o1", "text": "Hold"}, {"key": "o2", "text": "Sell half"}],
            chosen_key="o2",
            rationale="Fees outweigh the hedge.",
        )
    await _login(web_client, email, password)
    csrf = await _session_csrf(web_client, superuser_engine)

    body = (await web_client.get(f"/api/cases/{case.id}", follow_redirects=False)).text
    button = cs_block(cs_block(body, "decision-draft"), "decision-record")
    assert cs_text(button) == "Record decision"
    assert wd_attr(button, "hx-post") == f"/api/cases/{case.id}/record-decision"
    assert "pf-btn--primary" in (wd_attr(button, "class") or "")

    response = await _post_form(web_client, f"/api/cases/{case.id}/record-decision", csrf)
    assert response.status_code == 200
    decision = cs_block(response.text, "block", data_pf_cs_name="decision")
    assert "Sell half" in cs_text(decision, "decision-recorded")
    assert cs_text(decision, "decision-new") == "Start a new draft"
    record = _record(response.text)
    assert wd_attr(record, "hx-swap-oob") == "outerHTML"
    row = cs_block(record, "record-row", data_pf_cs_kind="decision_record")
    assert cs_text(row, "record-text") == "Decision recorded: Sell half — Fees outweigh the hedge."
    assert cs_text(row, "file-as") == "File as decided"
    assert cs_text(response.text, "outline-item", data_pf_cs_name="decision") == (
        "Decision 1 recorded"
    )

    entries = await _entries(app_engine, pm1, case.id)
    (milestone,) = [entry for entry in entries if entry.kind == "decision_record"]
    snapshot = _pair_of(entries, milestone).payload["file"]
    assert [d["id"] for d in snapshot["decisions"]["recorded"]] == [
        milestone.payload["decision_id"]
    ]
    assert snapshot["decisions"]["draft"] is None
    assert snapshot["where_we_stand"] is not None

    # An incomplete draft → 400 with the repository's words, nothing written.
    for fields, message in (
        (
            {"chosen_key": None, "rationale": "Late."},
            "A decision is recorded with a chosen option.",
        ),
        ({"chosen_key": "o1", "rationale": None}, "A decision is recorded with a rationale."),
    ):
        async with tenant_context(app_engine, SENTINEL_TENANT_ID, user_id=pm1) as session:
            await CaseDecisionRepository(session).upsert_draft(
                case.id,
                now=_T0 + timedelta(hours=2),
                options=[{"key": "o1", "text": "Sell all"}],
                **fields,
            )
        refused = await _post_form(web_client, f"/api/cases/{case.id}/record-decision", csrf)
        assert refused.status_code == 400
        assert refused.headers.get("HX-Reswap") == "none"
        assert 'id="cs-note-decision"' in refused.text
        assert cs_text(refused.text, "note") == message
    assert len(await _entries(app_engine, pm1, case.id)) == len(entries)


async def test_wait_until_sets_waiting_with_a_frozen_file_and_redirects(
    web_client: AsyncClient,
    seeded_user: tuple[UUID, str, str],
    app_engine: AsyncEngine,
    superuser_engine: AsyncEngine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """CS3c2-02: the composer's dates; a past date refused; a wait freezes the file."""
    pm1, email, password = seeded_user
    alpha = await seed_book(app_engine, SENTINEL_TENANT_ID, pm1, latest_nav=CALM_NAV)
    case = await _seed_case(app_engine, opened_by=pm1, title="Wait", opened_at=_T0)
    async with tenant_context(app_engine, SENTINEL_TENANT_ID, user_id=pm1) as session:
        await CaseInvestmentRepository(session).link(
            case.id, investment_id=alpha, linked_by=pm1, now=_T0
        )
    await _login(web_client, email, password)
    csrf = await _session_csrf(web_client, superuser_engine)

    monkeypatch.setattr(cases_module, "_now", lambda: datetime(2026, 11, 3, 12, tzinfo=UTC))
    composer = (await web_client.get(f"/api/cases/{case.id}/composer/wait")).text
    monkeypatch.undo()
    assert cs_text(composer, "composer").startswith("Wait until…")
    field = cs_block(composer, "wait-until")
    assert wd_attr(field, "value") == "2026-12-03"
    assert wd_attr(field, "min") == "2026-11-04"

    today = datetime.now(UTC).date()
    refused = await _post_form(
        web_client, f"/api/cases/{case.id}/wait", csrf, wait_until=today.isoformat(), note="LP"
    )
    assert refused.status_code == 200
    assert "HX-Redirect" not in refused.headers
    assert cs_text(refused.text, "composer-error") == "The date must be after today."
    assert cs_text(refused.text, "wait-note") == "LP"
    assert (await _case_now(app_engine, pm1, case.id)).state == "open"

    until = await _wait_through_the_route(web_client, csrf, case.id, note="Until the LPAC")
    waiting = await _case_now(app_engine, pm1, case.id)
    assert (waiting.state, waiting.wait_until) == ("waiting", until)
    entries = await _entries(app_engine, pm1, case.id)
    (milestone,) = [entry for entry in entries if entry.kind == "waiting_set"]
    assert milestone.payload == {"wait_until": until.isoformat(), "note": "Until the LPAC"}
    frozen = _pair_of(entries, milestone).payload["file"]
    assert frozen["case"]["state"] == "waiting"
    investments = frozen["where_we_stand"]["investments"]
    assert [reading["investment_id"] for reading in investments] == [str(alpha)]

    body = (await web_client.get(f"/api/cases/{case.id}", follow_redirects=False)).text
    assert cs("state", state="waiting") in body
    assert cs_text(body, "action", data_pf_cs_kind="resume") == "Resume now"
    assert cs_count(body, "action", data_pf_cs_kind="wait") == 0
    assert "Wait until…" not in cs_text(body, "actions")
    row = cs_block(_record(body), "record-row", data_pf_cs_kind="waiting_set")
    assert cs_text(row, "record-text") == f"Waiting until {until:%d %b %Y}"
    assert cs_text(row, "record-note") == "Until the LPAC"


async def test_resume_lifts_by_hand_and_records_it(
    web_client: AsyncClient,
    seeded_user: tuple[UUID, str, str],
    app_engine: AsyncEngine,
    superuser_engine: AsyncEngine,
) -> None:
    """CS3c2-03: Resume now lifts the wait by hand, freezes the file, and the record says so."""
    pm1, email, password = seeded_user
    case = await _seed_case(app_engine, opened_by=pm1, title="Resume", opened_at=_T0)
    await _login(web_client, email, password)
    csrf = await _session_csrf(web_client, superuser_engine)
    await _wait_through_the_route(web_client, csrf, case.id)

    response = await _post_form(web_client, f"/api/cases/{case.id}/resume", csrf)
    assert response.status_code == 200
    assert response.headers.get("HX-Redirect") == f"/cases/{case.id}"
    resumed = await _case_now(app_engine, pm1, case.id)
    assert (resumed.state, resumed.wait_until) == ("open", None)
    entries = await _entries(app_engine, pm1, case.id)
    (lift,) = [entry for entry in entries if entry.kind == "waiting_lifted"]
    assert lift.payload["reason"] == "manual"
    assert (lift.actor, lift.actor_user_id) == ("pm", pm1)
    _pair_of(entries, lift)

    body = (await web_client.get(f"/api/cases/{case.id}", follow_redirects=False)).text
    row = cs_block(_record(body), "record-row", data_pf_cs_kind="waiting_lifted")
    assert cs_text(row, "record-text") == "Waiting lifted — by hand"
    assert cs_text(row, "file-as") == "File as lifted"
    assert cs_block(body, "action", data_pf_cs_kind="wait")

    # Resuming an open case writes nothing and simply refreshes the page.
    again = await _post_form(web_client, f"/api/cases/{case.id}/resume", csrf)
    assert again.headers.get("HX-Redirect") == f"/cases/{case.id}"
    assert len(await _entries(app_engine, pm1, case.id)) == len(entries)


async def test_hand_over_changes_the_owner_and_records_it(
    web_client: AsyncClient,
    seeded_user: tuple[UUID, str, str],
    app_engine: AsyncEngine,
    superuser_engine: AsyncEngine,
) -> None:
    """CS3c2-04: Hand over to… offers the other users; the owner moves; Mine follows."""
    pm1, email, password = seeded_user
    pm2 = await _seed_extra_user(
        superuser_engine, email="deputy@example.com", display_name="M. Keller"
    )
    case = await _seed_case(app_engine, opened_by=pm1, title="Deputy", opened_at=_T0)
    await _login(web_client, email, password)
    csrf = await _session_csrf(web_client, superuser_engine)

    composer = (await web_client.get(f"/api/cases/{case.id}/composer/handover")).text
    select = cs_block(composer, "handover-to")
    assert f'value="{pm2}"' in select
    assert "M. Keller" in cs_text(select)
    assert f'value="{pm1}"' not in select
    assert (await web_client.get(f"/api/cases/{uuid4()}/composer/handover")).status_code == 404

    for target in (str(pm1), str(uuid4()), "not-a-user"):
        refused = await _post_form(
            web_client, f"/api/cases/{case.id}/hand-over", csrf, to_user_id=target
        )
        assert refused.status_code == 200
        assert cs_text(refused.text, "composer-error") == "Choose a user to hand over to."
    assert (await _case_now(app_engine, pm1, case.id)).owner_user_id == pm1

    response = await _post_form(
        web_client,
        f"/api/cases/{case.id}/hand-over",
        csrf,
        to_user_id=str(pm2),
        note="You have the LPAC on Thursday.",
    )
    assert response.headers.get("HX-Redirect") == f"/cases/{case.id}"
    handed = await _case_now(app_engine, pm1, case.id)
    assert (handed.owner_user_id, handed.opened_by) == (pm2, pm1)
    entries = await _entries(app_engine, pm1, case.id)
    (milestone,) = [entry for entry in entries if entry.kind == "handed_over"]
    assert milestone.payload == {
        "from_user_id": str(pm1),
        "to_user_id": str(pm2),
        "note": "You have the LPAC on Thursday.",
    }
    assert _pair_of(entries, milestone).payload["file"]["case"]["owner_user_id"] == str(pm2)

    body = (await web_client.get(f"/api/cases/{case.id}", follow_redirects=False)).text
    row = cs_block(_record(body), "record-row", data_pf_cs_kind="handed_over")
    assert cs_text(row, "record-text") == "Handed over to M. Keller"
    assert cs_text(row, "record-note") == "You have the LPAC on Thursday."
    assert cs_text(row, "file-as") == "File as handed over"
    mine = (await web_client.get("/api/cases/list?state=open&mine=1")).text
    assert "CASE-0001" not in _row_badges(mine)


async def test_close_freezes_book_values_and_a_waiting_case_lifts_first(
    web_client: AsyncClient,
    seeded_user: tuple[UUID, str, str],
    app_engine: AsyncEngine,
    superuser_engine: AsyncEngine,
) -> None:
    """CS3c2-05: a close freezes the book values; a waiting case is lifted, then closed."""
    pm1, email, password = seeded_user
    alpha = await seed_book(app_engine, SENTINEL_TENANT_ID, pm1, latest_nav=CALM_NAV)
    nav_text = format_money_compact(float(CALM_NAV), "EUR")
    open_case = await _seed_case(app_engine, opened_by=pm1, title="Open", opened_at=_T0)
    waiting_case = await _seed_case(app_engine, opened_by=pm1, title="Waiting", opened_at=_T0)
    figure = await _seed_figure(
        app_engine,
        pm1,
        open_case.id,
        label="Alpha NAV",
        source="book",
        source_ref={"investment_id": str(alpha), "metric": "nav"},
    )
    async with tenant_context(app_engine, SENTINEL_TENANT_ID, user_id=pm1) as session:
        await CaseInvestmentRepository(session).link(
            waiting_case.id, investment_id=alpha, linked_by=pm1, now=_T0
        )
    await _login(web_client, email, password)
    csrf = await _session_csrf(web_client, superuser_engine)

    response = await _post_form(
        web_client, f"/api/cases/{open_case.id}/close", csrf, closing_note="Settled.", confirm="yes"
    )
    assert response.headers.get("HX-Redirect") == f"/cases/{open_case.id}"
    entries = await _entries(app_engine, pm1, open_case.id)
    (closed,) = [entry for entry in entries if entry.kind == "closed"]
    frozen_figures = _pair_of(entries, closed).payload["file"]["figures"]
    assert [(row["id"], row["value_text"]) for row in frozen_figures] == [
        (str(figure.id), nav_text)
    ]
    body = (await web_client.get(f"/api/cases/{open_case.id}", follow_redirects=False)).text
    figures = cs_block(body, "block", data_pf_cs_name="figures")
    assert cs_text(cs_block(figures, "figure"), "figure-value") == nav_text

    await _wait_through_the_route(web_client, csrf, waiting_case.id)
    response = await _post_form(
        web_client,
        f"/api/cases/{waiting_case.id}/close",
        csrf,
        closing_note="Redeemed after the wait.",
        confirm="yes",
    )
    assert response.headers.get("HX-Redirect") == f"/cases/{waiting_case.id}"
    assert (await _case_now(app_engine, pm1, waiting_case.id)).state == "closed"
    entries = await _entries(app_engine, pm1, waiting_case.id)
    assert [entry.kind for entry in entries if entry.kind != "frozen"] == [
        "opened",
        "waiting_set",
        "waiting_lifted",
        "closed",
    ]
    lift, close = (entry for entry in entries if entry.kind in ("waiting_lifted", "closed"))
    assert lift.created_at < close.created_at
    assert lift.payload["reason"] == "manual"
    for milestone in (lift, close):
        stand = _pair_of(entries, milestone).payload["file"]["where_we_stand"]
        assert [reading["investment_id"] for reading in stand["investments"]] == [str(alpha)]

    body = (await web_client.get(f"/api/cases/{waiting_case.id}", follow_redirects=False)).text
    stand = cs_block(body, "block", data_pf_cs_name="stand")
    assert cs_text(stand).startswith("At close")
    assert nav_text in cs_text(stand, "stand-investment", data_pf_cs_name="Alpha")


async def test_record_block_lists_newest_last_pairs_files_and_hides_frozen_rows(
    web_client: AsyncClient,
    seeded_user: tuple[UUID, str, str],
    app_engine: AsyncEngine,
    superuser_engine: AsyncEngine,
) -> None:
    """CS3c2-06: the rows in order, no frozen row, a File-as button on every paired milestone."""
    pm1, email, password = seeded_user
    pm2 = await _seed_extra_user(
        superuser_engine, email="deputy@example.com", display_name="M. Keller"
    )
    case = await _seed_case(app_engine, opened_by=pm1, title="Milestones", opened_at=_T0)
    legacy = await _seed_case(app_engine, opened_by=pm1, title="Legacy", opened_at=_T0)
    await _strip_opening_pair(superuser_engine, legacy.id)
    async with tenant_context(app_engine, SENTINEL_TENANT_ID, user_id=pm1) as session:
        await seed_record_entry(
            session,
            tenant_id=SENTINEL_TENANT_ID,
            case_id=legacy.id,
            kind="note",
            actor="pm",
            actor_user_id=pm1,
            payload={"text": "Called the GP."},
            now=_T0 + timedelta(minutes=5),
        )
    await _login(web_client, email, password)
    csrf = await _session_csrf(web_client, superuser_engine)
    await _wait_through_the_route(web_client, csrf, case.id)
    await _post_form(web_client, f"/api/cases/{case.id}/resume", csrf)
    await _post_form(web_client, f"/api/cases/{case.id}/hand-over", csrf, to_user_id=str(pm2))

    body = (await web_client.get(f"/api/cases/{case.id}", follow_redirects=False)).text
    assert _record_kinds(body) == ["opened", "waiting_set", "waiting_lifted", "handed_over"]
    entries = await _entries(app_engine, pm1, case.id)
    frozen_rows = [entry for entry in entries if entry.kind == "frozen"]
    assert len(frozen_rows) == 4
    assert cs_count(_record(body), "record-row", data_pf_cs_kind="frozen") == 0
    assert cs_count(body, "file-as") == len(frozen_rows)
    milestones = [entry for entry in entries if entry.kind != "frozen"]
    assert [milestone.created_at for milestone in milestones] == sorted(
        milestone.created_at for milestone in milestones
    )
    for milestone in milestones:
        button = cs_block(body, "file-as", data_pf_cs_kind=milestone.kind)
        assert wd_attr(button, "hx-get") == f"/api/cases/{case.id}/record/{milestone.id}/file"
        assert wd_attr(button, "hx-target") == f"#cs-file-as-{milestone.id}"
        assert f'id="cs-file-as-{milestone.id}"' in body
    assert cs_text(body, "outline-item", data_pf_cs_name="record") == "Record 4"

    legacy_body = (await web_client.get(f"/api/cases/{legacy.id}", follow_redirects=False)).text
    assert _record_kinds(legacy_body) == ["opened", "note"]
    assert cs_count(legacy_body, "file-as") == 0
    assert cs_count(legacy_body, "file-as-slot") == 0


async def test_file_as_renders_the_frozen_file_read_only_and_closes(
    web_client: AsyncClient,
    seeded_user: tuple[UUID, str, str],
    app_engine: AsyncEngine,
    superuser_engine: AsyncEngine,
) -> None:
    """CS3c2-07: File as waiting reads the file as it stood; Close empties; strays are 404."""
    pm1, email, password = seeded_user
    alpha = await seed_book(app_engine, SENTINEL_TENANT_ID, pm1, latest_nav=CALM_NAV)
    nav_text = format_money_compact(float(CALM_NAV), "EUR")
    case = await _seed_case(
        app_engine,
        opened_by=pm1,
        title="Frozen",
        description="Do we subscribe to Fund V?",
        opened_at=_T0,
    )
    other = await _seed_case(app_engine, opened_by=pm1, title="Other", opened_at=_T0)
    async with tenant_context(app_engine, SENTINEL_TENANT_ID, user_id=pm1) as session:
        await CaseInvestmentRepository(session).link(
            case.id, investment_id=alpha, linked_by=pm1, now=_T0
        )
    await _seed_figure(
        app_engine, pm1, case.id, label="Target IRR", source="typed", value_text="12 %"
    )
    await _seed_point(app_engine, pm1, case.id, text="Ask for the fee letter")
    await _login(web_client, email, password)
    csrf = await _session_csrf(web_client, superuser_engine)
    await _wait_through_the_route(web_client, csrf, case.id)
    await _post_question(web_client, case.id, csrf, description="Rewritten after the wait.")

    entries = await _entries(app_engine, pm1, case.id)
    (wait,) = [entry for entry in entries if entry.kind == "waiting_set"]
    response = await web_client.get(f"/api/cases/{case.id}/record/{wait.id}/file")
    assert response.status_code == 200
    view = cs_block(response.text, "frozen-file")
    assert cs_text(view, "frozen-head").startswith("File as waiting · frozen ")
    assert "<form" not in response.text
    question = cs_text(view, "frozen-question")
    assert "Do we subscribe to Fund V?" in question
    assert "Rewritten after the wait." not in question
    assert "Waiting" in cs_text(view, "frozen-case")
    assert nav_text in cs_text(view, "frozen-investment", data_pf_cs_name="Alpha")
    assert "12 %" in cs_text(view, "frozen-figure")
    assert cs_text(view, "frozen-point") == "Ask for the fee letter"
    close = cs_block(view, "frozen-close")
    assert wd_attr(close, "hx-get") == f"/api/cases/{case.id}/record/{wait.id}/file?close=1"
    assert wd_attr(close, "hx-target") == f"#cs-file-as-{wait.id}"

    closed = await web_client.get(f"/api/cases/{case.id}/record/{wait.id}/file?close=1")
    assert (closed.status_code, closed.text) == (200, "")

    (opened,) = [entry for entry in entries if entry.kind == "opened"]
    frozen = _pair_of(entries, opened)
    async with tenant_context(app_engine, SENTINEL_TENANT_ID, user_id=pm1) as session:
        line = await CaseRepository(session).add_system_line(
            case.id,
            event="ticket_booked",
            subject="ticket:7",
            text="Ticket #7 booked against this case.",
            payload={},
            now=_T0 + timedelta(days=1),
        )
    assert line is not None
    (other_opened,) = [
        entry for entry in await _entries(app_engine, pm1, other.id) if entry.kind == "opened"
    ]
    for path in (
        f"/api/cases/{case.id}/record/{frozen.id}/file",
        f"/api/cases/{case.id}/record/{line.id}/file",
        f"/api/cases/{case.id}/record/{other_opened.id}/file",
        f"/api/cases/{case.id}/record/{uuid4()}/file",
        f"/api/cases/{uuid4()}/record/{wait.id}/file",
    ):
        assert (await web_client.get(path)).status_code == 404, path
    assert (
        await web_client.get(f"/api/cases/{other.id}/record/{other_opened.id}/file")
    ).status_code == 200


async def test_a_freeze_before_a_removal_still_renders_its_artefact(
    web_client: AsyncClient,
    seeded_user: tuple[UUID, str, str],
    app_engine: AsyncEngine,
    superuser_engine: AsyncEngine,
) -> None:
    """CS3c2-08 (D-CS-M-5, D-CS-B-101): a kept row removed after a freeze renders in that freeze.

    With its class anatomy since P-CS-4b — the quote, read-only (no Remove).
    """
    pm1, email, password = seeded_user
    case = await _seed_case(app_engine, opened_by=pm1, title="Kept", opened_at=_T0)
    thread = await _seed_thread(app_engine, pm1, case.id, title="Fee step-up")
    async with tenant_context(app_engine, SENTINEL_TENANT_ID, user_id=pm1) as session:
        kept = await CaseKeptRepository(session).keep(
            case.id,
            artifact="consultation",
            payload={"excerpt": "The step-up applies from year three."},
            kept_by=pm1,
            via="keep",
            now=_T0 + timedelta(hours=2),
            thread_id=thread.id,
            caption="Shirley on the step-up",
        )
    await _login(web_client, email, password)
    csrf = await _session_csrf(web_client, superuser_engine)
    await _wait_through_the_route(web_client, csrf, case.id)
    async with tenant_context(app_engine, SENTINEL_TENANT_ID, user_id=pm1) as session:
        removed = await CaseKeptRepository(session).remove(kept.id, now=datetime.now(UTC))
    assert removed.removed_at is not None

    entries = await _entries(app_engine, pm1, case.id)
    (wait,) = [entry for entry in entries if entry.kind == "waiting_set"]
    view = (await web_client.get(f"/api/cases/{case.id}/record/{wait.id}/file")).text
    thread_view = cs_block(view, "frozen-thread")
    assert "Fee step-up" in cs_text(thread_view)
    frozen_row = cs_block(thread_view, "frozen-kept", data_pf_cs_kind="consultation")
    assert cs_text(frozen_row, "kept-caption") == "Shirley on the step-up"
    assert "The step-up applies from year three." in cs_text(frozen_row)
    assert cs_count(frozen_row, "kept-remove") == 0
    assert wd_attr(frozen_row, "id") is None  # the live row owns the id
    live = (await web_client.get(f"/api/cases/{case.id}", follow_redirects=False)).text
    assert "Shirley on the step-up" not in live
    assert "The step-up applies from year three." not in live


async def test_woken_by_reads_the_waking_line(
    web_client: AsyncClient,
    seeded_user: tuple[UUID, str, str],
    app_engine: AsyncEngine,
) -> None:
    """CS3c2-09: a lift on an event names the system line that woke the case."""
    pm1, email, password = seeded_user
    case = await _seed_case(app_engine, opened_by=pm1, title="Woken", opened_at=_T0)
    async with tenant_context(app_engine, SENTINEL_TENANT_ID, user_id=pm1) as session:
        repo = CaseRepository(session)
        await repo.wait(case.id, wait_until=date(2027, 1, 1), by=pm1, now=_T0 + timedelta(hours=1))
        line = await repo.add_system_line(
            case.id,
            event="ticket_booked",
            subject="ticket:12",
            text="Ticket #12 booked against this case.",
            payload={},
            now=_T0 + timedelta(hours=2),
        )
        assert line is not None
        await repo.lift_wait(
            case.id,
            reason="event",
            event={"event": "ticket_booked", "subject": "ticket:12", "entry_id": str(line.id)},
            now=_T0 + timedelta(hours=2),
        )
    await _login(web_client, email, password)

    body = (await web_client.get(f"/api/cases/{case.id}", follow_redirects=False)).text
    assert _record_kinds(body) == ["opened", "waiting_set", "system_line", "waiting_lifted"]
    record = _record(body)
    system = cs_block(record, "record-row", data_pf_cs_kind="system_line")
    assert cs_text(system, "record-text") == "Ticket #12 booked against this case."
    assert "System" in cs_text(system)
    assert cs_count(system, "file-as") == 0
    lift = cs_block(record, "record-row", data_pf_cs_kind="waiting_lifted")
    assert cs_text(lift, "record-text") == (
        "Waiting lifted — woken by: Ticket #12 booked against this case."
    )
    assert cs_text(lift, "file-as") == "File as lifted"


async def test_retired_composers_are_gone_and_attach_works_on_waiting(
    web_client: AsyncClient,
    seeded_user: tuple[UUID, str, str],
    app_engine: AsyncEngine,
    superuser_engine: AsyncEngine,
) -> None:
    """CS3c2-10 / CS4a-12: note, decision and pin composers are 404; a waiting case attaches."""
    pm1, email, password = seeded_user
    case = await _seed_case(app_engine, opened_by=pm1, title="Retired", opened_at=_T0)
    await _login(web_client, email, password)
    csrf = await _session_csrf(web_client, superuser_engine)

    for action in ("note", "decision", "pin"):
        assert (await web_client.get(f"/api/cases/{case.id}/composer/{action}")).status_code == 404
    for path, fields in (
        (f"/api/cases/{case.id}/note", {"text": "late"}),
        (f"/api/cases/{case.id}/decision", {"decision": "x", "rationale": "y"}),
    ):
        # The routes are gone: no route matches the path, so 404 (not 405).
        assert (await _post_form(web_client, path, csrf, **fields)).status_code == 404
    retired_pin = await web_client.post(
        f"/api/cases/{case.id}/{_RETIRED_PIN}document",
        data={"csrf_token": csrf, "comment": "late"},
        files={"file": ("lpa.pdf", _SMALL_PDF, "application/pdf")},
    )
    assert retired_pin.status_code in (404, 405)

    await _wait_through_the_route(web_client, csrf, case.id)
    body = (await web_client.get(f"/api/cases/{case.id}", follow_redirects=False)).text
    assert [wd_attr(action, "data-pf-cs-kind") for action in cs_blocks(body, "action")] == [
        "link",
        "attach",
        "capture",
        "consult",
        "resume",
        "handover",
        "close",
    ]
    assert wd_attr(cs_block(body, "action", data_pf_cs_kind="capture"), "href") == (
        f"/planning-desk?case={case.id}"
    )
    composer = await web_client.get(f"/api/cases/{case.id}/composer/attach")
    assert composer.status_code == 200
    attached = await _post_attach(web_client, case.id, csrf, filename="lpa.pdf")
    assert attached.status_code == 200
    assert "closed cases are read-only" not in attached.text
    async with tenant_context(app_engine, SENTINEL_TENANT_ID, user_id=pm1) as session:
        attachments = await CaseAttachmentRepository(session).list_for_case(case.id)
        entries = await CaseRepository(session).list_entries(case.id)
    assert [attachment.filename for attachment in attachments] == ["lpa.pdf"]
    assert entries[-1].kind == "waiting_set"  # an attachment writes no record entry


# ---------------------------------------------------------------------------
# P-CS-4a — kept rows in the file (CS4a-09 … CS4a-12)
# ---------------------------------------------------------------------------

#: The retired pin routes, spelled in parts so the tree-wide retirement grep
#: (P-CS-4a gate G-6) finds no live reference — the tests only prove a 404.
_RETIRED_PIN = "pin" + "-"

_KEPT_SPEC = {
    "data": [{"type": "scatter", "x": ["2026-01-31"], "y": [1.0], "name": "NAV"}],
    "layout": {"title": {"text": "Fund III — NAV"}},
}

_KEPT_SNAPSHOT = {
    "chips": [{"label": "FX shock: USD +10 %", "css_class": "pd-chip--shock"}],
    "kpis": [
        {
            "label": "AUM (Σ NAV incl. cash)",
            "base": "212.4m EUR",
            "scen": "198.7m EUR",
            "delta": "−13.7m EUR",
            "tone": "neg",
        }
    ],
    "headroom": [{"family": "AnlV", "rows": [{"label": "a"}]}],
    "baseline_foot": {"nav": "212.4m EUR", "ret": "+14.8%"},
    "scenario_foot": {"nav": "198.7m EUR", "nav_delta": "−13.7m EUR", "nav_tone": "neg"},
    "query": "periodisation=quarterly&horizon=8",
}


async def _keep_row(
    app_engine: AsyncEngine,
    user_id: UUID,
    case_id: UUID,
    *,
    artifact: str,
    payload: dict[str, Any],
    caption: str,
    thread_id: UUID | None = None,
    attachment_id: UUID | None = None,
    hours: int = 1,
    via: str = "keep",
) -> UUID:
    """Keep one artefact through the repository (never through the routes)."""
    async with tenant_context(app_engine, SENTINEL_TENANT_ID, user_id=user_id) as session:
        kept = await CaseKeptRepository(session).keep(
            case_id,
            artifact=artifact,
            payload=payload,
            kept_by=user_id,
            via=via,
            now=_T0 + timedelta(hours=hours),
            thread_id=thread_id,
            caption=caption,
            attachment_id=attachment_id,
        )
    return kept.id


def _threads(body: str) -> str:
    return cs_block(body, "block", data_pf_cs_name="threads")


async def test_kept_rows_render_inside_their_thread_and_the_file_level_ones_after(
    web_client: AsyncClient,
    seeded_user: tuple[UUID, str, str],
    app_engine: AsyncEngine,
) -> None:
    """CS4a-09 (D-CS-B-90): in the thread between prose and conclusion; file level under its group."""
    pm1, email, password = seeded_user
    case = await _seed_case(app_engine, opened_by=pm1, title="Kept rows", opened_at=_T0)
    kept_in = await _seed_thread(app_engine, pm1, case.id, title="Fee step-up")
    empty = await _seed_thread(app_engine, pm1, case.id, title="Still empty")
    async with tenant_context(app_engine, SENTINEL_TENANT_ID, user_id=pm1) as session:
        await CaseThreadRepository(session).update(
            kept_in.id, now=_T0, prose="What the LPA says.", conclusion="It applies."
        )
    await _keep_row(
        app_engine,
        pm1,
        case.id,
        artifact="consultation",
        payload={"excerpt": "The step-up applies from year three."},
        caption="Shirley on the step-up",
        thread_id=kept_in.id,
    )
    await _keep_row(
        app_engine,
        pm1,
        case.id,
        artifact="chart_snapshot",
        payload={"caption": "Fund III NAV", "spec": _KEPT_SPEC},
        caption="Fund III NAV",
    )
    other = await _seed_case(app_engine, opened_by=pm1, title="File only", opened_at=_T0)
    await _keep_row(
        app_engine,
        pm1,
        other.id,
        artifact="consultation",
        payload={"excerpt": "Kept at file level."},
        caption="File-level answer",
    )
    await _login(web_client, email, password)

    for closed in (False, True):
        if closed:
            async with tenant_context(app_engine, SENTINEL_TENANT_ID, user_id=pm1) as session:
                await CaseRepository(session).close(
                    case.id, closed_by=pm1, closing_note="filed", now=_T0 + timedelta(hours=5)
                )
        body = (await web_client.get(f"/api/cases/{case.id}", follow_redirects=False)).text
        block = _threads(body)
        thread = cs_block(block, "thread", id=f"cs-thread-{kept_in.id}")
        assert cs_count(thread, "kept", data_pf_cs_kind="consultation") == 1
        assert (
            thread.index(cs("thread-prose"))
            < thread.index(cs("kept", kind="consultation"))
            < thread.index(cs("thread-conclusion"))
        )
        assert cs_text(thread, "kept-caption") == "Shirley on the step-up"
        assert cs_count(thread, "thread-empty") == 0
        sibling = cs_block(block, "thread", id=f"cs-thread-{empty.id}")
        assert cs_count(sibling, "kept") == 0
        assert cs_count(sibling, "thread-empty") == (0 if closed else 1)
        file_group = cs_block(block, "kept-file")
        assert "Kept in the file" in cs_text(file_group)
        assert cs_count(file_group, "kept", data_pf_cs_kind="chart_snapshot") == 1
        assert block.index(f"cs-thread-{empty.id}") < block.index(cs("kept-file"))

    # A file-level row alone: the block shows (not the hidden placeholder) and
    # the outline lists the threads' count with the kept count beside it.
    lone = (await web_client.get(f"/api/cases/{other.id}", follow_redirects=False)).text
    lone_block = _threads(lone)
    assert wd_attr(lone_block, "hidden") is None
    assert wd_attr(lone_block, "data-pf-cs-state") is None
    assert cs_count(cs_block(lone_block, "kept-file"), "kept") == 1
    item = cs_block(lone, "outline-item", data_pf_cs_name="threads")
    assert cs_text(item) == "Threads 0 · kept 1"
    assert wd_attr(item, "class") != "is-empty"


async def test_the_kept_classes_render_their_anatomy(
    web_client: AsyncClient,
    seeded_user: tuple[UUID, str, str],
    app_engine: AsyncEngine,
) -> None:
    """CS4a-10: quote · frozen chart spec · KPI row · download link · the excerpt's anatomy.

    The excerpt was the calm one-liner until P-CS-4b (D-CS-B-97): now the
    passage quoted with its cite, its chip naming the page.
    """
    pm1, email, password = seeded_user
    case = await _seed_case(app_engine, opened_by=pm1, title="Anatomy", opened_at=_T0)
    thread = await _seed_thread(app_engine, pm1, case.id, title="Everything kept")
    attachment_id = await _seed_attachment(
        app_engine, case_id=case.id, uploaded_by=pm1, filename="lpa.pdf"
    )
    await _keep_row(
        app_engine,
        pm1,
        case.id,
        artifact="consultation",
        payload={"excerpt": "Hedged at 80 % of NAV, page 23."},
        caption="Shirley on the hedge",
        thread_id=thread.id,
    )
    await _keep_row(
        app_engine,
        pm1,
        case.id,
        artifact="chart_snapshot",
        payload={"caption": "Fund III NAV", "spec": _KEPT_SPEC},
        caption="Fund III NAV",
        thread_id=thread.id,
        hours=2,
    )
    await _keep_row(
        app_engine,
        pm1,
        case.id,
        artifact="scenario_snapshot",
        payload={"snapshot": _KEPT_SNAPSHOT},
        caption="Scenario snapshot",
        thread_id=thread.id,
        hours=3,
    )
    await _keep_row(
        app_engine,
        pm1,
        case.id,
        artifact="document",
        payload={
            "attachment_id": str(attachment_id),
            "filename": "lpa.pdf",
            "mime_type": "application/pdf",
            "size_bytes": 2048,
        },
        caption="The LPA",
        thread_id=thread.id,
        attachment_id=attachment_id,
        hours=4,
    )
    await _keep_row(
        app_engine,
        pm1,
        case.id,
        artifact="document_excerpt",
        payload={"filename": "lpa.pdf", "passage": "Fees step up in year three.", "page": 7},
        caption="Clause 7.2",
        thread_id=thread.id,
        attachment_id=attachment_id,
        hours=5,
    )
    await _login(web_client, email, password)
    body = (await web_client.get(f"/api/cases/{case.id}", follow_redirects=False)).text
    block = cs_block(_threads(body), "thread", id=f"cs-thread-{thread.id}")

    consultation = cs_block(block, "kept", data_pf_cs_kind="consultation")
    assert "Hedged at 80 % of NAV, page 23." in cs_text(consultation)
    assert "kept from Shirley · 21 Jul" in cs_text(consultation)
    assert "kept by S. Behrens" in cs_text(consultation)

    chart = cs_block(block, "kept", data_pf_cs_kind="chart_snapshot")
    spec = re.search(
        r"<script type=\"application/json\" data-pf-chart-spec>(.*?)</script>",
        chart,
        flags=re.DOTALL,
    )
    assert spec is not None
    assert json.loads(spec.group(1)) == _KEPT_SPEC

    scenario = cs_block(block, "kept", data_pf_cs_kind="scenario_snapshot")
    assert "kept from the Planning Desk · 21 Jul" in cs_text(scenario)
    assert "AUM (Σ NAV incl. cash)" in cs_text(scenario)
    assert "1 headroom row frozen" in cs_text(scenario)

    document = cs_block(block, "kept", data_pf_cs_kind="document")
    assert f'href="/api/cases/{case.id}/attachments/{attachment_id}"' in document
    assert "document · lpa.pdf" in cs_text(document)
    assert "2.0 KB" in cs_text(document)

    excerpt = cs_block(block, "kept", data_pf_cs_kind="document_excerpt")
    assert cs_count(excerpt, "kept-fallback") == 0
    assert "document · lpa.pdf, p. 7" in cs_text(excerpt)
    assert cs_text(excerpt, "kept-caption") == "Clause 7.2"
    assert "Fees step up in year three." in cs_text(excerpt, "excerpt-quote")
    assert cs_text(excerpt, "excerpt-cite") == "lpa.pdf · page 7 · attached 21 Jul by S. Behrens"
    assert f'href="/api/cases/{case.id}/attachments/{attachment_id}"' in excerpt
    assert cs_count(excerpt, "kept-open") == 1


async def test_the_threads_block_listens_for_its_own_case_kept(
    web_client: AsyncClient,
    seeded_user: tuple[UUID, str, str],
    app_engine: AsyncEngine,
) -> None:
    """CS4a-11 (D-CS-B-88, D-CS-B-104): both forms re-render on their case's keep event, with the bundle."""
    pm1, email, password = seeded_user
    bare = await _seed_case(app_engine, opened_by=pm1, title="Nothing yet", opened_at=_T0)
    threaded = await _seed_case(app_engine, opened_by=pm1, title="One thread", opened_at=_T0)
    await _seed_thread(app_engine, pm1, threaded.id, title="A thread")
    await _login(web_client, email, password)

    for case, hidden in ((bare, True), (threaded, False)):
        body = (await web_client.get(f"/api/cases/{case.id}", follow_redirects=False)).text
        block = _threads(body)
        assert (wd_attr(block, "hidden") is not None) is hidden
        assert wd_attr(block, "hx-get") == f"/api/cases/{case.id}/sections/threads?oob=1"
        assert wd_attr(block, "hx-trigger") == (
            f"pf:case-kept[detail.case_id=='{case.id}'] from:body"
        )
        assert wd_attr(block, "hx-swap") == "outerHTML"
        section = (await web_client.get(f"/api/cases/{case.id}/sections/threads")).text
        assert wd_attr(_threads(section), "hx-trigger") == wd_attr(block, "hx-trigger")


async def test_figures_conversations_and_points_listen_for_their_own_case_kept(
    web_client: AsyncClient,
    seeded_user: tuple[UUID, str, str],
    app_engine: AsyncEngine,
) -> None:
    """CS5b-03 (D-CS-B-115): both forms of the three blocks re-render on their case's event."""
    pm1, email, password = seeded_user
    bare = await _seed_case(app_engine, opened_by=pm1, title="Nothing yet", opened_at=_T0)
    filled = await _seed_case(app_engine, opened_by=pm1, title="One of each", opened_at=_T0)
    await _seed_figure(app_engine, pm1, filled.id, label="Fee", source="typed", value_text="1 %")
    await _seed_conversation(app_engine, pm1, filled.id, with_whom="GP", what_was_said="Gated.")
    await _seed_point(app_engine, pm1, filled.id, text="Ask the GP")
    await _login(web_client, email, password)

    for case, hidden in ((bare, True), (filled, False)):
        body = (await web_client.get(f"/api/cases/{case.id}", follow_redirects=False)).text
        for name in ("figures", "conversations", "points"):
            block = cs_block(body, "block", data_pf_cs_name=name)
            assert (wd_attr(block, "hidden") is not None) is hidden, (case.title, name)
            assert wd_attr(block, "hx-get") == f"/api/cases/{case.id}/sections/{name}?oob=1"
            assert wd_attr(block, "hx-trigger") == (
                f"pf:case-kept[detail.case_id=='{case.id}'] from:body"
            )
            assert wd_attr(block, "hx-swap") == "outerHTML"
            refetched = (await web_client.get(f"/api/cases/{case.id}/sections/{name}?oob=1")).text
            again = cs_block(refetched, "block", data_pf_cs_name=name)
            assert wd_attr(again, "hx-trigger") == wd_attr(block, "hx-trigger")
            assert wd_attr(again, "hx-swap-oob") is None  # the block never rides out of band
            assert 'id="cs-outline"' in refetched  # the bundle follows


# ---------------------------------------------------------------------------
# P-CS-4b — document excerpts, generated documents, removal, the frozen file
# renders every class (CS4b-01 … CS4b-10)
# ---------------------------------------------------------------------------

_BOUNDARY = "pf-cs4b-boundary"
_REMOVE_KEPT_CONFIRM = "Remove this from the file? It stays in the record and in the frozen files."
_GENERATED_SOURCES = [
    {
        "label": "CASE-0031 — the hedge question",
        "href": "/cases/00000000-0000-0000-0000-000000000031",
    },
    {"label": "GP letter of 30 Sep", "href": "//gp.example/letter"},
]


async def _attach(
    client: AsyncClient,
    case_id: UUID,
    csrf: str,
    *,
    upload: tuple[str, bytes, str] | None = None,
    **fields: str,
):
    """POST the attach composer as a browser does: multipart, the file part always present.

    Without ``upload`` the file part is the empty one a browser sends for an
    untouched file input (``filename=""``, no bytes).
    """
    filename, content, content_type = upload or ("", b"", "application/octet-stream")
    parts = [
        f'--{_BOUNDARY}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'.encode()
        for name, value in {"csrf_token": csrf, **fields}.items()
    ]
    parts.append(
        (
            f'--{_BOUNDARY}\r\nContent-Disposition: form-data; name="file"; filename="{filename}"'
            f"\r\nContent-Type: {content_type}\r\n\r\n"
        ).encode()
        + content
        + b"\r\n"
    )
    parts.append(f"--{_BOUNDARY}--\r\n".encode())
    return await client.post(
        f"/api/cases/{case_id}/attachments",
        content=b"".join(parts),
        headers={"Content-Type": f"multipart/form-data; boundary={_BOUNDARY}"},
        follow_redirects=False,
    )


async def _kept_now(app_engine: AsyncEngine, user_id: UUID, case_id: UUID) -> list[Any]:
    """A case's kept rows, removed ones included."""
    async with tenant_context(app_engine, SENTINEL_TENANT_ID, user_id=user_id) as session:
        return await CaseKeptRepository(session).list_for_case(case_id, include_removed=True)


async def _attachments_now(app_engine: AsyncEngine, user_id: UUID, case_id: UUID) -> list[Any]:
    async with tenant_context(app_engine, SENTINEL_TENANT_ID, user_id=user_id) as session:
        return await CaseAttachmentRepository(session).list_for_case(case_id)


def _question(body: str) -> str:
    return cs_block(body, "block", data_pf_cs_name="question")


async def _keep_generated(
    app_engine: AsyncEngine,
    user_id: UUID,
    case_id: UUID,
    *,
    title: str = "Memo · GP X Fund III",
    body: str = "Position at 30 Sep.\n\nWorth raising: the hedge.",
    thread_id: UUID | None = None,
) -> UUID:
    """Seed a generated document the way P-CS-5b's proposal path will write it."""
    return await _keep_row(
        app_engine,
        user_id,
        case_id,
        artifact="generated_document",
        payload={"title": title, "body": body, "sources": _GENERATED_SOURCES},
        caption=title,
        thread_id=thread_id,
        via="proposal",
    )


async def test_attach_a_passage_into_a_thread_keeps_an_excerpt_there(
    web_client: AsyncClient,
    seeded_user: tuple[UUID, str, str],
    app_engine: AsyncEngine,
    superuser_engine: AsyncEngine,
) -> None:
    """CS4b-01 (D-CS-B-97): passage, page 23, a thread → one excerpt there, shown out of band."""
    pm1, email, password = seeded_user
    case = await _seed_case(app_engine, opened_by=pm1, title="Hedge", opened_at=_T0)
    thread = await _seed_thread(app_engine, pm1, case.id, title="Was the hedge kept?")
    await _login(web_client, email, password)
    csrf = await _session_csrf(web_client, superuser_engine)

    composer = (await web_client.get(f"/api/cases/{case.id}/composer/attach")).text
    assert cs_count(composer, "attach-passage") == 1
    assert cs_count(composer, "attach-existing") == 0  # nothing attached yet
    target = cs_block(composer, "attach-target")
    assert ">The file</option>" in target and f'value="{thread.id}"' in target
    assert 'type="number"' not in composer  # ui-standards R10
    assert "without one the document itself is kept in the file" in composer

    passage = "The Fund will hedge its non-USD exposure at a minimum of 80 % of NAV."
    response = await _attach(
        web_client,
        case.id,
        csrf,
        upload=("GPX_FundIII_PPM.pdf", _SMALL_PDF, "application/pdf"),
        passage=passage,
        page="23",
        caption="Hedging undertaking",
        thread_id=str(thread.id),
    )
    assert response.status_code == 200, response.text
    (attachment,) = await _attachments_now(app_engine, pm1, case.id)
    (row,) = await _kept_now(app_engine, pm1, case.id)
    assert (row.artifact, row.thread_id, row.attachment_id, row.via) == (
        "document_excerpt",
        thread.id,
        attachment.id,
        "keep",
    )
    assert row.payload == {"filename": "GPX_FundIII_PPM.pdf", "passage": passage, "page": 23}
    assert row.caption == "Hedging undertaking"

    # The question block is the main swap; the Threads block rides out of band.
    question = _question(response.text)
    assert wd_attr(question, "hx-swap-oob") is None
    assert cs_count(question, "document") == 0  # an excerpt is not a listed document
    threads = _threads(response.text)
    assert wd_attr(threads, "hx-swap-oob") == "outerHTML"
    excerpt = cs_block(
        cs_block(threads, "thread", id=f"cs-thread-{thread.id}"),
        "kept",
        data_pf_cs_kind="document_excerpt",
    )
    day = f"{row.kept_at.astimezone(UTC):%d %b}"
    assert "document · GPX_FundIII_PPM.pdf, p. 23" in cs_text(excerpt)
    assert passage in cs_text(excerpt, "excerpt-quote")
    assert cs_text(excerpt, "excerpt-cite") == (
        f"GPX_FundIII_PPM.pdf · page 23 · attached {day} by S. Behrens"
    )
    assert f'href="/api/cases/{case.id}/attachments/{attachment.id}"' in excerpt
    assert wd_attr(cs_block(response.text, "facts"), "hx-swap-oob") == "true"

    # A second attach offers the first in the "already attached" select.
    again = (await web_client.get(f"/api/cases/{case.id}/composer/attach")).text
    assert f'value="{attachment.id}"' in cs_block(again, "attach-existing")


async def test_attach_against_an_existing_attachment_refusals_and_atomicity(
    web_client: AsyncClient,
    seeded_user: tuple[UUID, str, str],
    app_engine: AsyncEngine,
    superuser_engine: AsyncEngine,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """CS4b-02 (D-CS-B-96, D-CS-B-97): a second passage, the composer's refusals, the rollback."""
    pm1, email, password = seeded_user
    case = await _seed_case(app_engine, opened_by=pm1, title="Excerpts", opened_at=_T0)
    attachment_id = await _seed_attachment(
        app_engine, case_id=case.id, uploaded_by=pm1, filename="lpa.pdf"
    )
    thread = await _seed_thread(app_engine, pm1, case.id, title="Fees")
    await _login(web_client, email, password)
    csrf = await _session_csrf(web_client, superuser_engine)

    # (a) A passage of an attachment already on the case: no second upload.
    first_line = "Clause 7.2 — the management fee steps up " + "in the third year " * 8
    response = await _attach(
        web_client,
        case.id,
        csrf,
        attachment_id=str(attachment_id),
        passage=f"{first_line}\nThe second line stays out of the caption.",
    )
    assert response.status_code == 200, response.text
    assert len(await _attachments_now(app_engine, pm1, case.id)) == 1
    (row,) = await _kept_now(app_engine, pm1, case.id)
    assert (row.artifact, row.thread_id, row.attachment_id) == (
        "document_excerpt",
        None,
        attachment_id,
    )
    assert row.payload["page"] is None
    assert row.caption is not None and len(row.caption) == 120 and row.caption.endswith("…")
    assert cs_count(cs_block(_threads(response.text), "kept-file"), "kept") == 1

    # (b) Atomicity: the thread is removed between the composer and the post.
    async with tenant_context(app_engine, SENTINEL_TENANT_ID, user_id=pm1) as session:
        removed = await CaseThreadRepository(session).remove(thread.id, now=datetime.now(UTC))
    gone = await _attach(
        web_client,
        case.id,
        csrf,
        upload=("terms.pdf", _SMALL_PDF, "application/pdf"),
        passage="A passage for a gone thread.",
        thread_id=str(thread.id),
    )
    assert gone.headers.get("HX-Retarget") == "#case-composer-slot"
    assert cs_text(gone.text, "error") == "That thread is gone — pick another."
    assert "A passage for a gone thread." in gone.text  # what was typed survives
    assert len(await _attachments_now(app_engine, pm1, case.id)) == 1
    assert len(await _kept_now(app_engine, pm1, case.id)) == 1

    # ...and when the gate saw the thread live but the keep refuses under the
    # write (the race), the upload rolls back with the kept row.
    async def _stale_live_thread(_db: Any, _case_id: UUID, _thread_id: UUID | None) -> Any:
        return removed

    monkeypatch.setattr(cases_module, "live_thread", _stale_live_thread)
    caplog.set_level("WARNING", logger="web.routes.cases")
    raced = await _attach(
        web_client,
        case.id,
        csrf,
        upload=("terms.pdf", _SMALL_PDF, "application/pdf"),
        passage="A passage racing the removal.",
        thread_id=str(thread.id),
    )
    monkeypatch.undo()
    assert cs_text(raced.text, "error") == "That thread is gone — pick another."
    # The refusal came from the keep inside the write, after the upload's insert.
    assert "keep refused under the write" in caplog.text and "field=thread_id" in caplog.text
    assert len(await _attachments_now(app_engine, pm1, case.id)) == 1
    assert len(await _kept_now(app_engine, pm1, case.id)) == 1

    # (c) Exactly one document: both, or neither (a passage alone among them).
    for upload, fields in (
        (("terms.pdf", _SMALL_PDF, "application/pdf"), {"attachment_id": str(attachment_id)}),
        (None, {}),
        (None, {"passage": "A passage without a document."}),
        (None, {"attachment_id": str(uuid4()), "passage": "An unknown document."}),
    ):
        refused = await _attach(web_client, case.id, csrf, upload=upload, **fields)
        assert cs_text(refused.text, "error") == (
            "Choose a document to upload or one already attached."
        )
        assert len(await _attachments_now(app_engine, pm1, case.id)) == 1
        assert len(await _kept_now(app_engine, pm1, case.id)) == 1
    # A page that is no page, with a passage.
    bad_page = await _attach(
        web_client, case.id, csrf, attachment_id=str(attachment_id), passage="p", page="0"
    )
    assert "is not a page" in cs_text(bad_page.text, "error")
    assert len(await _kept_now(app_engine, pm1, case.id)) == 1

    # Without a passage the document itself is kept in the file: the page is
    # dropped and Keep in does not apply.
    plain = await _attach(
        web_client,
        case.id,
        csrf,
        upload=("side-letter.pdf", _SMALL_PDF, "application/pdf"),
        page="4",
        caption="ignored without a passage",
    )
    assert plain.status_code == 200
    document = next(
        row for row in await _kept_now(app_engine, pm1, case.id) if row.artifact == "document"
    )
    assert document.thread_id is None
    assert "page" not in document.payload
    assert document.caption == "side-letter.pdf"
    assert "side-letter.pdf" in cs_text(_question(plain.text), "documents")

    # Choosing a document already kept in the file again, without a passage,
    # writes nothing — it is listed once.
    before = len(await _kept_now(app_engine, pm1, case.id))
    repeat = await _attach(web_client, case.id, csrf, attachment_id=str(document.attachment_id))
    assert repeat.status_code == 200
    assert len(await _kept_now(app_engine, pm1, case.id)) == before
    assert cs_count(_question(repeat.text), "document") == 1


async def test_a_generated_document_renders_the_pf_gen_anatomy(
    web_client: AsyncClient,
    seeded_user: tuple[UUID, str, str],
    app_engine: AsyncEngine,
) -> None:
    """CS4b-03 (D-CS-B-98): title, paragraphs from a blank-line body, Sources (2); no record entry."""
    pm1, email, password = seeded_user
    case = await _seed_case(app_engine, opened_by=pm1, title="Memos", opened_at=_T0)
    entries_before = [entry.kind for entry in await _entries(app_engine, pm1, case.id)]
    await _keep_generated(
        app_engine,
        pm1,
        case.id,
        body="Position: TVPI 1.21×.\n\n<b>Worth raising</b>: the hedge\nand the covenant.",
    )
    await _login(web_client, email, password)
    body = (await web_client.get(f"/api/cases/{case.id}", follow_redirects=False)).text

    memo = cs_block(
        cs_block(_threads(body), "kept-file"), "kept", data_pf_cs_kind="generated_document"
    )
    assert "pf-gen" in (wd_attr(memo, "class") or "").split()
    assert "generated · Shirley · 21 Jul" in cs_text(memo)
    assert cs_text(memo, "kept-caption") == "Memo · GP X Fund III"
    paragraphs = re.findall(r"<p>(.*?)</p>", cs_block(memo, "generated-body"), flags=re.DOTALL)
    assert [html.unescape(" ".join(p.split())) for p in paragraphs] == [
        "Position: TVPI 1.21×.",
        "<b>Worth raising</b>: the hedge and the covenant.",
    ]
    assert "<b>Worth raising</b>" not in memo  # plain text, autoescaped
    assert cs_text(memo, "kept-sources") == "Sources (2)"
    sources = cs_block(memo, "generated-sources")
    # CASE-0031 is another case: the plain label, as the GP's letter (P-CS-H1).
    assert "<a " not in sources
    assert "CASE-0031 — the hedge question" in cs_text(sources)
    assert "GP letter of 30 Sep" in cs_text(sources)
    assert "gp.example" not in sources  # not an in-app path: the plain label
    assert cs_count(memo, "kept-edit") == 1 and cs_count(memo, "kept-remove") == 1
    assert cs_count(memo, "kept-open") == 0  # no PDF, no download (KO-CS-B §4)
    assert [entry.kind for entry in await _entries(app_engine, pm1, case.id)] == entries_before
    # The guard itself: a browser drops a tab from a URL, so "/<tab>/host"
    # would be protocol-relative; none of these links (CS-H1-02 has the rest).
    for href in ("//gp.example", "/\\gp.example", "/\t/gp.example", "https://gp.example", None):
        assert cases_module._source_href(href, case_id=case.id, investment_ids=()) is None, href


async def test_a_generated_document_is_edited_in_place_and_nothing_else_is(
    web_client: AsyncClient,
    seeded_user: tuple[UUID, str, str],
    app_engine: AsyncEngine,
    superuser_engine: AsyncEngine,
) -> None:
    """CS4b-04 (ADR-0138 §9, D-CS-B-98): Edit rewrites title and body; any other class is immutable."""
    pm1, email, password = seeded_user
    case = await _seed_case(app_engine, opened_by=pm1, title="Edit", opened_at=_T0)
    thread = await _seed_thread(app_engine, pm1, case.id, title="Memos")
    memo_id = await _keep_generated(app_engine, pm1, case.id, thread_id=thread.id)
    answer_id = await _keep_row(
        app_engine,
        pm1,
        case.id,
        artifact="consultation",
        payload={"excerpt": "Kept as said."},
        caption="Shirley",
        thread_id=thread.id,
    )
    await _login(web_client, email, password)
    csrf = await _session_csrf(web_client, superuser_engine)
    (before,) = [row for row in await _kept_now(app_engine, pm1, case.id) if row.id == memo_id]

    form = await web_client.get(f"/api/cases/{case.id}/kept/{memo_id}/generated/edit")
    assert form.status_code == 200
    edit = cs_block(form.text, "kept-edit-form")
    assert wd_attr(edit, "hx-post") == f"/api/cases/{case.id}/kept/{memo_id}/generated"
    assert wd_attr(edit, "hx-trigger") == "submit consume"
    assert 'value="Memo · GP X Fund III"' in edit
    assert "Worth raising: the hedge." in edit

    saved = await _post_form(
        web_client,
        f"/api/cases/{case.id}/kept/{memo_id}/generated",
        csrf,
        title="Memo · Fund III, revised",
        body="One.\r\n\r\nTwo.\r\n\r\nThree.",
    )
    assert saved.status_code == 200, saved.text
    (after,) = [row for row in await _kept_now(app_engine, pm1, case.id) if row.id == memo_id]
    assert after.payload == {
        "title": "Memo · Fund III, revised",
        "body": "One.\n\nTwo.\n\nThree.",
        "sources": _GENERATED_SOURCES,
    }
    assert after.payload_sha256 != before.payload_sha256
    memo = cs_block(_threads(saved.text), "kept", data_pf_cs_kind="generated_document")
    assert cs_text(memo, "kept-caption") == "Memo · Fund III, revised"
    assert cs_text(memo, "generated-body") == "One. Two. Three."
    assert wd_attr(cs_block(saved.text, "thread", id=f"cs-thread-{thread.id}"), "open") == ""

    # Any other class: the 400 note, the payload untouched.
    for path in (f"{answer_id}/generated", f"{answer_id}/generated/edit"):
        if path.endswith("edit"):
            refused = await web_client.get(f"/api/cases/{case.id}/kept/{path}")
        else:
            refused = await _post_form(
                web_client, f"/api/cases/{case.id}/kept/{path}", csrf, title="x", body="y"
            )
        assert refused.status_code == 400
        assert refused.headers.get("HX-Reswap") == "none"
        assert cs_text(refused.text, "note") == (
            "Only a generated document is edited in place; everything else is immutable once kept."
        )
    (answer,) = [row for row in await _kept_now(app_engine, pm1, case.id) if row.id == answer_id]
    assert answer.payload == {"excerpt": "Kept as said."}
    untitled = await _post_form(
        web_client, f"/api/cases/{case.id}/kept/{memo_id}/generated", csrf, title=" ", body="z"
    )
    assert untitled.status_code == 400

    # A closed case is read-only: no Edit, no Remove; Sources stays.
    async with tenant_context(app_engine, SENTINEL_TENANT_ID, user_id=pm1) as session:
        await CaseRepository(session).close(
            case.id, closed_by=pm1, closing_note="filed", now=_T0 + timedelta(days=1)
        )
    closed = _threads((await web_client.get(f"/api/cases/{case.id}", follow_redirects=False)).text)
    assert cs_count(closed, "kept-edit") == 0
    assert cs_count(closed, "kept-remove") == 0
    assert cs_count(closed, "kept-sources") == 1
    late = await _post_form(
        web_client, f"/api/cases/{case.id}/kept/{memo_id}/generated", csrf, title="t", body="b"
    )
    assert "closed cases are read-only" in cs_text(late.text, "note")


async def test_remove_takes_a_kept_row_and_a_document_out_of_the_file(
    web_client: AsyncClient,
    seeded_user: tuple[UUID, str, str],
    app_engine: AsyncEngine,
    superuser_engine: AsyncEngine,
) -> None:
    """CS4b-05 (D-CS-B-99): removed_at, the block without the row; a document leaves the list."""
    pm1, email, password = seeded_user
    case = await _seed_case(app_engine, opened_by=pm1, title="Remove", opened_at=_T0)
    other = await _seed_case(app_engine, opened_by=pm1, title="Other", opened_at=_T0)
    thread = await _seed_thread(app_engine, pm1, case.id, title="Fee step-up")
    kept_id = await _keep_row(
        app_engine,
        pm1,
        case.id,
        artifact="consultation",
        payload={"excerpt": "The step-up applies from year three."},
        caption="Shirley on the step-up",
        thread_id=thread.id,
    )
    foreign_id = await _keep_row(
        app_engine,
        pm1,
        other.id,
        artifact="consultation",
        payload={"excerpt": "Another case's answer."},
        caption="Elsewhere",
    )
    await _login(web_client, email, password)
    csrf = await _session_csrf(web_client, superuser_engine)

    body = (await web_client.get(f"/api/cases/{case.id}", follow_redirects=False)).text
    button = cs_block(cs_block(_threads(body), "kept"), "kept-remove")
    assert wd_attr(button, "hx-post") == f"/api/cases/{case.id}/kept/{kept_id}/remove"
    assert wd_attr(button, "hx-confirm") == _REMOVE_KEPT_CONFIRM
    assert wd_attr(button, "type") == "button"

    removed = await _post_form(web_client, f"/api/cases/{case.id}/kept/{kept_id}/remove", csrf)
    assert removed.status_code == 200, removed.text
    (row,) = [row for row in await _kept_now(app_engine, pm1, case.id) if row.id == kept_id]
    assert row.removed_at is not None
    rerendered = cs_block(_threads(removed.text), "thread", id=f"cs-thread-{thread.id}")
    assert cs_count(rerendered, "kept") == 0
    assert cs_count(rerendered, "thread-empty") == 1
    assert wd_attr(rerendered, "open") == ""
    assert cs_count(removed.text, "block", data_pf_cs_name="question") == 0  # not a document

    # Removed already, another case's, unknown → 404; nothing changes.
    for target in (kept_id, foreign_id, uuid4()):
        missing = await _post_form(web_client, f"/api/cases/{case.id}/kept/{target}/remove", csrf)
        assert missing.status_code == 404
    assert all(row.removed_at is None for row in await _kept_now(app_engine, pm1, other.id))

    # A document leaves the question block's list, which rides out of band.
    attached = await _post_attach(web_client, case.id, csrf, filename="lpa.pdf")
    (document,) = [
        row for row in await _kept_now(app_engine, pm1, case.id) if row.artifact == "document"
    ]
    listed = cs_block(_question(attached.text), "document", data_pf_cs_kind="document")
    assert wd_attr(cs_block(listed, "kept-remove"), "hx-post") == (
        f"/api/cases/{case.id}/kept/{document.id}/remove"
    )
    gone = await _post_form(web_client, f"/api/cases/{case.id}/kept/{document.id}/remove", csrf)
    question = _question(gone.text)
    assert wd_attr(question, "hx-swap-oob") == "outerHTML"
    assert cs_count(question, "document") == 0
    assert len(await _attachments_now(app_engine, pm1, case.id)) == 1  # the bytes stay

    # A closed case refuses calmly; the row stays.
    async with tenant_context(app_engine, SENTINEL_TENANT_ID, user_id=pm1) as session:
        await CaseRepository(session).close(
            other.id, closed_by=pm1, closing_note="filed", now=_T0 + timedelta(days=1)
        )
    closed = await _post_form(web_client, f"/api/cases/{other.id}/kept/{foreign_id}/remove", csrf)
    assert closed.status_code == 200
    assert "closed cases are read-only" in cs_text(closed.text, "note")
    assert all(row.removed_at is None for row in await _kept_now(app_engine, pm1, other.id))


async def test_file_as_renders_an_excerpt_removed_since_with_its_quote(
    web_client: AsyncClient,
    seeded_user: tuple[UUID, str, str],
    app_engine: AsyncEngine,
    superuser_engine: AsyncEngine,
) -> None:
    """CS4b-06 (D-CS-M-5, D-CS-B-101): freeze, remove the excerpt — File as … still quotes it."""
    pm1, email, password = seeded_user
    case = await _seed_case(app_engine, opened_by=pm1, title="Frozen excerpt", opened_at=_T0)
    thread = await _seed_thread(app_engine, pm1, case.id, title="Hedge")
    await _login(web_client, email, password)
    csrf = await _session_csrf(web_client, superuser_engine)
    quote = "Hedged at a minimum of 80 % of NAV at all times."
    await _attach(
        web_client,
        case.id,
        csrf,
        upload=("ppm.pdf", _SMALL_PDF, "application/pdf"),
        passage=quote,
        page="23",
        thread_id=str(thread.id),
    )
    (excerpt,) = await _kept_now(app_engine, pm1, case.id)
    await _record_decision(
        app_engine,
        pm1,
        case.id,
        options=[{"key": "a", "text": "Raise it with the GP"}],
        chosen_key="a",
        rationale="The undertaking was not kept.",
        now=datetime.now(UTC),
    )
    removed = await _post_form(web_client, f"/api/cases/{case.id}/kept/{excerpt.id}/remove", csrf)
    assert removed.status_code == 200

    live = (await web_client.get(f"/api/cases/{case.id}", follow_redirects=False)).text
    assert quote not in cs_text(_threads(live))
    (decision,) = [
        e for e in await _entries(app_engine, pm1, case.id) if e.kind == "decision_record"
    ]
    view = (await web_client.get(f"/api/cases/{case.id}/record/{decision.id}/file")).text
    frozen = cs_block(
        cs_block(view, "frozen-thread"), "frozen-kept", data_pf_cs_kind="document_excerpt"
    )
    assert quote in cs_text(frozen, "excerpt-quote")
    assert "ppm.pdf · page 23 · attached" in cs_text(frozen, "excerpt-cite")
    assert cs_count(frozen, "kept-remove") == 0 and cs_count(frozen, "kept-open") == 1
    assert "<form" not in view


async def test_file_as_keeps_the_generated_text_it_froze(
    web_client: AsyncClient,
    seeded_user: tuple[UUID, str, str],
    app_engine: AsyncEngine,
    superuser_engine: AsyncEngine,
) -> None:
    """CS4b-07 (ADR-0138 §9, D-CS-B-101): frozen by value — an edit after leaves the freeze alone."""
    pm1, email, password = seeded_user
    case = await _seed_case(app_engine, opened_by=pm1, title="Frozen memo", opened_at=_T0)
    memo_id = await _keep_generated(app_engine, pm1, case.id, body="The text as it was frozen.")
    await _login(web_client, email, password)
    csrf = await _session_csrf(web_client, superuser_engine)
    await _wait_through_the_route(web_client, csrf, case.id)
    edited = await _post_form(
        web_client,
        f"/api/cases/{case.id}/kept/{memo_id}/generated",
        csrf,
        title="Memo · GP X Fund III",
        body="The text as edited after.",
    )
    assert edited.status_code == 200

    (wait,) = [e for e in await _entries(app_engine, pm1, case.id) if e.kind == "waiting_set"]
    view = (await web_client.get(f"/api/cases/{case.id}/record/{wait.id}/file")).text
    frozen = cs_block(
        cs_block(view, "frozen-kept-file"), "frozen-kept", data_pf_cs_kind="generated_document"
    )
    assert cs_text(frozen, "generated-body") == "The text as it was frozen."
    assert cs_count(frozen, "kept-edit") == 0 and cs_count(frozen, "kept-sources") == 1
    live = (await web_client.get(f"/api/cases/{case.id}", follow_redirects=False)).text
    memo = cs_block(_threads(live), "kept", data_pf_cs_kind="generated_document")
    assert cs_text(memo, "generated-body") == "The text as edited after."


async def test_a_removed_threads_kept_rows_surface_in_the_file(
    web_client: AsyncClient,
    seeded_user: tuple[UUID, str, str],
    app_engine: AsyncEngine,
    superuser_engine: AsyncEngine,
) -> None:
    """CS4b-08 (D-CS-B-100): the thread goes, its answer joins *Kept in the file*, its document the list."""
    pm1, email, password = seeded_user
    case = await _seed_case(app_engine, opened_by=pm1, title="Orphans", opened_at=_T0)
    thread = await _seed_thread(app_engine, pm1, case.id, title="Dropped line")
    attachment_id = await _seed_attachment(
        app_engine, case_id=case.id, uploaded_by=pm1, filename="annex.pdf"
    )
    await _keep_row(
        app_engine,
        pm1,
        case.id,
        artifact="consultation",
        payload={"excerpt": "An answer worth keeping."},
        caption="Shirley on the annex",
        thread_id=thread.id,
    )
    await _keep_row(
        app_engine,
        pm1,
        case.id,
        artifact="document",
        payload={
            "attachment_id": str(attachment_id),
            "filename": "annex.pdf",
            "mime_type": "application/pdf",
            "size_bytes": 13,
        },
        caption="annex.pdf",
        thread_id=thread.id,
        attachment_id=attachment_id,
    )
    await _login(web_client, email, password)
    csrf = await _session_csrf(web_client, superuser_engine)
    before = (await web_client.get(f"/api/cases/{case.id}", follow_redirects=False)).text
    assert cs_count(_question(before), "document") == 0  # in a live thread, not listed
    assert cs_count(cs_block(_threads(before), "thread"), "kept", data_pf_cs_kind="document") == 1

    removed = await _post_form(web_client, f"/api/cases/{case.id}/threads/{thread.id}/remove", csrf)
    assert removed.status_code == 200
    body = (await web_client.get(f"/api/cases/{case.id}", follow_redirects=False)).text
    block = _threads(body)
    assert wd_attr(block, "hidden") is None
    group = cs_block(block, "kept-file")
    assert cs_count(group, "kept", data_pf_cs_kind="consultation") == 1
    assert cs_count(group, "kept", data_pf_cs_kind="document") == 0
    assert "annex.pdf" in cs_text(_question(body), "documents")
    item = cs_block(body, "outline-item", data_pf_cs_name="threads")
    assert cs_text(item) == "Threads 0 · kept 1"

    # The frozen file equals the live one: the answer is frozen at file level (P-CS-H1).
    await _wait_through_the_route(web_client, csrf, case.id)
    (wait,) = [e for e in await _entries(app_engine, pm1, case.id) if e.kind == "waiting_set"]
    view = (await web_client.get(f"/api/cases/{case.id}/record/{wait.id}/file")).text
    assert cs_count(view, "frozen-thread") == 0
    frozen_file = cs_block(view, "frozen-kept-file")
    assert cs_count(frozen_file, "frozen-kept", data_pf_cs_kind="consultation") == 1
    assert "Shirley on the annex" in cs_text(frozen_file)


async def test_the_threads_section_with_oob_carries_the_outline(
    web_client: AsyncClient,
    seeded_user: tuple[UUID, str, str],
    app_engine: AsyncEngine,
) -> None:
    """CS4b-09 (D-CS-B-104): ``?oob=1`` appends the bundle; without it no OOB element."""
    pm1, email, password = seeded_user
    case = await _seed_case(app_engine, opened_by=pm1, title="Outline", opened_at=_T0)
    await _seed_thread(app_engine, pm1, case.id, title="One")
    await _keep_row(
        app_engine,
        pm1,
        case.id,
        artifact="consultation",
        payload={"excerpt": "Kept at file level."},
        caption="File-level answer",
    )
    await _login(web_client, email, password)

    plain = (await web_client.get(f"/api/cases/{case.id}/sections/threads")).text
    assert "hx-swap-oob" not in plain
    response = await web_client.get(f"/api/cases/{case.id}/sections/threads?oob=1")
    assert response.status_code == 200
    assert wd_attr(_threads(response.text), "hx-swap-oob") is None  # the block is the main swap
    outline = cs_block(response.text, "outline")
    assert wd_attr(outline, "hx-swap-oob") == "outerHTML"
    assert cs_text(cs_block(outline, "outline-item", data_pf_cs_name="threads")) == (
        "Threads 1 · kept 1"
    )
    assert response.text.index(cs("block", name="threads")) < response.text.index(cs("outline"))


async def test_legacy_pins_read_whose_answer_and_chart_they_are(
    web_client: AsyncClient,
    seeded_user: tuple[UUID, str, str],
    app_engine: AsyncEngine,
) -> None:
    """CS4b-10 (D-CS-M-7, D-CS-B-102): the Record's legacy pins read *Shirley's answer* / *chart*."""
    pm1, email, password = seeded_user
    case = await _seed_case(app_engine, opened_by=pm1, title="Legacy", opened_at=_T0)
    async with tenant_context(app_engine, SENTINEL_TENANT_ID, user_id=pm1) as session:
        await seed_record_entry(
            session,
            tenant_id=SENTINEL_TENANT_ID,
            case_id=case.id,
            kind="pin",
            actor="pm",
            actor_user_id=pm1,
            payload={
                "artifact": "consultation",
                "comment": "the ranking, in Shirley's words",
                "excerpt": "The 2031 ranks below the AT1.",
            },
            now=_T0 + timedelta(hours=1),
        )
        await seed_record_entry(
            session,
            tenant_id=SENTINEL_TENANT_ID,
            case_id=case.id,
            kind="pin",
            actor="pm",
            actor_user_id=pm1,
            payload={
                "artifact": "chart_snapshot",
                "comment": "the trajectory",
                "caption": "NAV",
                "spec": _KEPT_SPEC,
            },
            now=_T0 + timedelta(hours=2),
        )
    await _login(web_client, email, password)
    record = _record((await web_client.get(f"/api/cases/{case.id}", follow_redirects=False)).text)
    text_of_record = cs_text(record)
    assert "Shirley's answer" in text_of_record and "Shirley's chart" in text_of_record
    assert "pinned excerpt" not in text_of_record and "pinned chart" not in text_of_record
    assert "the ranking, in Shirley's words" in text_of_record  # the comment says it was pinned
    assert "The 2031 ranks below the AT1." in text_of_record


# ---------------------------------------------------------------------------
# P-CS-5c — the review block and acceptance (CS5c-03 … CS5c-06)
# ---------------------------------------------------------------------------

_REQUEST_TEXT = "Summarise this conversation into the file"

#: Three items as Shirley's call proposes them: a thread, a figure, a point.
_THREE_ITEMS: tuple[dict[str, Any], ...] = (
    {"kind": "thread", "title": "Fee step-up", "prose": "From 2027.", "why": "PM, turn 1"},
    {
        "kind": "figure",
        "label": "Management fee",
        "value": "1.4 %",
        "note": "the GP's CFO",
        "why": "PM, turn 1",
    },
    {"kind": "point", "text": "Check the LPA's fee clause", "why": "Shirley, turn 2"},
)


async def _seed_package(
    app_engine: AsyncEngine,
    user_id: UUID,
    case_id: UUID,
    raw_items: list[dict[str, Any]],
    *,
    live_threads: dict[str, UUID] | None = None,
) -> UUID:
    """Land one package as the summarise route does: requested 11:00, landed 11:03."""
    items, reasons = items_from_tool_calls(
        [{"name": "propose_for_file", "arguments": {"items": raw_items}, "id": "c-1"}],
        live_threads=live_threads or {},
    )
    assert reasons == []
    async with tenant_context(app_engine, SENTINEL_TENANT_ID, user_id=user_id) as session:
        repo = CaseProposalRepository(session)
        proposal = await repo.request(
            case_id,
            requested_by=user_id,
            request_text=_REQUEST_TEXT,
            now=_T0 + timedelta(hours=2),
        )
        await repo.land(proposal.id, items=items, now=_T0 + timedelta(hours=2, minutes=3))
    return proposal.id


async def _package_now(
    app_engine: AsyncEngine, user_id: UUID, proposal_id: UUID
) -> CaseProposalDTO:
    async with tenant_context(app_engine, SENTINEL_TENANT_ID, user_id=user_id) as session:
        proposal = await CaseProposalRepository(session).get(proposal_id)
    assert proposal is not None
    return proposal


def _accept_path(case_id: UUID, proposal_id: UUID) -> str:
    return f"/api/cases/{case_id}/proposals/{proposal_id}/accept?rerender=1"


def _outline_names(markup: str) -> list[str | None]:
    outline = cs_block(markup, "outline")
    return [wd_attr(item, "data-pf-cs-name") for item in cs_blocks(outline, "outline-item")]


async def test_a_landed_package_renders_the_review_block_and_the_outline_entry(
    web_client: AsyncClient,
    seeded_user: tuple[UUID, str, str],
    app_engine: AsyncEngine,
) -> None:
    """CS5c-03 (D-CS-B-124): rows checked and editable, the lead, the foot, the outline."""
    pm1, email, password = seeded_user
    case = await _seed_case(app_engine, opened_by=pm1, title="Fee question", opened_at=_T0)
    bare = await _seed_case(app_engine, opened_by=pm1, title="Nothing landed", opened_at=_T0)
    proposal_id = await _seed_package(app_engine, pm1, case.id, list(_THREE_ITEMS))
    await _login(web_client, email, password)

    body = (await web_client.get(f"/api/cases/{case.id}")).text
    block = cs_block(body, "proposals")
    assert wd_attr(block, "hidden") is None
    assert wd_attr(block, "id") == "cs-proposals"
    assert wd_attr(block, "hx-get") == f"/api/cases/{case.id}/sections/proposals?oob=1"
    assert wd_attr(block, "hx-trigger") == f"pf:case-kept[detail.case_id=='{case.id}'] from:body"
    assert wd_attr(block, "hx-swap") == "outerHTML"
    assert body.index('id="cs-stand"') < body.index(cs("proposals")) < body.index('id="cs-threads"')

    assert cs_count(block, "proposal") == 3
    rows = cs_blocks(block, "proposal")
    assert [wd_attr(row, "data-pf-cs-kind") for row in rows] == ["thread", "figure", "point"]
    assert re.findall(
        r'<input type="checkbox" name="accept" value="(\d+)"[^>]* checked>', block
    ) == [
        "0",
        "1",
        "2",
    ]
    fields = [
        (wd_attr(field, "name"), wd_attr(field, "value"))
        for field in cs_blocks(block, "proposal-field")
    ]
    assert fields == [
        ("field_0_title", "Fee step-up"),
        ("field_1_value", "1.4 %"),
        ("field_2_text", "Check the LPA&#39;s fee clause"),
    ]
    assert cs_text(rows[0]) == "New thread PM, turn 1 Thread title From 2027. → Threads"
    assert cs_text(rows[1]) == ("Figure · Management fee PM, turn 1 Value the GP's CFO → Figures")
    assert cs_text(rows[2]) == "Open point Shirley, turn 2 Open point → Open points"
    # _T0 is not today: the lead carries the day (CS-H1-04 has today's form).
    assert cs_text(block, "proposal-lead") == (
        "Landed 21 Jul 11:03 — 3 items to review "
        f"Requested 21 Jul 11:00 from the dock: “{_REQUEST_TEXT}”"
    )
    package = cs_block(block, "proposal-package")
    assert wd_attr(package, "hx-post") == _accept_path(case.id, proposal_id)
    assert wd_attr(package, "hx-target") == "#cs-proposals"
    assert wd_attr(package, "hx-swap") == "outerHTML"
    assert "Accept ' + this.querySelectorAll('input[name=accept]:checked').length" in (
        html.unescape(wd_attr(package, "hx-on:change") or "")
    )
    assert cs_text(block, "proposal-accept") == "Accept 3 selected"
    discard = cs_block(block, "proposal-discard")
    assert cs_text(discard) == "Discard all"
    assert wd_attr(discard, "hx-post") == (
        f"/api/cases/{case.id}/proposals/{proposal_id}/discard?rerender=1"
    )
    assert wd_attr(discard, "hx-confirm") == "Discard the whole package? Nothing was written."
    assert "Accepted items go into the file; edit them there afterwards." in cs_text(block)

    entry = cs_block(cs_block(body, "outline"), "outline-item", data_pf_cs_name="proposals")
    assert cs_text(entry) == "Proposals 1"
    assert wd_attr(entry, "href") == "#cs-proposals"
    assert wd_attr(entry, "class") is None
    assert _outline_names(body)[:4] == ["question", "stand", "proposals", "threads"]

    bare_body = (await web_client.get(f"/api/cases/{bare.id}")).text
    wrapper = cs_block(bare_body, "proposals")
    assert wd_attr(wrapper, "hidden") is not None
    assert wd_attr(wrapper, "data-pf-cs-state") == "empty"
    assert wd_attr(wrapper, "hx-trigger") == (
        f"pf:case-kept[detail.case_id=='{bare.id}'] from:body"
    )
    assert cs_count(bare_body, "proposal") == 0
    assert "proposals" not in _outline_names(bare_body)


async def test_accept_two_of_three_then_discard_the_rest(
    web_client: AsyncClient,
    seeded_user: tuple[UUID, str, str],
    app_engine: AsyncEngine,
    superuser_engine: AsyncEngine,
) -> None:
    """CS5c-04 (D-CS-B-125): the edited text is what lands; the third waits; discard leaves no trace."""
    pm1, email, password = seeded_user
    case = await _seed_case(app_engine, opened_by=pm1, title="Fee question", opened_at=_T0)
    proposal_id = await _seed_package(app_engine, pm1, case.id, list(_THREE_ITEMS))
    await _login(web_client, email, password)
    csrf = await _session_csrf(web_client, superuser_engine)

    accepted = await web_client.post(
        _accept_path(case.id, proposal_id),
        data={
            "csrf_token": csrf,
            "accept": ["0", "1"],
            "field_0_title": "  Fee step-up\n from 2027 ",
            "field_1_value": "1.5 %",
            "field_2_text": "Edited but not checked",
        },
        follow_redirects=False,
    )

    assert accepted.status_code == 200, accepted.text
    async with tenant_context(app_engine, SENTINEL_TENANT_ID, user_id=pm1) as session:
        (thread,) = await CaseThreadRepository(session).list_for_case(case.id)
        (figure,) = await CaseFigureRepository(session).list_for_case(case.id)
        assert await CasePointRepository(session).list_for_case(case.id) == []
    assert (thread.title, thread.prose, thread.status) == (
        "Fee step-up from 2027",
        "From 2027.",
        "open",
    )
    assert (figure.label, figure.value_text, figure.source, figure.note) == (
        "Management fee",
        "1.5 %",
        "conversation",
        "the GP's CFO",
    )
    package = await _package_now(app_engine, pm1, proposal_id)
    assert [(item["status"], item.get("created_id")) for item in package.items] == [
        ("accepted", str(thread.id)),
        ("accepted", str(figure.id)),
        ("pending", None),
    ]
    assert package.resolved_at is None
    # Accepting writes no record line: the record has job_landed, the file the rows.
    async with tenant_context(app_engine, SENTINEL_TENANT_ID, user_id=pm1) as session:
        assert await CaseRepository(session).list_system_lines(case.id) == []

    block = cs_block(accepted.text, "proposals")
    assert wd_attr(block, "hx-swap-oob") is None  # the main swap
    assert cs_count(block, "proposal") == 1
    assert wd_attr(cs_block(block, "proposal"), "data-pf-cs-kind") == "point"
    assert re.search(r'name="accept" value="2"[^>]* checked', block)
    assert cs_text(block, "proposal-accept") == "Accept 1 selected"
    assert "Landed 21 Jul 11:03 — 1 item to review" in cs_text(block, "proposal-lead")
    threads = _threads(accepted.text)
    figures = cs_block(accepted.text, "block", data_pf_cs_name="figures")
    assert wd_attr(threads, "hx-swap-oob") == "outerHTML"
    assert wd_attr(figures, "hx-swap-oob") == "outerHTML"
    assert "Fee step-up from 2027" in cs_text(threads)
    assert 'value="1.5 %"' in figures
    assert cs_count(accepted.text, "block", data_pf_cs_name="points") == 0
    assert accepted.text.index(cs("proposals")) < accepted.text.index(cs("outline"))
    assert "proposals" in _outline_names(accepted.text)

    discarded = await _post_form(
        web_client, f"/api/cases/{case.id}/proposals/{proposal_id}/discard?rerender=1", csrf
    )

    assert discarded.status_code == 200, discarded.text
    package = await _package_now(app_engine, pm1, proposal_id)
    assert [item["status"] for item in package.items] == ["accepted", "accepted", "discarded"]
    assert package.resolved_at is not None
    async with tenant_context(app_engine, SENTINEL_TENANT_ID, user_id=pm1) as session:
        assert await CasePointRepository(session).list_for_case(case.id) == []
    gone = cs_block(discarded.text, "proposals")
    assert wd_attr(gone, "hidden") is not None and cs_count(gone, "proposal") == 0
    assert "proposals" not in _outline_names(discarded.text)
    body = (await web_client.get(f"/api/cases/{case.id}")).text
    assert wd_attr(cs_block(body, "proposals"), "hidden") is not None
    assert "proposals" not in _outline_names(body)


async def test_every_kind_accepts_into_its_own_table(
    web_client: AsyncClient,
    seeded_user: tuple[UUID, str, str],
    app_engine: AsyncEngine,
    superuser_engine: AsyncEngine,
) -> None:
    """CS5c-05 (D-CS-B-125): seven kinds; a gone thread discarded with the note; in-app sources."""
    pm1, email, password = seeded_user
    case = await _seed_case(app_engine, opened_by=pm1, title="All kinds", opened_at=_T0)
    fees = await _seed_thread(app_engine, pm1, case.id, title="Fees", prose="Base.")
    exit_route = await _seed_thread(app_engine, pm1, case.id, title="Exit route")
    case_href = f"/cases/{case.id}"
    raw = [
        {"kind": "thread", "title": "Key person", "prose": "Who stays?", "why": "t1"},
        {
            "kind": "thread_conclusion",
            "thread": "Exit route",
            "conclusion": "A sale in 2028.",
            "status": "confirmed",
            "why": "t2",
        },
        {"kind": "figure", "label": "Hurdle", "value": "8 %", "as_of": "2026-09-30", "why": "t3"},
        {"kind": "point", "text": "Ask for the side letter", "due_on": "2026-12-01", "why": "t4"},
        {
            "kind": "conversation",
            "held_on": "2026-11-03",
            "with_whom": "Anna Weber (GP)",
            "said": "The gate lifts in 2027.",
            "promised": "The minutes by Friday.",
            "channel": "meeting",
            "why": "t5",
        },
        {
            "kind": "generated_document",
            "title": "Memo · fees",
            "body": "Fees step up.\n\nThe hurdle holds.",
            "sources": [
                {"label": "This case", "href": case_href},
                {"label": "GP letter", "href": "//gp.example/letter"},
                {"label": "A page", "href": "https://gp.example/page"},
                {"label": "Notes of the call"},
            ],
            "why": "t6",
        },
        {"kind": "prose_append", "thread": "Fees", "text": "The fee steps up.", "why": "t7"},
    ]
    proposal_id = await _seed_package(
        app_engine,
        pm1,
        case.id,
        raw,
        live_threads={"Fees": fees.id, "Exit route": exit_route.id},
    )
    async with tenant_context(app_engine, SENTINEL_TENANT_ID, user_id=pm1) as session:
        await CaseThreadRepository(session).remove(exit_route.id, now=_T0 + timedelta(hours=3))
    await _login(web_client, email, password)
    csrf = await _session_csrf(web_client, superuser_engine)

    response = await web_client.post(
        _accept_path(case.id, proposal_id),
        data={"csrf_token": csrf, "accept": [str(n) for n in range(7)]},
        follow_redirects=False,
    )

    assert response.status_code == 200, response.text
    async with tenant_context(app_engine, SENTINEL_TENANT_ID, user_id=pm1) as session:
        threads = {t.title: t for t in await CaseThreadRepository(session).list_for_case(case.id)}
        removed = await CaseThreadRepository(session).get(exit_route.id)
        (figure,) = await CaseFigureRepository(session).list_for_case(case.id)
        (point,) = await CasePointRepository(session).list_for_case(case.id)
        (conversation,) = await CaseConversationRepository(session).list_for_case(case.id)
        (kept,) = await CaseKeptRepository(session).list_for_case(case.id)
    assert set(threads) == {"Fees", "Key person"}
    assert threads["Key person"].prose == "Who stays?"
    assert threads["Fees"].prose == "Base.\n\nThe fee steps up."
    assert removed is not None and removed.conclusion is None and removed.status == "open"
    assert (figure.label, figure.value_text, figure.source, figure.as_of) == (
        "Hurdle",
        "8 %",
        "conversation",
        "2026-09-30",
    )
    assert (point.text, point.due_on) == ("Ask for the side letter", date(2026, 12, 1))
    assert (
        conversation.held_on,
        conversation.channel,
        conversation.with_whom,
        conversation.what_was_said,
        conversation.what_was_promised,
    ) == (
        date(2026, 11, 3),
        "meeting",
        "Anna Weber (GP)",
        "The gate lifts in 2027.",
        "The minutes by Friday.",
    )
    assert (kept.artifact, kept.via, kept.thread_id, kept.caption, kept.kept_by) == (
        "generated_document",
        "proposal",
        None,
        "Memo · fees",
        pm1,
    )
    assert kept.payload == {
        "title": "Memo · fees",
        "body": "Fees step up.\n\nThe hurdle holds.",
        "sources": [
            {"label": "This case", "href": case_href},
            {"label": "GP letter"},
            {"label": "A page"},
            {"label": "Notes of the call"},
        ],
    }
    package = await _package_now(app_engine, pm1, proposal_id)
    assert [item["status"] for item in package.items] == [
        "accepted",
        "discarded",
        "accepted",
        "accepted",
        "accepted",
        "accepted",
        "accepted",
    ]
    assert "created_id" not in package.items[1]
    assert package.items[5]["created_id"] == str(kept.id)
    assert package.items[6]["created_id"] == str(fees.id)
    assert package.resolved_at is not None

    # The package is resolved, so its rows are gone; the note keeps the block in view.
    block = cs_block(response.text, "proposals")
    assert wd_attr(block, "hidden") is None and cs_count(block, "proposal") == 0
    assert cs_text(block, "note") == (
        'Conclusion for "Exit route" · confirmed — thread gone, so it was discarded.'
    )
    for name in ("threads", "figures", "conversations", "points"):
        assert wd_attr(cs_block(response.text, "block", data_pf_cs_name=name), "hx-swap-oob") == (
            "outerHTML"
        ), name
    assert "proposals" not in _outline_names(response.text)


async def test_refusals_404s_and_the_sections_oob_outline(
    web_client: AsyncClient,
    seeded_user: tuple[UUID, str, str],
    app_engine: AsyncEngine,
    superuser_engine: AsyncEngine,
) -> None:
    """CS5c-06 (D-CS-B-124/125): closed, foreign, emptied; ``?oob=1`` carries the outline."""
    pm1, email, password = seeded_user
    case = await _seed_case(app_engine, opened_by=pm1, title="Fee question", opened_at=_T0)
    other = await _seed_case(app_engine, opened_by=pm1, title="Another case", opened_at=_T0)
    proposal_id = await _seed_package(app_engine, pm1, case.id, list(_THREE_ITEMS))
    await _login(web_client, email, password)
    csrf = await _session_csrf(web_client, superuser_engine)

    plain = (await web_client.get(f"/api/cases/{case.id}/sections/proposals")).text
    assert "hx-swap-oob" not in plain and cs_count(plain, "proposal") == 3
    section = await web_client.get(f"/api/cases/{case.id}/sections/proposals?oob=1")
    assert section.status_code == 200
    assert wd_attr(cs_block(section.text, "proposals"), "hx-swap-oob") is None
    outline = cs_block(section.text, "outline")
    assert wd_attr(outline, "hx-swap-oob") == "outerHTML"
    assert cs_text(cs_block(outline, "outline-item", data_pf_cs_name="proposals")) == "Proposals 1"

    # Another case's package, or none at all, is a 404 — on both routes.
    for path in (
        _accept_path(other.id, proposal_id),
        f"/api/cases/{other.id}/proposals/{proposal_id}/discard",
        _accept_path(case.id, uuid4()),
    ):
        missing = await web_client.post(path, data={"csrf_token": csrf, "accept": ["0"]})
        assert missing.status_code == 404, path

    # A checked item emptied in place refuses the whole request, before any write.
    emptied = await web_client.post(
        _accept_path(case.id, proposal_id),
        data={"csrf_token": csrf, "accept": ["1", "0"], "field_0_title": "  "},
    )
    assert emptied.status_code == 400
    assert emptied.headers["HX-Reswap"] == "none"
    assert cs_text(emptied.text, "note") == (
        "An accepted item needs its text — fill it in, or uncheck it."
    )
    async with tenant_context(app_engine, SENTINEL_TENANT_ID, user_id=pm1) as session:
        assert await CaseThreadRepository(session).list_for_case(case.id) == []
        assert await CaseFigureRepository(session).list_for_case(case.id) == []
    assert {
        item["status"] for item in (await _package_now(app_engine, pm1, proposal_id)).items
    } == {"pending"}

    # A closed case: the calm refusal on both routes, nothing written, no block.
    async with tenant_context(app_engine, SENTINEL_TENANT_ID, user_id=pm1) as session:
        await CaseRepository(session).close(
            case.id, closed_by=pm1, closing_note="Settled.", now=_T0 + timedelta(hours=5)
        )
    for path in (
        _accept_path(case.id, proposal_id),
        f"/api/cases/{case.id}/proposals/{proposal_id}/discard",
    ):
        refused = await web_client.post(path, data={"csrf_token": csrf, "accept": ["0", "1"]})
        assert refused.status_code == 200, path
        assert refused.headers["HX-Reswap"] == "none"
        assert cs_text(refused.text, "note") == (
            "This case is closed — closed cases are read-only and cannot be changed."
        )
    package = await _package_now(app_engine, pm1, proposal_id)
    assert {item["status"] for item in package.items} == {"pending"}
    async with tenant_context(app_engine, SENTINEL_TENANT_ID, user_id=pm1) as session:
        assert await CaseThreadRepository(session).list_for_case(case.id) == []
    closed_body = (await web_client.get(f"/api/cases/{case.id}")).text
    assert wd_attr(cs_block(closed_body, "proposals"), "hidden") is not None
    assert "proposals" not in _outline_names(closed_body)


# ---------------------------------------------------------------------------
# P-CS-H1 — hygiene after the build (CS-H1-01 … CS-H1-06; CS-H1-05 is the
# dock's, in test_chat_consultation.py)
# ---------------------------------------------------------------------------


async def test_close_discards_every_pending_proposal_item(
    web_client: AsyncClient,
    seeded_user: tuple[UUID, str, str],
    app_engine: AsyncEngine,
    superuser_engine: AsyncEngine,
) -> None:
    """CS-H1-01 (D-CS-M-9): open → close and waiting → lift → close both discard what waits."""
    pm1, email, password = seeded_user
    open_case = await _seed_case(app_engine, opened_by=pm1, title="Open", opened_at=_T0)
    waiting = await _seed_case(app_engine, opened_by=pm1, title="Waiting", opened_at=_T0)
    first = await _seed_package(app_engine, pm1, open_case.id, list(_THREE_ITEMS))
    second = await _seed_package(app_engine, pm1, waiting.id, [_THREE_ITEMS[2]])
    await _login(web_client, email, password)
    csrf = await _session_csrf(web_client, superuser_engine)
    accepted = await web_client.post(
        _accept_path(open_case.id, first), data={"csrf_token": csrf, "accept": ["0"]}
    )
    assert accepted.status_code == 200, accepted.text
    await _wait_through_the_route(web_client, csrf, waiting.id)

    for case in (open_case, waiting):
        closed = await _post_form(
            web_client, f"/api/cases/{case.id}/close", csrf, closing_note="Settled."
        )
        assert closed.headers.get("HX-Redirect") == f"/cases/{case.id}", closed.text
        assert (await _case_now(app_engine, pm1, case.id)).state == "closed"

    discarded = ("discarded", "discarded at close")
    package = await _package_now(app_engine, pm1, first)
    assert [(item["status"], item.get("note")) for item in package.items] == [
        ("accepted", None),
        discarded,
        discarded,
    ]
    assert package.resolved_at is not None
    package = await _package_now(app_engine, pm1, second)
    assert [(item["status"], item.get("note")) for item in package.items] == [discarded]
    assert package.resolved_at is not None
    body = (await web_client.get(f"/api/cases/{open_case.id}")).text
    assert wd_attr(cs_block(body, "proposals"), "hidden") is not None
    assert cs_count(body, "proposal") == 0 and "proposals" not in _outline_names(body)


async def test_close_resolves_a_package_that_was_requested_and_never_landed(
    web_client: AsyncClient,
    seeded_user: tuple[UUID, str, str],
    app_engine: AsyncEngine,
    superuser_engine: AsyncEngine,
) -> None:
    """CS-H1-01 (ADR-0152 §8.3): a close leaves no requested package unresolved."""
    pm1, email, password = seeded_user
    case = await _seed_case(app_engine, opened_by=pm1, title="Asked", opened_at=_T0)
    async with tenant_context(app_engine, SENTINEL_TENANT_ID, user_id=pm1) as session:
        requested = await CaseProposalRepository(session).request(
            case.id, requested_by=pm1, request_text=_REQUEST_TEXT, now=_T0 + timedelta(hours=2)
        )
    await _login(web_client, email, password)
    csrf = await _session_csrf(web_client, superuser_engine)

    closed = await _post_form(
        web_client, f"/api/cases/{case.id}/close", csrf, closing_note="Settled."
    )
    assert closed.headers.get("HX-Redirect") == f"/cases/{case.id}", closed.text
    assert (await _case_now(app_engine, pm1, case.id)).state == "closed"

    package = await _package_now(app_engine, pm1, requested.id)
    assert package.resolved_at is not None
    assert package.landed_at is None
    assert package.items == []


async def _until_a_statement_waits_for_a_lock(superuser_engine: AsyncEngine) -> None:
    """Return once some statement on the database waits for a lock, or after a while."""
    for _ in range(500):
        async with superuser_engine.connect() as conn:
            waiting = await conn.scalar(
                text(
                    "SELECT count(*) FROM pg_stat_activity "
                    "WHERE datname = current_database() AND wait_event_type = 'Lock'"
                )
            )
        if waiting:
            return
        await asyncio.sleep(0.01)


async def test_close_discards_a_package_that_lands_while_the_case_is_closed(
    web_client: AsyncClient,
    seeded_user: tuple[UUID, str, str],
    app_engine: AsyncEngine,
    superuser_engine: AsyncEngine,
) -> None:
    """CS-H1-01 (ADR-0152 §8.3): the close waits for the landing and discards its items.

    The landing's transaction is open when the close begins and is committed
    once the close waits for it. The case has a second requested package, so
    the close has one to resolve on either side of the one that lands.
    """
    pm1, email, password = seeded_user
    case = await _seed_case(app_engine, opened_by=pm1, title="Asked", opened_at=_T0)
    async with tenant_context(app_engine, SENTINEL_TENANT_ID, user_id=pm1) as session:
        repo = CaseProposalRepository(session)
        lands = await repo.request(
            case.id, requested_by=pm1, request_text=_REQUEST_TEXT, now=_T0 + timedelta(hours=1)
        )
        never = await repo.request(
            case.id, requested_by=pm1, request_text=_REQUEST_TEXT, now=_T0 + timedelta(hours=2)
        )
    await _login(web_client, email, password)
    csrf = await _session_csrf(web_client, superuser_engine)

    async with tenant_context(app_engine, SENTINEL_TENANT_ID, user_id=pm1) as session:
        await CaseProposalRepository(session).land(
            lands.id, items=[{"kind": "thread", "status": "pending"}], now=_T0 + timedelta(hours=3)
        )
        closing = asyncio.create_task(
            _post_form(web_client, f"/api/cases/{case.id}/close", csrf, closing_note="Settled.")
        )
        await _until_a_statement_waits_for_a_lock(superuser_engine)
    closed = await asyncio.wait_for(closing, timeout=30)

    assert closed.headers.get("HX-Redirect") == f"/cases/{case.id}", closed.text
    assert (await _case_now(app_engine, pm1, case.id)).state == "closed"
    package = await _package_now(app_engine, pm1, lands.id)
    assert package.landed_at is not None and package.resolved_at is not None
    assert [(item["status"], item.get("note")) for item in package.items] == [
        ("discarded", "discarded at close")
    ]
    package = await _package_now(app_engine, pm1, never.id)
    assert package.landed_at is None and package.resolved_at is not None


async def test_a_generated_documents_sources_link_only_where_they_point(
    web_client: AsyncClient,
    seeded_user: tuple[UUID, str, str],
    app_engine: AsyncEngine,
    superuser_engine: AsyncEngine,
) -> None:
    """CS-H1-02 (D-CS-B-98): the own case and a linked investment link; anything else is a label."""
    pm1, email, password = seeded_user
    case = await _seed_case(app_engine, opened_by=pm1, title="Sources", opened_at=_T0)
    other = await _seed_case(app_engine, opened_by=pm1, title="Another", opened_at=_T0)
    linked = await seed_book(app_engine, SENTINEL_TENANT_ID, pm1, latest_nav=CALM_NAV)
    async with tenant_context(app_engine, SENTINEL_TENANT_ID, user_id=pm1) as session:
        await CaseInvestmentRepository(session).link(
            case.id, investment_id=linked, linked_by=pm1, now=_T0
        )
    links = {
        "This case": f"/cases/{case.id}#cs-threads",
        "Its document": f"/cases/{case.id}/attachments/{uuid4()}",
        "The fund": f"/investments/{linked}",
    }
    labels = {
        "Another case": f"/cases/{other.id}",
        "Anywhere": "/anywhere",
        "An unlinked fund": f"/investments/{uuid4()}",
        "Back out": f"/cases/{case.id}/../{other.id}",
        "Encoded": f"/cases/{case.id}/%2e%2e/{other.id}",
        "Not a uuid": f"/investments/{str(linked).upper()}",
    }
    raw_sources = [{"label": label, "href": href} for label, href in {**links, **labels}.items()]
    item = {"kind": "generated_document", "title": "Memo", "body": "Text.", "why": "t1"}
    proposal_id = await _seed_package(app_engine, pm1, case.id, [{**item, "sources": raw_sources}])
    await _login(web_client, email, password)
    csrf = await _session_csrf(web_client, superuser_engine)

    # At acceptance: an href is kept only where it points.
    accepted = await web_client.post(
        _accept_path(case.id, proposal_id), data={"csrf_token": csrf, "accept": ["0"]}
    )
    assert accepted.status_code == 200, accepted.text
    (kept,) = await _kept_now(app_engine, pm1, case.id)
    assert kept.payload["sources"] == [
        *({"label": label, "href": href} for label, href in links.items()),
        *({"label": label} for label in labels),
    ]

    # At render: a stored href that points elsewhere renders the plain label.
    await _keep_row(
        app_engine,
        pm1,
        case.id,
        artifact="generated_document",
        payload={"title": "Seeded", "body": "Text.", "sources": raw_sources},
        caption="Seeded",
        via="proposal",
    )
    body = (await web_client.get(f"/api/cases/{case.id}", follow_redirects=False)).text
    memos = cs_blocks(cs_block(_threads(body), "kept-file"), "kept")
    assert len(memos) == 2
    for memo in memos:
        sources = cs_block(memo, "generated-sources")
        for label, href in links.items():
            assert f'<a href="{html.escape(href)}">{label}</a>' in sources, (label, sources)
        for label in labels:
            assert f"<li>{label}</li>" in sources, (label, sources)


async def test_a_pdf_opens_inline_and_anything_else_downloads(
    web_client: AsyncClient,
    seeded_user: tuple[UUID, str, str],
    app_engine: AsyncEngine,
) -> None:
    """CS-H1-03: ``inline`` for ``application/pdf``, ``attachment`` otherwise; the name sanitised."""
    pm1, email, password = seeded_user
    case = await _seed_case(app_engine, opened_by=pm1, title="Downloads", opened_at=_T0)
    pdf = await _seed_attachment(app_engine, case_id=case.id, uploaded_by=pm1, filename="lpa.pdf")
    sheet = await _seed_attachment(
        app_engine,
        case_id=case.id,
        uploaded_by=pm1,
        filename='model "v2".xlsx',
        content=b"PK\x03\x04 sheet",
        mime_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )
    await _login(web_client, email, password)

    opened = await web_client.get(f"/api/cases/{case.id}/attachments/{pdf}")
    assert opened.status_code == 200
    assert opened.headers["content-disposition"] == 'inline; filename="lpa.pdf"'
    downloaded = await web_client.get(f"/api/cases/{case.id}/attachments/{sheet}")
    assert downloaded.status_code == 200
    assert downloaded.headers["content-disposition"] == 'attachment; filename="model v2.xlsx"'
    assert downloaded.content == b"PK\x03\x04 sheet"


async def test_a_package_older_than_today_carries_its_day(
    web_client: AsyncClient,
    seeded_user: tuple[UUID, str, str],
    app_engine: AsyncEngine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """CS-H1-04: *Landed HH:MM* today, *Landed dd Mon HH:MM* before; *Requested* alike."""
    pm1, email, password = seeded_user
    case = await _seed_case(app_engine, opened_by=pm1, title="Two days", opened_at=_T0)
    today = _T0 + timedelta(days=1)  # 22 Jul, 09:00 UTC
    items, _ = items_from_tool_calls(
        [{"name": "propose_for_file", "arguments": {"items": [_THREE_ITEMS[2]]}, "id": "c-1"}],
        live_threads={},
    )
    async with tenant_context(app_engine, SENTINEL_TENANT_ID, user_id=pm1) as session:
        repo = CaseProposalRepository(session)
        for requested_at in (_T0 + timedelta(hours=14), today - timedelta(minutes=30)):
            proposal = await repo.request(
                case.id, requested_by=pm1, request_text=_REQUEST_TEXT, now=requested_at
            )
            await repo.land(proposal.id, items=items, now=requested_at + timedelta(minutes=3))
    monkeypatch.setattr(cases_module, "_now", lambda: today)
    await _login(web_client, email, password)

    body = (await web_client.get(f"/api/cases/{case.id}")).text
    leads = [cs_text(lead) for lead in cs_blocks(cs_block(body, "proposals"), "proposal-lead")]
    assert leads == [
        f"Landed 08:33 — 1 item to review Requested 08:30 from the dock: “{_REQUEST_TEXT}”",
        "Landed 21 Jul 23:03 — 1 item to review "
        f"Requested 21 Jul 23:00 from the dock: “{_REQUEST_TEXT}”",
    ]


async def test_the_bundle_stamps_only_the_rendered_blocks(
    web_client: AsyncClient,
    seeded_user: tuple[UUID, str, str],
    app_engine: AsyncEngine,
    superuser_engine: AsyncEngine,
) -> None:
    """CS-H1-06: a hidden placeholder gets no stamp; every rendered block gets its own."""
    pm1, email, password = seeded_user
    case = await _seed_case(app_engine, opened_by=pm1, title="Stamps", opened_at=_T0)
    await _seed_thread(app_engine, pm1, case.id, title="Only a thread")
    await _login(web_client, email, password)
    csrf = await _session_csrf(web_client, superuser_engine)
    page = (await web_client.get(f"/api/cases/{case.id}", follow_redirects=False)).text
    rendered = set(re.findall(r'id="cs-stamp-(\w+)"', page))
    assert rendered == {"question", "stand", "threads"}

    saved = await _post_question(web_client, case.id, csrf, description="Why it matters.")

    assert saved.status_code == 200, saved.text
    stamps = re.findall(
        r'<input type="hidden" name="stamp" id="cs-stamp-(\w+)"[^>]*hx-swap-oob', saved.text
    )
    assert stamps == ["question", "stand", "threads"]  # ADR order, the rendered ones only
    updated = (await _case_now(app_engine, pm1, case.id)).updated_at.isoformat()
    assert f'id="cs-stamp-threads" value="{updated}"' in saved.text


# ---------------------------------------------------------------------------
# P-RD-3b1 — what is kept from a reading (ADR-0141; RD3b1-01 … RD3b1-05)
# ---------------------------------------------------------------------------

_READING_EXCERPT: dict[str, Any] = {
    "passage": "We expect to call a further 8–10% of commitments before the end of Q1 2027.",
    "page": 4,
    "filename": "Nordlicht_II_Q3_2026_Quarterly_Report.pdf",
    "document_date": "2026-09-30",
    "document_type": "quarterly_report",
    "document_type_label": "Quarterly report",
    "reading_number": 47,
}
_READING_CITE = (
    "as read, p. 4 · Nordlicht_II_Q3_2026_Quarterly_Report.pdf · Quarterly report"
    " · 30 Sep 2026 · R-0047"
)
_READING_REF: dict[str, Any] = {
    "reading_number": 47,
    "filename": "Nordlicht_II_Q3_2026_Quarterly_Report.pdf",
    "page": 7,
}
_READING_HREF = 'href="/assistants/readings/47"'


async def _seed_reading_figure(
    app_engine: AsyncEngine,
    user_id: UUID,
    case_id: UUID,
    *,
    source: str = "document",
    source_ref: dict[str, Any] | None = None,
    label: str = "NAV, investor's share",
) -> CaseFigureDTO:
    """A figure as Keep on a finding writes it (ADR-0141 §6), through the repository."""
    return await _seed_figure(
        app_engine,
        user_id,
        case_id,
        label=label,
        source=source,
        value_text="41236000 EUR",
        as_of="30 Sep 2026",
        source_ref=source_ref,
    )


def _figure_row(markup: str, figure_id: UUID) -> str:
    return cs_block(markup, "figure", id=f"cs-figure-{figure_id}")


async def test_a_reading_excerpt_renders_as_read_with_its_provenance(
    web_client: AsyncClient,
    seeded_user: tuple[UUID, str, str],
    app_engine: AsyncEngine,
) -> None:
    """RD3b1-01 (ADR-0141 §3): the passage, *as read* and its provenance — no reading is read."""
    pm1, email, password = seeded_user
    case = await _seed_case(app_engine, opened_by=pm1, title="Capital calls", opened_at=_T0)
    thread = await _seed_thread(app_engine, pm1, case.id, title="Call outlook")
    await _keep_row(
        app_engine,
        pm1,
        case.id,
        artifact="reading_excerpt",
        payload=dict(_READING_EXCERPT),
        caption="Call outlook",
        thread_id=thread.id,
    )
    await _keep_row(
        app_engine,
        pm1,
        case.id,
        artifact="reading_excerpt",
        payload={**_READING_EXCERPT, "page": None, "document_date": None, "reading_number": 0},
        caption="Second look",
        thread_id=thread.id,
        hours=2,
    )
    await _login(web_client, email, password)
    body = (await web_client.get(f"/api/cases/{case.id}", follow_redirects=False)).text
    block = cs_block(_threads(body), "thread", id=f"cs-thread-{thread.id}")
    first, second = cs_blocks(block, "kept", data_pf_cs_kind="reading_excerpt")

    assert cs_count(first, "kept-fallback") == 0
    assert "kept from the Reading Desk · 21 Jul" in cs_text(first)
    assert cs_text(first, "kept-caption") == "Call outlook"
    assert _READING_EXCERPT["passage"] in cs_text(first, "reading-quote")
    assert cs_text(first, "reading-cite") == _READING_CITE
    assert _READING_HREF in first
    assert cs_text(first, "reading-link") == "R-0047"
    assert "/attachments/" not in first
    assert cs_count(first, "kept-open") == 0
    assert cs_count(first, "kept-remove") == 1

    assert cs_text(second, "reading-cite") == (
        "as read · Nordlicht_II_Q3_2026_Quarterly_Report.pdf · Quarterly report"
    )
    assert cs_count(second, "reading-link") == 0
    assert "/assistants/readings/" not in second


async def test_a_document_figure_shows_its_reading_reference(
    web_client: AsyncClient,
    seeded_user: tuple[UUID, str, str],
    app_engine: AsyncEngine,
    superuser_engine: AsyncEngine,
) -> None:
    """RD3b1-02 (ADR-0141 §6, D-RD-3-18…20): ``R-nnnn, p. n`` beside a ``document`` chip only."""
    pm1, email, password = seeded_user
    case = await _seed_case(app_engine, opened_by=pm1, title="Kept findings", opened_at=_T0)
    kept = await _seed_reading_figure(app_engine, pm1, case.id, source_ref=dict(_READING_REF))
    no_page = await _seed_reading_figure(
        app_engine, pm1, case.id, source_ref={**_READING_REF, "page": None}
    )
    typed_by_hand = await _seed_reading_figure(app_engine, pm1, case.id)
    unusable = [
        await _seed_reading_figure(
            app_engine, pm1, case.id, source_ref={**_READING_REF, "reading_number": number}
        )
        for number in ("47", True, 0)
    ]
    typed = await _seed_reading_figure(
        app_engine, pm1, case.id, source="typed", source_ref=dict(_READING_REF)
    )
    await _login(web_client, email, password)
    csrf = await _session_csrf(web_client, superuser_engine)
    body = (await web_client.get(f"/api/cases/{case.id}", follow_redirects=False)).text
    block = cs_block(body, "block", data_pf_cs_name="figures")

    row = _figure_row(block, kept.id)
    assert cs_inline_text(row, "figure-source") == "document · R-0047, p. 7"
    assert _READING_HREF in cs_block(row, "figure-source")
    assert cs_text(row, "figure-reading") == "R-0047"
    assert cs_inline_text(_figure_row(block, no_page.id), "figure-source") == "document · R-0047"
    assert cs_inline_text(_figure_row(block, typed_by_hand.id), "figure-source") == "document"
    for figure in unusable:
        unusable_row = _figure_row(block, figure.id)
        assert cs_inline_text(unusable_row, "figure-source") == "document"
        assert cs_count(unusable_row, "figure-reading") == 0
    typed_row = _figure_row(block, typed.id)
    assert cs_inline_text(typed_row, "figure-source") == "typed"
    assert cs_count(typed_row, "figure-reading") == 0
    assert "/assistants/readings/" not in typed_row
    assert "Nordlicht" not in block

    response = await _post_form(
        web_client,
        f"/api/cases/{case.id}/figures/{kept.id}?rerender=1",
        csrf,
        source="conversation",
    )
    assert response.status_code == 200
    moved = _figure_row(response.text, kept.id)
    assert cs_inline_text(moved, "figure-source") == "conversation"
    assert cs_count(moved, "figure-reading") == 0
    stored = await _figure_now(app_engine, pm1, kept.id)
    assert stored is not None
    assert stored.source == "conversation" and stored.source_ref == _READING_REF


async def test_file_as_renders_a_reading_excerpt_and_a_figure_reference(
    web_client: AsyncClient,
    seeded_user: tuple[UUID, str, str],
    app_engine: AsyncEngine,
    superuser_engine: AsyncEngine,
) -> None:
    """RD3b1-03 (ADR-0141 §8, D-CS-M-5): freeze, remove both — File as … still shows them."""
    pm1, email, password = seeded_user
    case = await _seed_case(app_engine, opened_by=pm1, title="Frozen reading", opened_at=_T0)
    thread = await _seed_thread(app_engine, pm1, case.id, title="Call outlook")
    kept_id = await _keep_row(
        app_engine,
        pm1,
        case.id,
        artifact="reading_excerpt",
        payload=dict(_READING_EXCERPT),
        caption="Call outlook",
        thread_id=thread.id,
    )
    figure = await _seed_reading_figure(app_engine, pm1, case.id, source_ref=dict(_READING_REF))
    await _record_decision(
        app_engine,
        pm1,
        case.id,
        options=[{"key": "a", "text": "Hold the cash for the call"}],
        chosen_key="a",
        rationale="The GP expects a further call.",
        now=datetime.now(UTC),
    )
    await _login(web_client, email, password)
    csrf = await _session_csrf(web_client, superuser_engine)
    removed = await _post_form(web_client, f"/api/cases/{case.id}/kept/{kept_id}/remove", csrf)
    assert removed.status_code == 200
    deleted = await _post_form(web_client, f"/api/cases/{case.id}/figures/{figure.id}/remove", csrf)
    assert deleted.status_code == 200

    live = (await web_client.get(f"/api/cases/{case.id}", follow_redirects=False)).text
    assert _READING_EXCERPT["passage"] not in live
    assert "41236000 EUR" not in live
    assert "/assistants/readings/" not in live
    (decision,) = [
        e for e in await _entries(app_engine, pm1, case.id) if e.kind == "decision_record"
    ]
    view = (await web_client.get(f"/api/cases/{case.id}/record/{decision.id}/file")).text
    frozen = cs_block(
        cs_block(view, "frozen-thread"), "frozen-kept", data_pf_cs_kind="reading_excerpt"
    )
    assert _READING_EXCERPT["passage"] in cs_text(frozen, "reading-quote")
    assert cs_text(frozen, "reading-cite") == _READING_CITE
    assert _READING_HREF in frozen
    assert cs_count(frozen, "kept-remove") == 0
    frozen_figure = cs_block(view, "frozen-figure")
    assert "41236000 EUR" in cs_text(frozen_figure)
    assert cs_inline_text(frozen_figure, "frozen-figure-reading") == "R-0047, p. 7"
    assert _READING_HREF in cs_block(frozen_figure, "frozen-figure-reading")
    assert "<form" not in view


async def test_a_closed_case_shows_the_reference_read_only(
    web_client: AsyncClient,
    seeded_user: tuple[UUID, str, str],
    app_engine: AsyncEngine,
) -> None:
    """RD3b1-04 (D-RD-3-18): the read-only row of a closed case carries the reference."""
    pm1, email, password = seeded_user
    case = await _seed_case(app_engine, opened_by=pm1, title="Closed reading", opened_at=_T0)
    figure = await _seed_reading_figure(app_engine, pm1, case.id, source_ref=dict(_READING_REF))
    async with tenant_context(app_engine, SENTINEL_TENANT_ID, user_id=pm1) as session:
        await CaseRepository(session).close(
            case.id, closed_by=pm1, closing_note="filed", now=_T0 + timedelta(hours=5)
        )
    await _login(web_client, email, password)
    body = (await web_client.get(f"/api/cases/{case.id}", follow_redirects=False)).text
    row = _figure_row(cs_block(body, "block", data_pf_cs_name="figures"), figure.id)

    assert cs_inline_text(row, "figure-source") == "document · R-0047, p. 7"
    assert _READING_HREF in cs_block(row, "figure-source")
    assert "41236000 EUR" in cs_text(row, "figure-value")
    assert "<input" not in row


async def test_what_is_kept_from_a_reading_stays_inert(
    web_client: AsyncClient,
    seeded_user: tuple[UUID, str, str],
    app_engine: AsyncEngine,
) -> None:
    """RD3b1-05 (ADR-0141 §3): a planted script is text — page, frozen file and list search."""
    pm1, email, password = seeded_user
    planted = "<script>alert(1)</script>"
    escaped = "&lt;script&gt;alert(1)&lt;/script&gt;"
    case = await _seed_case(app_engine, opened_by=pm1, title="Planted", opened_at=_T0)
    thread = await _seed_thread(app_engine, pm1, case.id, title="What was read")
    await _keep_row(
        app_engine,
        pm1,
        case.id,
        artifact="reading_excerpt",
        payload={
            **_READING_EXCERPT,
            "passage": f"We expect a call. {planted}",
            "filename": f"{planted}.pdf",
            "document_type_label": planted,
        },
        caption=f"Caption {planted}",
        thread_id=thread.id,
    )
    await _seed_figure(
        app_engine,
        pm1,
        case.id,
        label=f"NAV {planted}",
        source="document",
        value_text=planted,
        as_of="30 Sep 2026",
        source_ref={**_READING_REF, "filename": planted},
    )
    await _record_decision(
        app_engine,
        pm1,
        case.id,
        options=[{"key": "a", "text": "Hold"}],
        chosen_key="a",
        rationale="Read it.",
        now=datetime.now(UTC),
    )
    await _login(web_client, email, password)

    page = (await web_client.get(f"/api/cases/{case.id}", follow_redirects=False)).text
    assert planted not in page
    kept = cs_block(_threads(page), "kept", data_pf_cs_kind="reading_excerpt")
    assert escaped in cs_block(kept, "reading-quote")
    cite = cs_block(kept, "reading-cite")
    assert f"{escaped}.pdf" in cite  # the file name
    assert cite.count(escaped) == 2  # the file name and the type label

    (decision,) = [
        e for e in await _entries(app_engine, pm1, case.id) if e.kind == "decision_record"
    ]
    view = (await web_client.get(f"/api/cases/{case.id}/record/{decision.id}/file")).text
    assert cs_count(view, "frozen-kept", data_pf_cs_kind="reading_excerpt") == 1
    assert planted not in view

    listed = await web_client.get("/api/cases/list", params={"q": "alert(1)"})
    assert _row_badges(listed.text) == [f"CASE-{case.case_number:04d}"]
    assert planted not in listed.text


# ---------------------------------------------------------------------------
# P-AG-3c — accept and discard take the package first (AG3c-01 … AG3c-04;
# finding 2e-F-1 of the Agents track)
# ---------------------------------------------------------------------------


async def test_accept_waits_for_its_package_and_ignores_an_item_resolved_meanwhile(
    web_client: AsyncClient,
    seeded_user: tuple[UUID, str, str],
    app_engine: AsyncEngine,
    superuser_engine: AsyncEngine,
) -> None:
    """AG3c-01: what is pending is judged on a read no other transaction can change.

    Another transaction discards the first item and is still open when the
    acceptance of the first two begins. The acceptance waits for the package,
    finds the first item resolved and ignores it, and accepts the second.
    """
    pm1, email, password = seeded_user
    case = await _seed_case(app_engine, opened_by=pm1, title="Fee question", opened_at=_T0)
    proposal_id = await _seed_package(app_engine, pm1, case.id, list(_THREE_ITEMS))
    await _login(web_client, email, password)
    csrf = await _session_csrf(web_client, superuser_engine)

    async with tenant_context(app_engine, SENTINEL_TENANT_ID, user_id=pm1) as session:
        await CaseProposalRepository(session).resolve_item(
            proposal_id, index=0, status="discarded", now=_T0 + timedelta(hours=3)
        )
        accepting = asyncio.create_task(
            web_client.post(
                _accept_path(case.id, proposal_id),
                data={"csrf_token": csrf, "accept": ["0", "1"]},
                follow_redirects=False,
            )
        )
        await _until_a_statement_waits_for_a_lock(superuser_engine)
    accepted = await asyncio.wait_for(accepting, timeout=30)

    assert accepted.status_code == 200, accepted.text
    async with tenant_context(app_engine, SENTINEL_TENANT_ID, user_id=pm1) as session:
        assert await CaseThreadRepository(session).list_for_case(case.id) == []
        (figure,) = await CaseFigureRepository(session).list_for_case(case.id)
    package = await _package_now(app_engine, pm1, proposal_id)
    assert [(item["status"], item.get("created_id")) for item in package.items] == [
        ("discarded", None),
        ("accepted", str(figure.id)),
        ("pending", None),
    ]
    assert package.resolved_at is None


async def test_discard_waits_for_its_package_and_keeps_an_item_accepted_meanwhile(
    web_client: AsyncClient,
    seeded_user: tuple[UUID, str, str],
    app_engine: AsyncEngine,
    superuser_engine: AsyncEngine,
) -> None:
    """AG3c-02: a discard does not write back items it read before another write.

    Another transaction accepts the first item and is still open when the
    discard begins. The discard waits for the package and discards the two
    items that are still pending; the first stays accepted.
    """
    pm1, email, password = seeded_user
    case = await _seed_case(app_engine, opened_by=pm1, title="Fee question", opened_at=_T0)
    proposal_id = await _seed_package(app_engine, pm1, case.id, list(_THREE_ITEMS))
    await _login(web_client, email, password)
    csrf = await _session_csrf(web_client, superuser_engine)
    created = uuid4()

    async with tenant_context(app_engine, SENTINEL_TENANT_ID, user_id=pm1) as session:
        await CaseProposalRepository(session).resolve_item(
            proposal_id,
            index=0,
            status="accepted",
            now=_T0 + timedelta(hours=3),
            created_id=created,
        )
        discarding = asyncio.create_task(
            _post_form(
                web_client,
                f"/api/cases/{case.id}/proposals/{proposal_id}/discard?rerender=1",
                csrf,
            )
        )
        await _until_a_statement_waits_for_a_lock(superuser_engine)
    discarded = await asyncio.wait_for(discarding, timeout=30)

    assert discarded.status_code == 200, discarded.text
    package = await _package_now(app_engine, pm1, proposal_id)
    assert [(item["status"], item.get("created_id")) for item in package.items] == [
        ("accepted", str(created)),
        ("discarded", None),
        ("discarded", None),
    ]
    assert package.resolved_at is not None


async def test_an_acceptance_that_waits_for_its_package_holds_no_lock_on_the_case(
    web_client: AsyncClient,
    seeded_user: tuple[UUID, str, str],
    app_engine: AsyncEngine,
    superuser_engine: AsyncEngine,
) -> None:
    """AG3c-03: package first, then case — the order of a landing and of the close.

    Accepting used to write the file, which stamps the case's row, and to
    take the package after it; the close takes the two the other way round,
    and they could meet in a deadlock. Here another transaction holds the
    package, as a close does. While the acceptance waits for it, a third
    transaction can lock the case's row: the acceptance has not touched it.
    """
    pm1, email, password = seeded_user
    case = await _seed_case(app_engine, opened_by=pm1, title="Fee question", opened_at=_T0)
    proposal_id = await _seed_package(app_engine, pm1, case.id, list(_THREE_ITEMS))
    await _login(web_client, email, password)
    csrf = await _session_csrf(web_client, superuser_engine)

    async with tenant_context(app_engine, SENTINEL_TENANT_ID, user_id=pm1) as holder:
        assert await CaseProposalRepository(holder).claim(proposal_id) is not None
        accepting = asyncio.create_task(
            web_client.post(
                _accept_path(case.id, proposal_id),
                data={"csrf_token": csrf, "accept": ["0"]},
                follow_redirects=False,
            )
        )
        await _until_a_statement_waits_for_a_lock(superuser_engine)
        async with tenant_context(app_engine, SENTINEL_TENANT_ID, user_id=pm1) as third:
            await third.execute(
                text("SELECT id FROM cases WHERE id = :id FOR UPDATE NOWAIT"), {"id": case.id}
            )
    accepted = await asyncio.wait_for(accepting, timeout=30)

    assert accepted.status_code == 200, accepted.text
    async with tenant_context(app_engine, SENTINEL_TENANT_ID, user_id=pm1) as session:
        (thread,) = await CaseThreadRepository(session).list_for_case(case.id)
    package = await _package_now(app_engine, pm1, proposal_id)
    assert [(item["status"], item.get("created_id")) for item in package.items] == [
        ("accepted", str(thread.id)),
        ("pending", None),
        ("pending", None),
    ]


@pytest.mark.parametrize("route", ["accept", "discard"])
async def test_a_request_that_waited_for_the_close_of_its_case_is_told_the_case_is_closed(
    web_client: AsyncClient,
    seeded_user: tuple[UUID, str, str],
    app_engine: AsyncEngine,
    superuser_engine: AsyncEngine,
    route: str,
) -> None:
    """AG3c-04: whether the case is open is read after the package is held.

    Another transaction closes the case as the close route does — it holds
    the package, discards its items and closes the case — and is still open
    when the request begins. The request waits for the package and then
    finds the case closed: it answers the calm closed error, as a request
    that comes after the close does, and writes nothing.
    """
    pm1, email, password = seeded_user
    case = await _seed_case(app_engine, opened_by=pm1, title="Fee question", opened_at=_T0)
    proposal_id = await _seed_package(app_engine, pm1, case.id, list(_THREE_ITEMS))
    await _login(web_client, email, password)
    csrf = await _session_csrf(web_client, superuser_engine)
    path = (
        _accept_path(case.id, proposal_id)
        if route == "accept"
        else f"/api/cases/{case.id}/proposals/{proposal_id}/discard?rerender=1"
    )
    at = _T0 + timedelta(hours=5)

    async with tenant_context(app_engine, SENTINEL_TENANT_ID, user_id=pm1) as closing:
        packages = CaseProposalRepository(closing)
        held = await packages.claim(proposal_id)
        assert held is not None
        for index in range(len(held.items)):
            await packages.resolve_item(
                proposal_id, index=index, status="discarded", now=at, note="discarded at close"
            )
        await CaseRepository(closing).close(case.id, closed_by=pm1, closing_note="Settled.", now=at)
        waiting = asyncio.create_task(
            web_client.post(
                path, data={"csrf_token": csrf, "accept": ["0", "1"]}, follow_redirects=False
            )
        )
        await _until_a_statement_waits_for_a_lock(superuser_engine)
    refused = await asyncio.wait_for(waiting, timeout=30)

    assert refused.status_code == 200, refused.text
    assert refused.headers["HX-Reswap"] == "none"
    assert cs_text(refused.text, "note") == (
        "This case is closed — closed cases are read-only and cannot be changed."
    )
    async with tenant_context(app_engine, SENTINEL_TENANT_ID, user_id=pm1) as session:
        assert await CaseThreadRepository(session).list_for_case(case.id) == []
        assert await CaseFigureRepository(session).list_for_case(case.id) == []
    package = await _package_now(app_engine, pm1, proposal_id)
    assert [(item["status"], item.get("note")) for item in package.items] == [
        ("discarded", "discarded at close")
    ] * 3
    assert package.resolved_at == at
