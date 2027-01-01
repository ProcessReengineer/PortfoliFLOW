# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (c) 2025-2026 Sönke Pinkernelle

"""The Agents Section's list (ADR-0152 §10.1, §10.5, §6.6; mockup M-AG-1 r1, A1 and A2).

Three kinds of test, by what they need:

* **No database, no app** — AS-01 the filters of a request; AS-02 the list's
  template rendered with autoescape, as the app renders it.
* **The app on the live compose Postgres** — AS-03 to AS-07.

Coverage
--------
* AS-01: a filter value no control offers is no filter; the number of ended
  jobs shown is a whole number of pages within the cap; *Asked by me* is
  read for a role that may start only; the address of "Show older".
* AS-02: the two groups with their heads and hooks; the empty state by role;
  a list the filters emptied; an ask, a step's title, a reason, a case's
  title and a name that carry markup and an address show both as characters.
* AS-03: the Assistants page holds the Section, its navigation entry, its
  lazy shell and the subtitle's clause.
* AS-04: a tenant without a job — the empty state, by role, with the stamp.
* AS-05: the list as each role reads it — every job for every role, the
  mark "you", the case's link, the stamp out of band, no act yet.
* AS-06: the filters through the address; an auditor is offered no *Asked
  by me* and the flag is not read for one.
* AS-07: the ended group shows a page and offers "Show older".

The words of a row are pinned in ``tests/services/agents/test_surface.py``.
"""

from __future__ import annotations

import re
from contextlib import AsyncExitStack
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from jinja2 import Environment, FileSystemLoader
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from core.repositories import (
    AgentJobCaseMark,
    AgentJobDTO,
    AgentJobRepository,
    AgentJobStepMark,
    CaseProposalRepository,
    CaseRepository,
    tenant_context,
)
from core.tenant_constants import SENTINEL_TENANT_ID
from services.agents.admission import AdmissionLimits
from services.agents.surface import ENDED_PAGE, JobList, job_row
from services.password_hashing import hash_password
from tests._db_fixtures import DATABASE_URL, DATABASE_URL_SUPERUSER
from tests.services.agents._job_seed import file_job
from web.main import create_app
from web.routes import agents as agents_routes
from web.routes.agents import ENDED_PAGES_MAX, SECTION_URL, ListFilters, parse_filters
from web.settings import WebSettings

_PASSWORD = "correct-horse-battery-staple"
#: role -> (email, display name)
_USERS: dict[str, tuple[str, str]] = {
    "owner": ("owner@ag.example", "Olivia Owner"),
    "member": ("member@ag.example", "Mark Member"),
    "auditor": ("auditor@ag.example", "Audrey Auditor"),
}
_ASKED = datetime(2026, 12, 31, 9, 0, tzinfo=UTC)
_NOW = datetime(2026, 12, 31, 10, 0, tzinfo=UTC)
_STAMP = '<span class="pf-view__asof" id="agents-asof" hx-swap-oob="outerHTML">'
_SCRIPT = "<script>alert(1)</script> see https://example.test/a?b=c"
_SCRIPT_ESCAPED = "&lt;script&gt;alert(1)&lt;/script&gt; see https://example.test/a?b=c"
_ROW = re.compile(r'<tr class="pf-table__row" data-pf-ag="row" data-pf-ag-state="([a-z]+)">')
_TEMPLATES = Path(__file__).resolve().parents[2] / "web" / "templates"
_LIMITS = AdmissionLimits(
    person_running=3, person_unfinished=6, tenant_running=3, machine_running=3
)


# ---------------------------------------------------------------------------
# AS-01: the filters of a request
# ---------------------------------------------------------------------------


def _parsed(**values: Any) -> ListFilters:
    arguments: dict[str, Any] = {
        "state": "",
        "case": "",
        "mine": "",
        "shown": "",
        "can_start": True,
    }
    arguments.update(values)
    return parse_filters(**arguments)


def test_as01_without_values_nothing_is_filtered_and_one_page_is_shown() -> None:
    filters = _parsed()
    assert filters == ListFilters(state="", case="", mine=False, shown=ENDED_PAGE)
    assert filters.case_id is None


