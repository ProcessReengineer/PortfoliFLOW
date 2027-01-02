# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (c) 2025-2026 Sönke Pinkernelle

"""The Agents Section under Assistants (ADR-0152 §10).

ADR-0152 §10.1: "A Section *Agents* under Assistants, slug `agents`, beside
Shirley and the Reading Desk. It lists the tenant's jobs: who asked, the ask,
the case, since when, the state, and the step — "step 3 of 6", or the place
in the queue and the reason."

This module serves the Section's list. The list is read by
:func:`services.agents.store.read_job_list` and worded by
:mod:`services.agents.surface`; here are the request, the role and the
filters.

* **Who reads.** Every signed-in person of the tenant, whatever their role:
  "a job is visible to whoever can read its case" (§10.5), and a case has no
  reader list. The route has no role gate. What a role may not use is not
  rendered: an auditor gets no *Asked by me*.
* **The filters** narrow the list and are never a boundary. A value a
  control does not offer is read as no filter, so an address someone edited
  lists everything rather than failing. That holds for a case no job is on.
* **Agents off** (M-AG-1 r1, view A3; D-AG-M-9). While the machine's number
  of agents is zero, or the tenant's switch is off, the Section says so
  above its list and offers no filter, so none is read. The switch governs
  starts only: a job accepted before is still listed under "At work" and is
  read again like any other.
* **Reading again** (D-AG-M-8). While a job is queued or running the list
  asks for itself again every :data:`REREAD_SECONDS`, as long as the Section
  is shown, and moves the stamp; the filter bar is left as the person holds
  it. A list without a job at work is not read again.
* **The Section reads the database and needs no runner.** The limits a
  waiting job's reason is written with are the runner's, or where the
  process has none, the same two settings the runner is built from.
* **Nothing here starts, stops or changes a job.**

An ask names holdings, so no address carries one: a filter's address holds a
state, a case's id and two flags. No log line is written here.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import UTC, datetime
from typing import Final, cast
from urllib.parse import urlencode
from uuid import UUID

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates

from core.repositories._session import tenant_context
from core.repositories.user_repository import UserDTO
from services.agents.admission import AdmissionLimits
from services.agents.store import read_job_list
from services.agents.surface import (
    AT_WORK_FILTER,
    ENDED_PAGE,
    ENDED_STATE_FILTERS,
    case_badge,
    off_note,
)
from services.agents.switch import agents_enabled_for_tenant
from services.auth.session import SessionDTO
from services.investments.credential_resolver import CredentialResolver
from web.auth import require_session
from web.permissions import get_authenticated_user
from web.settings import WebSettings

router = APIRouter()

SECTION_URL: Final = "/api/agents/section"
"""The address of the list: the lazy shell's, the filter form's and "Show older"'s."""

ENDED_PAGES_MAX: Final = 25
"""How many pages of ended jobs one list shows at most. Beyond it "Show
older" is no longer offered; a filter reaches what is older."""

REREAD_SECONDS: Final = 10
"""How many seconds pass before a list with a job at work is read again
(D-AG-M-8: "about every ten seconds")."""


@dataclass(frozen=True)
class ListFilters:
    """The filters as the controls hold them, and as the read takes them.

    Attributes:
        state: ``""``, ``"at-work"`` or one of the four final states.
        case: ``""`` or the id of a case, as text.
        mine: Whether only the reader's own jobs are listed.
        shown: How many ended jobs are shown at most.
    """

    state: str
    case: str
    mine: bool
    shown: int

    @property
    def case_id(self) -> UUID | None:
        """The case filter as an id, or ``None``."""
        return UUID(self.case) if self.case else None

    def _href(self, shown: int) -> str:
        query: dict[str, str] = {}
        if self.state:
            query["state"] = self.state
        if self.case:
            query["case"] = self.case
        if self.mine:
            query["mine"] = "1"
        if shown != ENDED_PAGE:
            query["shown"] = str(shown)
        return f"{SECTION_URL}?{urlencode(query)}" if query else SECTION_URL

    def older_href(self) -> str:
        """The address of the same list with one more page of ended jobs."""
        return self._href(self.shown + ENDED_PAGE)

    def reread_href(self) -> str:
        """The address of this very list, for reading it again."""
        return self._href(self.shown)

    def unnarrowed(self) -> ListFilters:
        """The same number of ended jobs with nothing filtered."""
        return ListFilters(state="", case="", mine=False, shown=self.shown)


