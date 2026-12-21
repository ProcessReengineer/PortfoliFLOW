# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (c) 2025-2026 Sönke Pinkernelle

"""Per-area page routes — Phase 6 Block 1, sub-stream 6F-1.

One GET endpoint per area in ``modules/module_registry.py``, in the
``web/shell.py`` ``_AREAS`` sidebar order:

    * ``GET /front-office``
    * ``GET /back-office``
    * ``GET /watch-desk`` (ADR-0089)
    * ``GET /cases`` (ADR-0107; one Section, ADR-0138 §12)
    * ``GET /cases/{case_id}`` — the Cases area opened on one case (ADR-0138 §12)
    * ``GET /transactions`` (ADR-0128 §7)
    * ``GET /planning-desk`` (ADR-0104 §6)
    * ``GET /investor-communication``
    * ``GET /assistants``
    * ``GET /assistants/readings/{reading_number}`` — the Assistants area opened
      on one reading (ADR-0139 §7, §11)
    * ``GET /admin``

Each handler renders an area template that contains the area's
modules as sequential ``<section id="{slug}">`` blocks. For 6F-1 the
sections are placeholder shells with stable HTML ids; 6F-2 layers
sticky headers and a section indicator on top, 6F-3 polishes KPI
cards and tile aesthetics inside the sections, and 6F-4 re-renders
the Charts module as a universe-wide briefing surface.

The handlers also branch on the ``HX-Request`` header (via the
``is_htmx_request`` dependency on ``web/shell.py``): HTMX area
switches receive a partial fragment plus an out-of-band sidebar
update; direct navigation receives the full layout. Commit 4 of
6F-1 wires the partial branch — this commit ships the routes and
templates with the full-layout branch only; HTMX requests fall
through to the same render and still work because base.html is
emitted in full.
"""

from __future__ import annotations

import logging
from typing import cast
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates

from core.repositories._session import tenant_context
from core.repositories.case_repository import CaseRepository
from core.repositories.document_reading_repository import DocumentReadingRepository
from core.repositories.tenant_repository import TenantRepository
from core.repositories.user_repository import UserRepository
from services.auth.session import SessionDTO, SessionRepository
from web.auth import require_session
from web.routes.chat import resolve_active_brief_banner
from web.routes.data_import import load_data_import_section_context
from web.routes.market_data import load_market_data_section_context
from web.routes.transactions import prefill_query
from web.shell import is_htmx_request, landing_section_for, section_index_for

logger = logging.getLogger(__name__)
router = APIRouter()


def _templates(request: Request) -> Jinja2Templates:
    return cast(Jinja2Templates, request.app.state.templates)


async def _resolve_user_email(request: Request, session: SessionDTO) -> str:
    """Look up the authenticated user's email for the shell context.

    The area pages do not otherwise touch the database, but the
    sidebar's footer and the optional sign-out button render the
    email. Looking it up once per area render is cheap; falling
    through to a placeholder when the engine is unavailable keeps
    the page rendering even in degraded modes.

    The loaded :class:`UserDTO` is stashed on ``request.state.user``
    so the shell processor can derive ``show_super_admin_link``
    without a second round-trip — relevant for super-admins who
    happen to browse to a tenant-area URL.

    The active tenant's display name is resolved in the same tenant
    context and stashed on ``request.state.tenant_name`` (ADR-0068) via
    the ``tenant_self_visibility`` RLS policy (ADR-0035, no platform
    read needed). The shell status bar reads it from there, so every
    area shows the real tenant name instead of the placeholder; the
    Front Office welcome header reads the same value. The lookup is
    shared here because every area handler calls this helper.
    """
    engine = getattr(request.app.state, "engine", None)
    if engine is None:
        return ""
    try:
        async with tenant_context(engine, session.tenant_id, user_id=session.user_id) as db:
            await SessionRepository(db).touch_throttled(session.id)
            user = await UserRepository(db).get_by_id(session.user_id)
            if user is not None:
                request.state.user = user
            request.state.tenant_name = await TenantRepository(db).get_current_name()
            return user.email if user is not None else ""
    except Exception:  # noqa: BLE001 — degraded mode is intentional
        logger.warning("area-render: user-email lookup failed", exc_info=True)
        return ""