@pytest.mark.parametrize("state", ["at-work", "landed", "stopped", "failed", "interrupted"])
def test_as01_the_state_control_offers_the_group_at_work_and_the_four_final_states(
    state: str,
) -> None:
    assert _parsed(state=state).state == state


@pytest.mark.parametrize("state", ["queued", "running", "paused", "<script>", " landed"])
def test_as01_a_state_the_control_does_not_offer_is_no_filter(state: str) -> None:
    assert _parsed(state=state).state == ""


def test_as01_the_case_filter_is_a_cases_id_or_nothing() -> None:
    case_id = uuid4()
    assert _parsed(case=str(case_id)).case_id == case_id
    assert _parsed(case=str(case_id).upper()).case == str(case_id)
    for value in ("CASE-0042", "42", "' OR 1=1 --"):
        assert _parsed(case=value) == _parsed()


def test_as01_asked_by_me_is_read_for_a_role_that_may_start_only() -> None:
    assert _parsed(mine="1").mine is True
    assert _parsed(mine="yes").mine is False
    assert _parsed(mine="1", can_start=False).mine is False


@pytest.mark.parametrize(
    ("shown", "pages"),
    [("", 1), ("0", 1), ("-40", 1), ("abc", 1), ("1", 1), ("20", 1), ("21", 2), ("40", 2)],
)
def test_as01_the_ended_jobs_shown_are_whole_pages(shown: str, pages: int) -> None:
    assert _parsed(shown=shown).shown == pages * ENDED_PAGE


def test_as01_the_pages_shown_have_a_cap() -> None:
    assert _parsed(shown=str(10**9)).shown == ENDED_PAGES_MAX * ENDED_PAGE


def test_as01_show_older_keeps_the_filters_and_asks_for_one_more_page() -> None:
    case_id = uuid4()
    assert _parsed().older_href() == f"{SECTION_URL}?shown={2 * ENDED_PAGE}"
    href = _parsed(state="failed", case=str(case_id), mine="1", shown="40").older_href()
    assert href == f"{SECTION_URL}?state=failed&case={case_id}&mine=1&shown={3 * ENDED_PAGE}"


# ---------------------------------------------------------------------------
# AS-02: the template, rendered with autoescape
# ---------------------------------------------------------------------------


def _job(state: str, **values: Any) -> AgentJobDTO:
    job = AgentJobDTO(
        id=uuid4(),
        tenant_id=uuid4(),
        case_id=_CASE.case_id,
        proposal_id=uuid4(),
        requested_by=_ANNA,
        ask="Prepare the general meeting",
        state=state,
        reason=None,
        plan=None,
        limits={},
        usage={},
        usage_estimated=False,
        requested_at=_ASKED,
        started_at=None if state == "queued" else _ASKED,
        ended_at=None if state in ("queued", "running") else _ASKED + timedelta(minutes=9),
        stopped_by=None,
        stopped_at=None,
        created_at=_ASKED,
    )
    return replace(job, **values)


_ANNA = uuid4()
_BEN = uuid4()
_CASE = AgentJobCaseMark(case_id=uuid4(), case_number=42, title="General meeting")
_PLAN = {"steps": [{"title": "Read", "instruction": "Read."}]}


def _rows(jobs: list[AgentJobDTO], *, reader: UUID = _ANNA, **values: Any) -> tuple:
    arguments: dict[str, Any] = {
        "now": _NOW,
        "reader_id": reader,
        "reader_is_owner": False,
        "limits": _LIMITS,
        "names": {_ANNA: "Anna", _BEN: "Ben"},
        "cases": {_CASE.case_id: _CASE},
    }
    arguments.update(values)
    return tuple(job_row(job, arguments.pop("steps", []), **arguments) for job in jobs)


def _render(jobs: JobList, **context: Any) -> str:
    environment = Environment(loader=FileSystemLoader(_TEMPLATES), autoescape=True)
    values: dict[str, Any] = {
        "jobs": jobs,
        "filters": _parsed(),
        "case_options": [{"value": "c-1", "badge": "CASE-0042", "title": "General meeting"}],
        "can_start": True,
        "older_href": None,
        "as_of": "2026-12-31 10:00",
    }
    values.update(context)
    return environment.get_template("_partials/agents_section.html").render(**values)