def parse_filters(*, state: str, case: str, mine: str, shown: str, can_start: bool) -> ListFilters:
    """Read the filters of a request; what no control offers is no filter.

    Args:
        state: The State control's value.
        case: The Case control's value, a case's id.
        mine: The *Asked by me* flag, ``"1"`` when set.
        shown: How many ended jobs to show, a multiple of the page.
        can_start: Whether the reader's role may start a job; no other role
            is offered *Asked by me*.

    Returns:
        The filters, each within what the list offers.
    """
    if state != AT_WORK_FILTER and state not in ENDED_STATE_FILTERS:
        state = ""
    try:
        case = str(UUID(case)) if case else ""
    except ValueError:
        case = ""
    try:
        wanted = int(shown) if shown else ENDED_PAGE
    except ValueError:
        wanted = ENDED_PAGE
    pages = min(max(-(-wanted // ENDED_PAGE), 1), ENDED_PAGES_MAX)
    return ListFilters(
        state=state, case=case, mine=can_start and mine == "1", shown=pages * ENDED_PAGE
    )


def _templates(request: Request) -> Jinja2Templates:
    return cast(Jinja2Templates, request.app.state.templates)


def _now() -> datetime:
    return datetime.now(UTC)


def _limits(request: Request) -> AdmissionLimits:
    """The limits a waiting job's reason is written with."""
    runner = getattr(request.app.state, "agent_runner", None)
    if runner is not None:
        return cast(AdmissionLimits, runner.limits)
    settings = cast(WebSettings, request.app.state.settings)
    return AdmissionLimits.for_machine(
        tenant_running=settings.agent_jobs_per_tenant,
        machine_running=settings.resolved_agent_concurrency_limit(),
    )


@router.get(SECTION_URL, response_class=HTMLResponse)
async def agents_section(
    request: Request,
    state: str = "",
    case: str = "",
    mine: str = "",
    shown: str = "",
    session: SessionDTO = Depends(require_session),
    user: UserDTO = Depends(get_authenticated_user),
) -> HTMLResponse:
    """The Section's list, with its stamp out of band (ADR-0152 §10.1, §10.5).

    One table in two groups — the jobs at work, then the ended ones — or the
    Section's empty state where the tenant has no job; above it the note of
    agents that are off. The response replaces the lazy shell on the first
    load and the list itself after a filter change or "Show older"; a list
    that reads itself again takes its table from it.
    """
    can_start = user.has_role("owner", "member")
    is_owner = user.has_role("owner")
    filters = parse_filters(state=state, case=case, mine=mine, shown=shown, can_start=can_start)
    limits = _limits(request)
    now = _now()
    engine = request.app.state.engine
    async with tenant_context(engine, session.tenant_id, user_id=session.user_id) as db:
        tenant_on = await agents_enabled_for_tenant(CredentialResolver(session=db))
        off = off_note(tenant_on=tenant_on, limits=limits)
        if off is not None:
            filters = filters.unnarrowed()
        jobs = await read_job_list(
            db,
            reader_id=user.id,
            reader_is_owner=is_owner,
            limits=limits,
            now=now,
            state=filters.state or None,
            case_id=filters.case_id,
            mine=filters.mine,
            ended_shown=filters.shown,
        )
    if filters.case and all(str(mark.case_id) != filters.case for mark in jobs.cases):
        filters = replace(filters, case="")
    more_pages = filters.shown < ENDED_PAGES_MAX * ENDED_PAGE
    return cast(
        HTMLResponse,
        _templates(request).TemplateResponse(
            request,
            "_partials/agents_section.html",
            {
                "jobs": jobs,
                "filters": filters,
                "case_options": [
                    {
                        "value": str(mark.case_id),
                        "badge": case_badge(mark.case_number),
                        "title": mark.title,
                    }
                    for mark in jobs.cases
                ],
                "can_start": can_start,
                "is_owner": is_owner,
                "off": off,
                "older_href": filters.older_href() if jobs.has_older and more_pages else None,
                "reread_href": filters.reread_href(),
                "reread_seconds": REREAD_SECONDS,
                "as_of": f"{now:%Y-%m-%d %H:%M}",
            },
        ),
    )


__all__ = [
    "ENDED_PAGES_MAX",
    "REREAD_SECONDS",
    "SECTION_URL",
    "ListFilters",
    "agents_section",
    "parse_filters",
    "router",
]