def _derive_first_name(display_name: str | None, email: str) -> str | None:
    """Derive a greeting first name from a display name or email (ADR-0068).

    Order of preference:

    1. The first whitespace-delimited token of ``display_name``.
    2. A capitalized email local-part — but only when it reads as a
       single name (purely alphabetic: no dots, digits, hyphens or
       ``+`` tags). Email is deliberately *not* the primary source: a
       wrong name on the very first line is worse than no name, and
       ``s.surname@`` / ``info@`` would misfire.
    3. ``None`` — the header then greets without a name.

    A raw or mangled email address is never returned.
    """
    if display_name and display_name.strip():
        return display_name.split()[0]
    local = email.split("@", 1)[0] if email else ""
    if local.isalpha():
        return local[:1].upper() + local[1:]
    return None


_AREA_BODY_PARTIALS: dict[str, str] = {
    "front_office": "_partials/areas/_front_office_body.html",
    "watch_desk": "_partials/areas/_watch_desk_body.html",
    "cases": "_partials/areas/_cases_body.html",
    "transactions": "_partials/areas/_transactions_body.html",
    "planning_desk": "_partials/areas/_planning_desk_body.html",
    "back_office": "_partials/areas/_back_office_body.html",
    "admin": "_partials/areas/_admin_body.html",
    "investor_communication": "_partials/areas/_investor_communication_body.html",
    "assistants": "_partials/areas/_assistants_body.html",
}


def _render_area(
    request: Request,
    area_slug: str,
    template_name: str,
    user_email: str,
    csrf_token: str,
    htmx: bool,
    extra_context: dict | None = None,
    shirley_state: str | None = None,
) -> HTMLResponse:
    """Render an area template, branching on the HTMX flag.

    Direct navigation (``htmx=False``) renders the full layout via
    the area template (which extends ``base.html``). HTMX area
    switches (``htmx=True``) skip the base template and emit only
    the area's body partial plus an out-of-band sidebar fragment
    that updates the active-state highlighting in place.

    HTMX scans the response for any element bearing ``hx-swap-oob``
    and pulls it out of the main swap into its own targeted swap.

    ``is_tenant_owner`` is derived here, once, for every area rather
    than by the individual handlers: it decides both the flag the body
    partials read and the sections :func:`section_index_for` projects
    into the sidebar's second level, and both branches below render
    from this one dict — so the navigation is role-aware on a direct
    load and on an HTMX area swap alike. The :class:`UserDTO` comes
    from ``request.state``, where :func:`_resolve_user_email` — which
    every area handler calls before this one — stashed it; a degraded
    render (no engine, lookup failed) leaves it unset and the flag
    ``False``, which yields the member catalogue and is the safe way
    round.

    For that reason ``extra_context`` must not carry a competing
    ``is_tenant_owner``: it is merged after the base context and would
    win the ``update``, silently overruling the derivation.

    Args:
        extra_context: Optional dict of area-specific context merged
            into the rendered template's namespace. Used by the Admin
            route to pre-load the Data Import section's Stage 1
            content server-side (sub-stream 6F-5; the surface moved
            from Front Office to Admin in the 6F-3 mid-polish).
        shirley_state: Optional initial state for the shell's Shirley
            column (P-UX-A0e) — ``"docked"`` or ``"stage"``. ``None``
            leaves ``base.html`` on its ``"closed"`` default, which is
            what every area but Assistants passes. The state is not
            persisted: a full page load resets it to whatever the
            server said here.
    """
    templates = _templates(request)
    user = getattr(request.state, "user", None)
    is_owner = user is not None and user.has_role("owner")
    context = {
        "active_area": area_slug,
        "user_email": user_email,
        "csrf_token": csrf_token,
        "is_tenant_owner": is_owner,
        "section_index": section_index_for(area_slug, is_tenant_owner=is_owner),
        "landing_section": landing_section_for(area_slug),
        "shirley_state": shirley_state,
    }
    if extra_context:
        context.update(extra_context)
    if htmx:
        body_partial = _AREA_BODY_PARTIALS[area_slug]
        return cast(
            HTMLResponse,
            templates.TemplateResponse(
                request,
                "_partials/area_fragment.html",
                {**context, "area_body_partial": body_partial},
            ),
        )

    return cast(
        HTMLResponse,
        templates.TemplateResponse(
            request,
            template_name,
            context,
        ),
    )