def test_as02_one_table_in_two_groups_with_their_heads() -> None:
    listed = JobList(
        any_job=True,
        running=_rows([_job("running")]),
        queued=_rows([_job("queued", reason="person"), _job("queued", requested_by=_BEN)]),
        ended=_rows([_job("failed", reason="a step failed")]),
        cases=(_CASE,),
    )
    body = _render(listed)

    assert body.count('data-pf-ag="root"') == 1
    assert body.count('<table class="pf-table" data-pf-ag="table">') == 1
    assert '<div class="pf-scroll-x"><table' in body
    assert _ROW.findall(body) == ["running", "queued", "queued", "failed"]
    assert "— 1 running · 2 queued, in the order they were asked" in body
    assert body.index("At work") < body.index("Ended") < body.index("— newest first")
    for heading in ("Ask", "Case", "Asked by", "Since", "State", "Step"):
        assert f"<th>{heading}</th>" in body
    assert '<span class="pf-state pf-state--running">Running</span>' in body
    assert (
        '<a class="pf-table__link" href="/cases/' + str(_CASE.case_id) + '">CASE-0042</a>' in body
    )
    assert 'Anna<span class="pf-self">you</span>' in body
    assert "Ben</td>" in body
    assert body.count('<div class="pf-table__actions"></div>') == 4
    assert 'data-pf-ag="older"' not in body
    assert body.rstrip().endswith(_STAMP + "As of 2026-12-31 10:00 UTC</span>")
    # Nothing of the mockup's own chrome is built.
    assert "data-mock-" not in body and "mock-flag" not in body


def test_as02_a_group_without_a_job_has_no_head() -> None:
    only_ended = _render(JobList(any_job=True, ended=_rows([_job("stopped")]), cases=(_CASE,)))
    assert "At work" not in only_ended.split("<tbody>")[1]
    assert "— newest first" in only_ended

    emptied = _render(JobList(any_job=True, cases=(_CASE,)))
    assert 'data-pf-ag="filters"' in emptied
    assert "<thead>" in emptied
    assert _ROW.findall(emptied) == []
    assert "pf-table__group" not in emptied
    assert 'data-pf-ag="empty"' not in emptied


def test_as02_show_older_is_the_last_row_of_the_ended_group() -> None:
    body = _render(
        JobList(any_job=True, ended=_rows([_job("landed", plan=_PLAN)]), has_older=True),
        older_href=f"{SECTION_URL}?shown=40",
    )
    assert (
        f'<button type="button" class="pf-btn pf-btn--quiet" hx-get="{SECTION_URL}?shown=40"'
        in body
    )
    assert body.index('data-pf-ag="older"') > body.index('data-pf-ag="row"')


def test_as02_the_filter_form_asks_for_the_list_again_and_holds_its_values() -> None:
    filters = _parsed(state="failed", case="c-1", mine="1")
    body = _render(JobList(any_job=True, cases=(_CASE,)), filters=replace(filters, case="c-1"))
    assert f'hx-get="{SECTION_URL}"' in body
    assert '<option value="failed" selected>Failed</option>' in body
    assert '<option value="" selected>' not in body
    assert '<option value="c-1" selected>CASE-0042 · General meeting</option>' in body
    assert '<input type="checkbox" name="mine" value="1" checked> Asked by me' in body

    plain = _render(JobList(any_job=True, cases=(_CASE,)))
    assert '<option value="" selected>All states</option>' in plain
    assert '<option value="" selected>All cases</option>' in plain
    assert '<input type="checkbox" name="mine" value="1"> Asked by me' in plain

    for_an_auditor = _render(JobList(any_job=True, cases=(_CASE,)), can_start=False)
    assert "Asked by me" not in for_an_auditor


def test_as02_the_empty_state_by_role() -> None:
    may_start = _render(JobList(any_job=False))
    assert '<p class="pf-empty__lead">No agent has worked here yet.</p>' in may_start
    assert "An agent is Shirley working on a longer ask in the background." in may_start
    assert '<a href="/cases">Go to Cases</a>' in may_start
    assert "<table" not in may_start and 'data-pf-ag="filters"' not in may_start
    assert _STAMP in may_start

    auditor = _render(JobList(any_job=False), can_start=False)
    assert "No agent has worked here yet." in auditor
    assert "What agents prepare for the team's cases is listed here, step by step." in auditor
    assert "Go to Cases" not in auditor and "Start agent" not in auditor


