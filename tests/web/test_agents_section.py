# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (c) 2025-2026 Sönke Pinkernelle

"""The Agents Section's list (ADR-0152 §10.1, §10.5, §6.6; mockup M-AG-1 r1, A1 to A3).

Three kinds of test, by what they need:

* **No database, no app** — AS-01 the filters of a request; AS-02 the list's
  template rendered with autoescape, as the app renders it.
* **The app on the live compose Postgres** — AS-03 to AS-07, AS-10 to AS-12.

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
* AS-08: the address a list reads itself again at, which is not the
  address a person asks at; the filters without what narrows.
* AS-09: the template while agents are off — the note by cause and by
  role, no filter, the group at work under the note, the empty state; and
  the table that reads itself again, only with a job at work, with the note
  and the filter bar outside it and an id on what can hold the focus.
* AS-10: agents off through the app — the tenant's switch and the machine
  at zero, by role, with and without a job at work; a filter in the address
  is not read.
* AS-11: a list with a job at work reads itself again and keeps what it
  shows; one without is not read again.
* AS-12: a case no job is on, in an edited address, is no filter.
* AS-13: the address of the re-read leaves the idle timer alone (ADR-0148
  §2) — read from the source, no database — and answers with the list a
  person gets, for each role.

The words of a row are pinned in ``tests/services/agents/test_surface.py``.
"""

from __future__ import annotations