@router.get("/front-office", response_class=HTMLResponse)
async def front_office_view(
    request: Request,
    session: SessionDTO = Depends(require_session),
    htmx: bool = Depends(is_htmx_request),
) -> HTMLResponse:
    """Render the Front Office area page.

    Prepends a server-rendered welcome header (ADR-0068):
    ``Welcome back, {first name} — {tenant} portfolio``. The first name
    derives from the authenticated user's ``display_name``; the tenant
    name is the active tenant's own ``tenants.name``, resolved and
    stashed on ``request.state.tenant_name`` by
    :func:`_resolve_user_email`. Both degrade gracefully — a missing
    first name or tenant name simply drops that clause rather than
    failing the render.
    """
    user_email = await _resolve_user_email(request, session)
    user = getattr(request.state, "user", None)
    first_name = _derive_first_name(getattr(user, "display_name", None), user_email)
    tenant_name = getattr(request.state, "tenant_name", None)
    return _render_area(
        request,
        area_slug="front_office",
        template_name="areas/front_office.html",
        user_email=user_email,
        csrf_token=session.csrf_token,
        htmx=htmx,
        extra_context={
            "first_name": first_name,
            "tenant_name": tenant_name,
        },
    )


@router.get("/watch-desk", response_class=HTMLResponse)
async def watch_desk_view(
    request: Request,
    session: SessionDTO = Depends(require_session),
    htmx: bool = Depends(is_htmx_request),
) -> HTMLResponse:
    """Render the Watch Desk area page (ADR-0089).

    The sixth top-level Area. Its three Sections (Briefing, Journal,
    Calibration) lazy-load their bodies over HTMX, mirroring the SAA / Limits
    pattern, so this handler stays a thin shell render with no DB access —
    exactly like the other area handlers. The fourth Section, the Scenarios
    placeholder, retired with ADR-0104 §8; Feature #034 re-anchors on the
    Planning Desk.
    """
    user_email = await _resolve_user_email(request, session)
    return _render_area(
        request,
        area_slug="watch_desk",
        template_name="areas/watch_desk.html",
        user_email=user_email,
        csrf_token=session.csrf_token,
        htmx=htmx,
    )


@router.get("/cases", response_class=HTMLResponse)
async def cases_view(
    request: Request,
    session: SessionDTO = Depends(require_session),
    htmx: bool = Depends(is_htmx_request),
) -> HTMLResponse:
    """Render the Cases area page (ADR-0107, ADR-0138 §12).

    The eighth top-level Area — questions and tasks about the book kept open
    longer than one conversation. Its one Section, ``cases``, holds a host
    that lazy-loads the list (``GET /api/cases/list``) over HTMX, so this
    handler stays a thin shell render with no DB access beyond the shell's
    own user lookup. A case opens inside the same Section as its sub-surface;
    :func:`case_view` is the page URL for one case.
    """
    user_email = await _resolve_user_email(request, session)
    return _render_area(
        request,
        area_slug="cases",
        template_name="areas/cases.html",
        user_email=user_email,
        csrf_token=session.csrf_token,
        htmx=htmx,
    )


@router.get("/cases/{case_id}", response_class=HTMLResponse)
async def case_view(
    request: Request,
    case_id: UUID,
    session: SessionDTO = Depends(require_session),
    htmx: bool = Depends(is_htmx_request),
) -> HTMLResponse:
    """Render the Cases area opened on one case (ADR-0138 §12, D-CS-B-28).

    The page URL every cross-area link carries. The case is read once so an
    unknown or foreign-tenant id (``None`` under RLS) is a 404 before any shell
    renders — the entity-detail idiom; the shell then renders with the Section's
    host pointed at ``GET /api/cases/{case_id}``, which loads the file and
    writes the crumb into the Section head out of band. The file itself is not
    rendered here: the sticky head is the shell's, and the crumb reaches it only
    through a swap (``_composer_head.html``), so the page is the shell plus a
    host that loads the case — the lazy-section idiom of every area.
    """
    user_email = await _resolve_user_email(request, session)
    engine = request.app.state.engine
    async with tenant_context(engine, session.tenant_id, user_id=session.user_id) as db:
        case = await CaseRepository(db).get(case_id)
    if case is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Case not found.")
    return _render_area(
        request,
        area_slug="cases",
        template_name="areas/cases.html",
        user_email=user_email,
        csrf_token=session.csrf_token,
        htmx=htmx,
        extra_context={"cs_case_id": str(case_id)},
    )