def test_as02_what_a_person_or_a_model_wrote_shows_as_characters() -> None:
    """ADR-0152 §6.6: no markup is interpreted, no address becomes a link."""
    case = replace(_CASE, title=_SCRIPT)
    steps = [
        AgentJobStepMark(
            job_id=uuid4(), position=1, kind="work", title=_SCRIPT, outcome=None, ended_at=None
        )
    ]
    running = _rows(
        [_job("running", ask=_SCRIPT, plan=_PLAN)],
        steps=steps,
        names={_ANNA: _SCRIPT},
        cases={case.case_id: case},
    )
    failed = _rows([_job("failed", reason=_SCRIPT, plan=_PLAN)])
    body = _render(
        JobList(any_job=True, running=running, ended=failed, cases=(case,)),
        case_options=[{"value": "c-1", "badge": "CASE-0042", "title": _SCRIPT}],
    )

    assert "<script>" not in body
    # The ask, the step's title, the name, the case's title twice, the reason.
    assert body.count(_SCRIPT_ESCAPED) == 6
    assert 'href="https://example.test' not in body
    assert body.count("<a ") == 2  # the two rows' links to their case, and no other


# ---------------------------------------------------------------------------
# Fixtures of the app's tests
# ---------------------------------------------------------------------------


@pytest_asyncio.fixture
async def seeded_users(superuser_engine: AsyncEngine, reset_schema: None) -> dict[str, UUID]:
    """One user per role in the Primary Tenant, each with a display name."""
    ids: dict[str, UUID] = {}
    async with superuser_engine.begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO tenants (id, name, subdomain) VALUES (:id, :name, 'minathena-capital') "
                "ON CONFLICT (id) DO NOTHING"
            ),
            {"id": str(SENTINEL_TENANT_ID), "name": "Sentinel Tenant"},
        )
        for role, (email, display_name) in _USERS.items():
            user_id = uuid4()
            await conn.execute(
                text(
                    """
                    INSERT INTO users
                        (id, tenant_id, email, display_name, password_hash, roles, is_active)
                    VALUES
                        (:id, :tid, :email, :name, :hash, ARRAY[:role]::text[], TRUE)
                    """
                ),
                {
                    "id": str(user_id),
                    "tid": str(SENTINEL_TENANT_ID),
                    "email": email,
                    "name": display_name,
                    "hash": hash_password(_PASSWORD),
                    "role": role,
                },
            )
            ids[role] = user_id
    return ids


@pytest_asyncio.fixture
async def web_client_factory(seeded_users: dict[str, UUID], monkeypatch: pytest.MonkeyPatch):
    """Yield a factory that returns ``(client, app)``, signed in as ``role``.

    The Section's clock is fixed, so a stamp and a "since" can be pinned.
    """
    monkeypatch.setattr(agents_routes, "_now", lambda: _NOW)
    settings = WebSettings(
        web_host="127.0.0.1",
        web_port=8000,
        session_cookie_name="portfoliflow_session",
        csrf_cookie_name="portfoliflow_csrf_pre_session",
        database_url=DATABASE_URL,
        database_url_superuser=DATABASE_URL_SUPERUSER,
        session_cookie_secure=False,
    )
    stack = AsyncExitStack()
    await stack.__aenter__()

    async def _make(role: str = "owner") -> tuple[AsyncClient, Any]:
        app = create_app(settings)
        await stack.enter_async_context(app.router.lifespan_context(app))
        client = AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver")
        await stack.enter_async_context(client)
        page = await client.get("/login")
        csrf = page.cookies.get("portfoliflow_csrf_pre_session")
        assert csrf is not None
        response = await client.post(
            "/login",
            data={"email": _USERS[role][0], "password": _PASSWORD, "csrf_token": csrf},
            follow_redirects=False,
        )
        assert response.status_code in (302, 303), response.text
        return client, app

    try:
        yield _make
    finally:
        await stack.aclose()


async def _case(engine: AsyncEngine, user_id: UUID, title: str) -> UUID:
    async with tenant_context(engine, SENTINEL_TENANT_ID, user_id=user_id) as session:
        case = await CaseRepository(session).create(
            title=title, opened_by=user_id, opened_actor="pm", now=_ASKED
        )
    return case.id