import ast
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
from markupsafe import Markup
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from core.repositories import (
    AgentJobCaseMark,
    AgentJobDTO,
    AgentJobRepository,
    AgentJobStepMark,
    CaseProposalRepository,
    CaseRepository,
    ScopedSettingRepository,
    tenant_context,
)
from core.tenant_constants import SENTINEL_TENANT_ID
from services.agents.admission import AdmissionLimits
from services.agents.surface import ENDED_PAGE, JobList, OffNote, job_row
from services.agents.switch import AGENTS_PROVIDER, AGENTS_SWITCH_KEY
from services.password_hashing import hash_password
from tests._db_fixtures import DATABASE_URL, DATABASE_URL_SUPERUSER
from tests.services.agents._job_seed import file_job
from web.main import create_app
from web.routes import agents as agents_routes
from web.routes.agents import (
    ENDED_PAGES_MAX,
    REREAD_SECONDS,
    REREAD_URL,
    SECTION_URL,
    ListFilters,
    parse_filters,
)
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
_OFF_NOTE = (
    '<div class="pf-note pf-note--info" role="status" data-pf-ag="off" data-pf-ag-scope="%s">'
)
_TENANT_OFF = OffNote(scope="tenant", lead="Agents are switched off for this tenant.")
_MACHINE_OFF = OffNote(scope="machine", lead="Agents are switched off on this machine.")
_ADMIN_LINK = '<a href="/admin#providers-credentials">Admin › Providers &amp; Credentials</a>'
_REREAD = '<tbody data-pf-ag="reread" hidden'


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
    # The app's icon helper reads the vendored set; here an icon is its name.
    environment.globals["pf_icon"] = lambda name: Markup(f'<svg data-icon="{name}"></svg>')
    values: dict[str, Any] = {
        "jobs": jobs,
        "filters": _parsed(),
        "case_options": [{"value": "c-1", "badge": "CASE-0042", "title": "General meeting"}],
        "can_start": True,
        "is_owner": False,
        "off": None,
        "older_href": None,
        "reread_href": REREAD_URL,
        "reread_seconds": REREAD_SECONDS,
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
        'class="pf-table__link" id="agents-case-' in body
        and ' href="/cases/' + str(_CASE.case_id) + '">CASE-0042</a>' in body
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
        '<button type="button" class="pf-btn pf-btn--quiet" id="agents-older" '
        f'hx-get="{SECTION_URL}?shown=40"' in body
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
# AS-08: the address a list reads itself again with
# ---------------------------------------------------------------------------


def test_as08_a_list_reads_itself_again_at_its_own_address() -> None:
    case_id = uuid4()
    assert _parsed().reread_href() == REREAD_URL
    assert _parsed(shown="40").reread_href() == f"{REREAD_URL}?shown=40"
    href = _parsed(state="at-work", case=str(case_id), mine="1").reread_href()
    assert href == f"{REREAD_URL}?state=at-work&case={case_id}&mine=1"
    # The page's own request has an address of its own; a person's keeps the Section's.
    assert REREAD_URL != SECTION_URL and REREAD_URL.startswith(SECTION_URL + "/")
    assert _parsed().older_href().startswith(SECTION_URL + "?")
    # An address holds a state, a case's id and two flags, never an ask.
    assert set(href.split("?")[1].replace("&", "=").split("=")[::2]) == {"state", "case", "mine"}


def test_as08_without_what_narrows_the_pages_shown_stay() -> None:
    narrowed = _parsed(state="failed", case=str(uuid4()), mine="1", shown="60")
    assert narrowed.unnarrowed() == ListFilters(state="", case="", mine=False, shown=60)
    assert narrowed.unnarrowed().older_href() == f"{SECTION_URL}?shown=80"


# ---------------------------------------------------------------------------
# AS-09: the template while agents are off, and the element that reads again
# ---------------------------------------------------------------------------


def _mixed() -> JobList:
    return JobList(
        any_job=True,
        running=_rows([_job("running")]),
        queued=_rows([_job("queued", reason="machine")]),
        ended=_rows([_job("landed", plan=_PLAN)]),
        cases=(_CASE,),
    )


def test_as09_off_for_the_tenant_the_note_stands_above_the_table_and_no_filter_is_offered() -> None:
    body = _render(
        JobList(any_job=True, ended=_rows([_job("landed", plan=_PLAN)]), cases=(_CASE,)),
        off=_TENANT_OFF,
    )
    assert body.count(_OFF_NOTE % "tenant") == 1
    assert '<svg data-icon="info"></svg>' in body
    assert '<p class="pf-note__lead">Agents are switched off for this tenant.</p>' in body
    assert "No agent can be started. What agents did before stays readable here.</p>" in body
    assert "An owner switches them on" not in body
    assert 'data-pf-ag="filters"' not in body and "<form" not in body
    # As the mockup draws it: the note, and the table's box right after it.
    after_the_note = body[body.index("</div>", body.index('data-pf-ag="off"')) + len("</div>") :]
    assert after_the_note.lstrip().startswith('<div class="pf-scroll-x"><table')
    assert _ROW.findall(body) == ["landed"]
    assert _REREAD not in body
    assert body.rstrip().endswith(_STAMP + "As of 2026-12-31 10:00 UTC</span>")
    assert "data-mock-" not in body


def test_as09_an_owner_is_told_where_the_tenants_switch_is() -> None:
    listed = JobList(any_job=True, ended=_rows([_job("stopped")]), cases=(_CASE,))
    owner = _render(listed, off=_TENANT_OFF, is_owner=True)
    assert "stays readable here. An owner switches them on under " + _ADMIN_LINK + ".</p>" in owner
    # The machine is the operator's: nobody is sent to Admin for it.
    assert "Admin" not in _render(listed, off=_MACHINE_OFF, is_owner=True)


def test_as09_off_on_the_machine_the_note_names_the_operators_setting() -> None:
    body = _render(_mixed(), off=_MACHINE_OFF)
    assert body.count(_OFF_NOTE % "machine") == 1
    assert '<p class="pf-note__lead">Agents are switched off on this machine.</p>' in body
    assert (
        '<p class="pf-note__sub">The operator has set the number of agents that may run '
        "here to zero. No agent can be started. What agents did before stays readable "
        "here.</p>" in body
    )
    assert 'data-pf-ag="filters"' not in body


def test_as09_a_job_still_at_work_is_listed_under_the_note_and_read_again() -> None:
    body = _render(_mixed(), off=_TENANT_OFF)
    assert _ROW.findall(body) == ["running", "queued", "landed"]
    assert "— 1 running · 1 queued, in the order they were asked" in body
    assert body.index('data-pf-ag="off"') < body.index("At work") < body.index("Ended")
    assert body.count(_REREAD) == 1


def test_as09_off_without_any_job_the_note_stands_above_the_empty_state() -> None:
    for note in (_TENANT_OFF, _MACHINE_OFF):
        body = _render(JobList(any_job=False), off=note, is_owner=True)
        assert body.index('data-pf-ag="off"') < body.index('data-pf-ag="empty"')
        assert '<p class="pf-empty__lead">No agent has worked here yet.</p>' in body
        # Nobody is invited to start one while none can be started.
        assert "Start agent" not in body and "Go to Cases" not in body
        assert "What agents prepare for the team's cases is listed here, step by step." in body
        assert "<table" not in body and _REREAD not in body


def test_as09_no_note_while_agents_are_on() -> None:
    assert 'data-pf-ag="off"' not in _render(_mixed())
    assert 'data-pf-ag="off"' not in _render(JobList(any_job=False))


def test_as09_a_list_with_a_job_at_work_reads_itself_again() -> None:
    body = _render(_mixed(), off=_TENANT_OFF, reread_href=f"{REREAD_URL}?state=at-work&shown=40")
    assert body.count(_REREAD) == 1
    element = body[body.index(_REREAD) :].split("></tbody>")[0]
    assert f'hx-get="{REREAD_URL}?state=at-work&amp;shown=40"' in element
    assert (
        "hx-trigger=\"every 10s [!document.querySelector('[data-pf-section=agents]').hidden]\""
        in element
    )
    assert 'hx-target="closest table"' in element
    assert "hx-select=\"[data-pf-ag='table']\"" in element
    assert 'hx-swap="outerHTML"' in element
    assert "hx-sync=\"closest [data-pf-ag='root']:drop\"" in element
    # It is the table's second body, empty and hidden, and the table is what it replaces.
    table = body[body.index("<table") : body.index("</table>")]
    assert table.count("<tbody") == 2 and table.index("</tbody>") < table.index(_REREAD)
    assert table.split(_REREAD)[1].split(">", 1)[1].strip() == "</tbody>"
    # The note and the box the table scrolls in are outside it: a re-read leaves them alone.
    assert body.index('data-pf-ag="off"') < body.index('<div class="pf-scroll-x">')
    assert body.index('<div class="pf-scroll-x">') < body.index("<table")
    assert 'data-pf-ag="list"' not in body
    assert REREAD_SECONDS == 10


def test_as09_the_filter_bar_is_outside_the_table_that_reads_itself_again() -> None:
    body = _render(_mixed())
    assert body.index("</form>") < body.index("<table") < body.index(_REREAD)


def test_as09_what_can_hold_the_focus_in_the_table_has_an_id() -> None:
    listed = JobList(
        any_job=True,
        running=_rows([_job("running")]),
        ended=_rows([_job("landed", plan=_PLAN)]),
        has_older=True,
        cases=(_CASE,),
    )
    body = _render(listed, older_href=f"{SECTION_URL}?shown=40")
    table = body[body.index("<table") : body.index("</table>")]
    focusable = re.findall(r"<(?:a|button)\b[^>]*>", table)
    assert len(focusable) == 3  # two links to a case and "Show older"
    ids = [re.search(r' id="([^"]+)"', tag) for tag in focusable]
    assert all(ids), focusable
    assert len({found.group(1) for found in ids if found}) == 3
    for row in (*listed.running, *listed.ended):
        assert f'id="agents-case-{row.job_id}"' in table
    assert 'id="agents-older"' in table


@pytest.mark.parametrize("state", ["running", "queued"])
def test_as09_one_job_at_work_is_enough_to_read_again(state: str) -> None:
    rows = _rows([_job(state)])
    listed = JobList(
        any_job=True,
        running=rows if state == "running" else (),
        queued=rows if state == "queued" else (),
        cases=(_CASE,),
    )
    assert _render(listed).count(_REREAD) == 1


def test_as09_a_list_without_a_job_at_work_is_not_read_again() -> None:
    only_ended = JobList(any_job=True, ended=_rows([_job("failed", reason="a step failed")]))
    assert _REREAD not in _render(only_ended)
    assert _REREAD not in _render(JobList(any_job=True, cases=(_CASE,)))
    assert _REREAD not in _render(JobList(any_job=False))


def test_as09_a_filter_change_and_show_older_replace_a_re_read_under_way() -> None:
    body = _render(
        JobList(any_job=True, ended=_rows([_job("landed", plan=_PLAN)]), has_older=True),
        older_href=f"{SECTION_URL}?shown=40",
    )
    assert body.count("hx-sync=\"closest [data-pf-ag='root']:replace\"") == 2
    form = body[body.index("<form") :].split(">")[0]
    assert "hx-sync=" in form
    older = body[body.index('data-pf-ag="older"') :].split("</tr>")[0]
    assert "hx-sync=" in older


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

    async def _make(
        role: str = "owner", *, machine_at_zero: bool = False
    ) -> tuple[AsyncClient, Any]:
        app = create_app(
            settings.model_copy(update={"agent_concurrency_limit": 0})
            if machine_at_zero
            else settings
        )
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


# ---------------------------------------------------------------------------
# AS-10: agents off
# ---------------------------------------------------------------------------


async def _switch_off(engine: AsyncEngine, owner: UUID) -> None:
    """Store the tenant's switch as an owner stores it under Admin: off."""
    async with tenant_context(engine, SENTINEL_TENANT_ID, user_id=owner) as session:
        await ScopedSettingRepository(session).upsert(
            scope="tenant",
            provider=AGENTS_PROVIDER,
            key=AGENTS_SWITCH_KEY,
            is_secret=False,
            value_plain="false",
        )


@pytest.mark.parametrize("role", ["owner", "member", "auditor"])
async def test_as10_off_for_the_tenant_the_note_the_jobs_at_work_and_the_ended_ones(
    web_client_factory: Any, seeded_users: dict[str, UUID], role: str
) -> None:
    client, app = await web_client_factory(role)
    await _scene(app.state.engine, seeded_users)
    await _switch_off(app.state.engine, seeded_users["owner"])

    response = await client.get(SECTION_URL)
    assert response.status_code == 200
    body = response.text

    assert body.count(_OFF_NOTE % "tenant") == 1
    assert '<p class="pf-note__lead">Agents are switched off for this tenant.</p>' in body
    assert "No agent can be started. What agents did before stays readable here." in body
    assert (_ADMIN_LINK in body) is (role == "owner")
    assert 'data-pf-ag="filters"' not in body and "Asked by me" not in body
    # The switch governs starts only: what was accepted before is still at work.
    assert _ROW.findall(body) == ["running", "queued", "failed"]
    assert body.index('data-pf-ag="off"') < body.index("At work") < body.index("Ended")
    assert body.count(_REREAD) == 1
    assert _STAMP + "As of 2026-12-31 10:00 UTC</span>" in body


async def test_as10_off_for_the_tenant_a_filter_in_the_address_is_not_read(
    web_client_factory: Any, seeded_users: dict[str, UUID]
) -> None:
    client, app = await web_client_factory("member")
    scene = await _scene(app.state.engine, seeded_users)
    await _switch_off(app.state.engine, seeded_users["owner"])

    address = f"{SECTION_URL}?state=failed&case={scene['owners_case']}&mine=1"
    body = (await client.get(address)).text
    assert _ROW.findall(body) == ["running", "queued", "failed"]
    assert f'hx-get="{REREAD_URL}"' in body[body.index(_REREAD) :]


async def test_as10_off_for_the_tenant_without_a_job_at_work_nothing_is_read_again(
    web_client_factory: Any, seeded_users: dict[str, UUID]
) -> None:
    client, app = await web_client_factory("owner")
    owner = seeded_users["owner"]
    case_id = await _case(app.state.engine, owner, "General meeting")
    job = await file_job(app.state.engine, SENTINEL_TENANT_ID, owner, case_id, asked_at=_ASKED)
    async with tenant_context(app.state.engine, SENTINEL_TENANT_ID, user_id=owner) as session:
        await AgentJobRepository(session).fail(
            job.job.job_id, reason="its case was closed", now=_ASKED + timedelta(minutes=5)
        )
    await _switch_off(app.state.engine, owner)

    body = (await client.get(SECTION_URL)).text
    assert body.count(_OFF_NOTE % "tenant") == 1
    assert _ROW.findall(body) == ["failed"]
    assert "At work" not in body.split("<tbody>")[1]
    assert _REREAD not in body


@pytest.mark.parametrize("role", ["owner", "auditor"])
async def test_as10_off_for_the_tenant_without_any_job(
    web_client_factory: Any, seeded_users: dict[str, UUID], role: str
) -> None:
    client, app = await web_client_factory(role)
    await _switch_off(app.state.engine, seeded_users["owner"])

    body = (await client.get(SECTION_URL)).text
    assert body.index('data-pf-ag="off"') < body.index('data-pf-ag="empty"')
    assert "No agent has worked here yet." in body
    assert "Start agent" not in body and "Go to Cases" not in body
    assert "<table" not in body and _REREAD not in body


@pytest.mark.parametrize("role", ["owner", "member", "auditor"])
async def test_as10_off_on_the_machine_the_note_and_the_reason_of_a_waiting_job(
    web_client_factory: Any, seeded_users: dict[str, UUID], role: str
) -> None:
    client, app = await web_client_factory(role, machine_at_zero=True)
    owner = seeded_users["owner"]
    case_id = await _case(app.state.engine, owner, "General meeting")
    await file_job(app.state.engine, SENTINEL_TENANT_ID, owner, case_id, asked_at=_ASKED)

    body = (await client.get(SECTION_URL)).text
    assert body.count(_OFF_NOTE % "machine") == 1
    assert "The operator has set the number of agents that may run here to zero." in body
    assert "Admin" not in body
    assert 'data-pf-ag="filters"' not in body
    assert _ROW.findall(body) == ["queued"]
    assert "1st in the queue" in body
    assert body.count(_REREAD) == 1


async def test_as10_the_machine_is_named_before_the_tenants_switch(
    web_client_factory: Any, seeded_users: dict[str, UUID]
) -> None:
    client, app = await web_client_factory("owner", machine_at_zero=True)
    await _switch_off(app.state.engine, seeded_users["owner"])

    body = (await client.get(SECTION_URL)).text
    assert body.count(_OFF_NOTE % "machine") == 1
    assert 'data-pf-ag-scope="tenant"' not in body


# ---------------------------------------------------------------------------
# AS-11: a list with a job at work reads itself again
# ---------------------------------------------------------------------------


async def test_as11_a_list_with_a_job_at_work_asks_for_itself_and_keeps_what_it_shows(
    web_client_factory: Any, seeded_users: dict[str, UUID]
) -> None:
    client, app = await web_client_factory("member")
    scene = await _scene(app.state.engine, seeded_users)

    plain = (await client.get(SECTION_URL)).text
    assert plain.count(_REREAD) == 1
    assert f'hx-get="{REREAD_URL}"' in plain[plain.index(_REREAD) :]
    assert plain.index('data-pf-ag="filters"') < plain.index("<table") < plain.index(_REREAD)
    assert 'data-pf-ag="off"' not in plain

    address = f"{SECTION_URL}?state=at-work&case={scene['members_case']}&mine=1"
    narrowed = (await client.get(address)).text
    assert _ROW.findall(narrowed) == ["running", "queued"]
    again = narrowed[narrowed.index(_REREAD) :].split("></tbody>")[0]
    address = address.replace(SECTION_URL, REREAD_URL)
    assert f'hx-get="{address.replace("&", "&amp;")}"' in again

    # What the element asks for is the list it stands in.
    second = (await client.get(address)).text
    assert _ROW.findall(second) == ["running", "queued"]
    assert _STAMP + "As of 2026-12-31 10:00 UTC</span>" in second


async def test_as11_a_list_without_a_job_at_work_is_not_read_again(
    web_client_factory: Any, seeded_users: dict[str, UUID]
) -> None:
    client, app = await web_client_factory("owner")
    await _scene(app.state.engine, seeded_users)

    ended_only = (await client.get(f"{SECTION_URL}?state=failed")).text
    assert _ROW.findall(ended_only) == ["failed"]
    assert _REREAD not in ended_only


# ---------------------------------------------------------------------------
# AS-12: a case no job is on is no filter
# ---------------------------------------------------------------------------


async def test_as12_a_case_without_a_job_in_an_edited_address_lists_everything(
    web_client_factory: Any, seeded_users: dict[str, UUID]
) -> None:
    client, app = await web_client_factory("member")
    await _scene(app.state.engine, seeded_users)
    without_a_job = await _case(app.state.engine, seeded_users["member"], "No agent here")

    for case in (without_a_job, uuid4()):
        body = (await client.get(f"{SECTION_URL}?case={case}&state=at-work")).text
        assert _ROW.findall(body) == ["running", "queued"]
        assert '<option value="" selected>All cases</option>' in body
        assert str(case) not in body
        assert f'hx-get="{REREAD_URL}?state=at-work"' in body[body.index(_REREAD) :]


# ---------------------------------------------------------------------------
# AS-13: the address of the re-read
# ---------------------------------------------------------------------------


def _dependencies_of(function: str) -> set[str]:
    """Every name inside a ``Depends(…)`` among the defaults of a route of the Section."""
    source = (Path(__file__).resolve().parents[2] / "web/routes/agents.py").read_text("utf-8")
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.AsyncFunctionDef) and node.name == function:
            return {
                call.args[0].id
                for call in node.args.defaults
                if isinstance(call, ast.Call)
                and isinstance(call.func, ast.Name)
                and call.func.id == "Depends"
                and isinstance(call.args[0], ast.Name)
            }
    raise AssertionError(f"no route {function}")