@router.get("/transactions", response_class=HTMLResponse)
async def transactions_view(
    request: Request,
    case: str | None = None,
    point: str | None = None,
    session: SessionDTO = Depends(require_session),
    htmx: bool = Depends(is_htmx_request),
) -> HTMLResponse:
    """Render the Transactions area page (ADR-0128 §7).

    The ninth top-level Area — a trade ticket executes the decision a Case
    carries. Its three Sections (New transaction, Blotter, History) render
    placeholder bodies at this shell-registration stage (S3), so the
    handler is a thin shell render with no DB access, exactly like
    :func:`cases_view`. Every role reads the Area; owner gating of ticket
    mutations is a concern of the S4 write routes.

    ``case`` / ``point`` are a Case's *Create ticket →* (P-CS-3c,
    D-CS-B-64): both optional, shape-checked only — still no DB access —
    and handed to the static chooser as ``prefill_query``, which every tile
    appends to the composer it opens.
    """
    user_email = await _resolve_user_email(request, session)
    return _render_area(
        request,
        area_slug="transactions",
        template_name="areas/transactions.html",
        user_email=user_email,
        csrf_token=session.csrf_token,
        htmx=htmx,
        extra_context={"prefill_query": prefill_query(case, point)},
    )


@router.get("/planning-desk", response_class=HTMLResponse)
async def planning_desk_view(
    request: Request,
    session: SessionDTO = Depends(require_session),
    htmx: bool = Depends(is_htmx_request),
) -> HTMLResponse:
    """Render the Planning Desk area page (ADR-0104 §6).

    The seventh top-level Area — where the Watch Desk watches and
    raises, the Planning Desk projects and simulates. Its two Sections (Cash
    Flow Planning, Scenario Analysis) render static placeholder panels at
    this registration stage, so the handler is a thin shell render with no DB
    access. The sticky parameter strip and the lenses themselves land in the
    later steps of the strand.
    """
    user_email = await _resolve_user_email(request, session)
    return _render_area(
        request,
        area_slug="planning_desk",
        template_name="areas/planning_desk.html",
        user_email=user_email,
        csrf_token=session.csrf_token,
        htmx=htmx,
    )


@router.get("/back-office", response_class=HTMLResponse)
async def back_office_view(
    request: Request,
    session: SessionDTO = Depends(require_session),
    htmx: bool = Depends(is_htmx_request),
) -> HTMLResponse:
    """Render the Back Office area page."""
    user_email = await _resolve_user_email(request, session)
    return _render_area(
        request,
        area_slug="back_office",
        template_name="areas/back_office.html",
        user_email=user_email,
        csrf_token=session.csrf_token,
        htmx=htmx,
    )


@router.get("/admin", response_class=HTMLResponse)
async def admin_view(
    request: Request,
    session: SessionDTO = Depends(require_session),
    htmx: bool = Depends(is_htmx_request),
) -> HTMLResponse:
    """Render the Admin area page.

    Pre-loads the Data Import section's Stage 1 context
    (``recent_uploads``, ``uploader_emails``, ``max_upload_mb``) so
    the upload form and recent-uploads table render server-side on
    initial load. The Data Import surface moved here from Front
    Office in the 6F-3 mid-polish sub-stream.

    The Providers & Credentials section (ADR-0112 §6) adds nothing
    here: it is lazy, fetched by its own endpoint on first visibility,
    so its state is always read fresh rather than pre-rendered with the
    page. It replaced the eagerly pre-rendered ADR-0052 AI Settings
    section, which had to be server-rendered here because it mirrored
    in-process singleton state.

    The Users section (ADR-0121 §6) is lazy in the same way, and it is
    owner-only; so is Market Data (ADR-0126). Neither needs a flag from
    here any more — :func:`_render_area` derives ``is_tenant_owner``
    for every area and puts it in the base context, so this route
    supplies it nowhere.

    What stays local is the *cost* decision the flag also drives. Market
    Data is not lazy — it pre-renders from a schedule read — so the
    owner check below decides whether that read happens at all: a
    member's ``/admin`` does not pay a DB round-trip for a section the
    shell will not render. The context keys go missing in that case,
    harmlessly — their only consumer is the include inside the owner
    conditional.
    """
    user_email = await _resolve_user_email(request, session)
    user = getattr(request.state, "user", None)
    is_owner = user is not None and user.has_role("owner")
    data_import_ctx = await load_data_import_section_context(request, session)
    market_data_ctx = await load_market_data_section_context(request, session) if is_owner else {}
    return _render_area(
        request,
        area_slug="admin",
        template_name="areas/admin.html",
        user_email=user_email,
        csrf_token=session.csrf_token,
        htmx=htmx,
        extra_context={
            **data_import_ctx,
            **market_data_ctx,
        },
    )