async def _scene(engine: AsyncEngine, users: dict[str, UUID]) -> dict[str, UUID]:
    """The member's running and queued job on one case, the owner's failed one on another."""
    member, owner = users["member"], users["owner"]
    members_case = await _case(engine, member, "General meeting")
    owners_case = await _case(engine, owner, _SCRIPT)
    failed = await file_job(engine, SENTINEL_TENANT_ID, owner, owners_case, asked_at=_ASKED)
    running = await file_job(
        engine,
        SENTINEL_TENANT_ID,
        member,
        members_case,
        asked_at=_ASKED + timedelta(minutes=10),
        running=True,
    )
    queued = await file_job(
        engine, SENTINEL_TENANT_ID, member, members_case, asked_at=_ASKED + timedelta(minutes=20)
    )
    async with tenant_context(engine, SENTINEL_TENANT_ID, user_id=owner) as session:
        await AgentJobRepository(session).fail(
            failed.job.job_id, reason=_SCRIPT, now=_ASKED + timedelta(minutes=5)
        )
    return {
        "members_case": members_case,
        "owners_case": owners_case,
        "running": running.job.job_id,
        "queued": queued.job.job_id,
        "failed": failed.job.job_id,
    }


# ---------------------------------------------------------------------------
# AS-03: the Assistants page holds the Section
# ---------------------------------------------------------------------------


async def test_as03_the_assistants_page_holds_the_section_and_its_lazy_shell(
    web_client_factory: Any,
) -> None:
    client, _app = await web_client_factory("member")
    response = await client.get("/assistants", follow_redirects=False)
    assert response.status_code == 200
    body = response.text

    assert 'data-pf-section="agents"' in body
    assert '<h2 class="pf-view__title" id="agents-title">Agents</h2>' in body
    assert '<span class="pf-view__asof" id="agents-asof"></span>' in body
    assert 'data-pf-section-link="agents"' in body
    assert f'hx-get="{SECTION_URL}"' in body
    assert "Loading Agents" in body
    assert re.search(
        r"fund managers, and the\s+agents that work on a longer ask in the background\.", body
    )
    assert '<link rel="stylesheet" href="/static/css/components/agents.css">' in body
    # The Section comes after the Reading Desk, as the catalogue orders it.
    assert body.index('data-pf-section="reading-desk"') < body.index('data-pf-section="agents"')


# ---------------------------------------------------------------------------
# AS-04: a tenant without a job
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("role", ["owner", "member", "auditor"])
async def test_as04_the_empty_state_by_role(web_client_factory: Any, role: str) -> None:
    client, _app = await web_client_factory(role)
    response = await client.get(SECTION_URL)
    assert response.status_code == 200
    body = response.text

    assert 'data-pf-ag="root"' in body and 'data-pf-ag="empty"' in body
    assert "No agent has worked here yet." in body
    assert ("Go to Cases" in body) is (role != "auditor")
    assert ("listed here, step by step." in body) is (role == "auditor")
    assert "<table" not in body
    assert _STAMP + "As of 2026-12-31 10:00 UTC</span>" in body


# ---------------------------------------------------------------------------
# AS-05: the list as each role reads it
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("role", ["owner", "member", "auditor"])
async def test_as05_every_job_is_listed_for_every_role(
    web_client_factory: Any, seeded_users: dict[str, UUID], role: str
) -> None:
    client, app = await web_client_factory(role)
    scene = await _scene(app.state.engine, seeded_users)

    response = await client.get(SECTION_URL)
    assert response.status_code == 200
    body = response.text

    assert _ROW.findall(body) == ["running", "queued", "failed"]
    assert "— 1 running · 1 queued, in the order they were asked" in body
    assert f'href="/cases/{scene["members_case"]}">CASE-0001</a>' in body
    assert f'href="/cases/{scene["owners_case"]}">CASE-0002</a>' in body
    assert "Planning" in body and "1st in the queue" in body
    assert "Failed before it started" in body
    assert "09:10" in body and "50 min" in body and "ended 09:05" in body
    mark = '<span class="pf-self">you</span>'
    assert body.count("Mark Member" + mark) == (2 if role == "member" else 0)
    assert body.count("Olivia Owner" + mark) == (1 if role == "owner" else 0)
    assert body.count('<div class="pf-table__actions"></div>') == 3
    assert "<button" not in body.split("<tbody>")[1]
    assert _STAMP + "As of 2026-12-31 10:00 UTC</span>" in body