def test_as13_the_re_read_depends_on_nothing_that_resets_the_idle_timer() -> None:
    # ADR-0148 §2. ``get_authenticated_user`` reaches ``require_session`` too.
    assert _dependencies_of("agents_section_again") == {"require_session_without_touch"}
    assert _dependencies_of("agents_section") == {"require_session", "get_authenticated_user"}


@pytest.mark.parametrize("role", ["owner", "member", "auditor"])
async def test_as13_the_re_read_answers_with_the_list_a_person_gets(
    web_client_factory: Any, seeded_users: dict[str, UUID], role: str
) -> None:
    client, app = await web_client_factory(role)
    scene = await _scene(app.state.engine, seeded_users)

    for query in ("", f"?state=at-work&case={scene['members_case']}", "?shown=40"):
        asked = await client.get(SECTION_URL + query)
        again = await client.get(REREAD_URL + query)
        assert again.status_code == 200
        assert again.text == asked.text
    assert _ROW.findall(again.text) == ["running", "queued", "failed"]


async def test_as13_the_re_read_needs_a_session(web_client_factory: Any) -> None:
    client, _ = await web_client_factory("member")
    client.cookies.clear()

    response = await client.get(REREAD_URL, headers={"HX-Request": "true"})
    assert response.status_code == 401
    assert response.headers.get("HX-Redirect") == "/login"