@router.get("/investor-communication", response_class=HTMLResponse)
async def investor_communication_view(
    request: Request,
    session: SessionDTO = Depends(require_session),
    htmx: bool = Depends(is_htmx_request),
) -> HTMLResponse:
    """Render the Investor Communication area page."""
    user_email = await _resolve_user_email(request, session)
    return _render_area(
        request,
        area_slug="investor_communication",
        template_name="areas/investor_communication.html",
        user_email=user_email,
        csrf_token=session.csrf_token,
        htmx=htmx,
    )


@router.get("/assistants/readings/{reading_number}", response_class=HTMLResponse)
async def reading_view(
    request: Request,
    reading_number: int,
    session: SessionDTO = Depends(require_session),
    htmx: bool = Depends(is_htmx_request),
) -> HTMLResponse:
    """Render the Assistants area opened on one reading (ADR-0139 §7, §11).

    The page address of a reading, modelled on :func:`case_view`. The reading
    is read once so an unknown or foreign-tenant number (``None`` under RLS)
    is a 404 before any shell renders; a removed reading has an address too.
    The shell then renders with the Reading Desk's lazy shell asking for
    ``/scraper/section?reading=<n>``, whose frame loads the reading.

    ``landing_section`` is overridden because the server cannot see a
    fragment: this page must open on the Reading Desk, not on Shirley's
    stage, so no ``shirley_state`` is passed either.
    """
    user_email = await _resolve_user_email(request, session)
    engine = request.app.state.engine
    async with tenant_context(engine, session.tenant_id, user_id=session.user_id) as db:
        reading = await DocumentReadingRepository(db).get_by_number(reading_number)
    if reading is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Reading not found.")
    return _render_area(
        request,
        area_slug="assistants",
        template_name="areas/assistants.html",
        user_email=user_email,
        csrf_token=session.csrf_token,
        htmx=htmx,
        extra_context={"landing_section": "reading-desk", "rd_reading_number": reading_number},
    )


@router.get("/assistants", response_class=HTMLResponse)
async def assistants_view(
    request: Request,
    case: str | None = None,
    session: SessionDTO = Depends(require_session),
    htmx: bool = Depends(is_htmx_request),
) -> HTMLResponse:
    """Render the Assistants area page; Shirley herself lives in the shell.

    ADR-0051 folded the standalone ``GET /chat`` page into the
    Assistants area's ``shirley`` section; P-UX-A0e moved the
    conversation out again, into the shell's Shirley column, where it is
    reachable from every Area. What remains in the section is a pointer,
    and the chat's own context — voice, banner, CSRF — is served by
    ``GET /chat/dock`` when the dock is first opened. That is why this
    handler no longer resolves ``model_id`` or ``voice_enabled``.

    The ``?case=<id>`` marker (ADR-0107 C6) still arrives **here**,
    because that is the URL a case's "Consult Shirley" action links to.
    :func:`resolve_active_brief_banner` is called for its side effect: a
    marker naming an open case sets the session's case-brief stash, from
    which ``/chat/dock`` then renders the "Consulting for CASE-NNNN"
    banner. Malformed, unknown or closed markers are dropped silently
    (binding decision 5); the stash and banner logic lives in ``chat.py``.

    A marker that landed a live brief opens the dock on arrival, so the
    consultation the operator asked for is in front of them. The test is
    "a marker was supplied *and* a brief is now active" — a malformed
    marker arriving on top of an already-stashed case therefore also
    opens the dock, which is the harmless way round: the banner it shows
    is the true one.

    Every other arrival opens on the stage (P-GP-4): a reader who comes
    to Assistants · Shirley comes to talk to her, and the Section is only
    her pointer. ``shell.js`` keeps the same rule on the client for HTMX
    swaps and fragments — showing this Section opens the stage, showing
    any other leaves it. That is why ``/assistants#reading-desk``,
    loaded directly, ends up closed rather than on the stage: the server
    cannot see the fragment.
    """
    user_email = await _resolve_user_email(request, session)
    brief_banner = await resolve_active_brief_banner(request, session, case)
    return _render_area(
        request,
        area_slug="assistants",
        template_name="areas/assistants.html",
        user_email=user_email,
        csrf_token=session.csrf_token,
        htmx=htmx,
        shirley_state="docked" if case and brief_banner else "stage",
    )