async def test_as05_a_case_title_and_a_reason_with_markup_show_as_characters(
    web_client_factory: Any, seeded_users: dict[str, UUID]
) -> None:
    """ADR-0152 §6.6, through the app's own template environment."""
    client, app = await web_client_factory("auditor")
    await _scene(app.state.engine, seeded_users)

    body = (await client.get(SECTION_URL)).text

    assert "<script>" not in body
    # The owner's case in its row and in the case filter, and the job's reason.
    assert body.count(_SCRIPT_ESCAPED) == 3
    assert 'href="https://example.test' not in body


# ---------------------------------------------------------------------------
# AS-06: the filters through the address
# ---------------------------------------------------------------------------


async def test_as06_the_filters_narrow_the_list(
    web_client_factory: Any, seeded_users: dict[str, UUID]
) -> None:
    client, app = await web_client_factory("owner")
    scene = await _scene(app.state.engine, seeded_users)

    async def states(**params: str) -> list[str]:
        response = await client.get(SECTION_URL, params=params)
        assert response.status_code == 200
        return _ROW.findall(response.text)

    assert await states(state="at-work") == ["running", "queued"]
    assert await states(state="failed") == ["failed"]
    assert await states(state="landed") == []
    assert await states(state="paused") == ["running", "queued", "failed"]
    assert await states(case=str(scene["owners_case"])) == ["failed"]
    assert await states(case="CASE-0001") == ["running", "queued", "failed"]
    assert await states(mine="1") == ["failed"]
    assert await states(mine="1", state="at-work") == []

    emptied = await client.get(SECTION_URL, params={"state": "landed"})
    assert 'data-pf-ag="filters"' in emptied.text
    assert '<option value="landed" selected>Landed</option>' in emptied.text
    assert 'data-pf-ag="empty"' not in emptied.text


async def test_as06_an_auditor_is_offered_no_asked_by_me_and_the_flag_is_not_read(
    web_client_factory: Any, seeded_users: dict[str, UUID]
) -> None:
    client, app = await web_client_factory("auditor")
    await _scene(app.state.engine, seeded_users)

    body = (await client.get(SECTION_URL, params={"mine": "1"})).text

    assert "Asked by me" not in body
    assert _ROW.findall(body) == ["running", "queued", "failed"]


# ---------------------------------------------------------------------------
# AS-07: a page of ended jobs, and "Show older"
# ---------------------------------------------------------------------------


async def test_as07_the_ended_group_shows_a_page_and_offers_the_next(
    web_client_factory: Any, seeded_users: dict[str, UUID]
) -> None:
    client, app = await web_client_factory("member")
    engine = app.state.engine
    member = seeded_users["member"]
    case_id = await _case(engine, member, "Annual review")
    async with tenant_context(engine, SENTINEL_TENANT_ID, user_id=member) as session:
        proposals = CaseProposalRepository(session)
        jobs = AgentJobRepository(session)
        for minute in range(ENDED_PAGE + 1):
            asked = _ASKED + timedelta(minutes=minute)
            package = await proposals.request(
                case_id, requested_by=member, request_text="Ask", now=asked
            )
            job = await jobs.create(
                case_id=case_id,
                proposal_id=package.id,
                requested_by=member,
                ask=f"Ask {minute}",
                limits={},
                now=asked,
            )
            await jobs.stop(job.id, stopped_by=member, now=asked)

    first = (await client.get(SECTION_URL)).text
    assert _ROW.findall(first) == ["stopped"] * ENDED_PAGE
    assert f"Ask {ENDED_PAGE}</td>" in first and "Ask 0</td>" not in first
    assert f'hx-get="{SECTION_URL}?shown={2 * ENDED_PAGE}"' in first

    second = (await client.get(SECTION_URL, params={"shown": str(2 * ENDED_PAGE)})).text
    assert _ROW.findall(second) == ["stopped"] * (ENDED_PAGE + 1)
    assert "Ask 0</td>" in second
    assert 'data-pf-ag="older"' not in second
    assert "Stopped before it started" in second
