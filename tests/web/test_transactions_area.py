# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (c) 2025-2026 Sönke Pinkernelle

"""Tests for the Transactions web surface — the ninth Area (ADR-0128 §7).

ASGI-level tests over a live Postgres, mirroring the fixture pattern in
``tests/web/test_cases_area.py`` (login helper, superuser-seeded
tenant/user, HTMX header simulation). They cover the Area *shell* — that it
renders and that its three Sections carry stable anchors:

* Area/nav — ``/transactions`` renders the page and the HTMX branch the
  partial.
* Registry — the three Modules register into the Area and construct, which
  is the ``VALID_AREAS`` guard in ``core/base_module.py``.
* The as-of slot — every section head carries the R9 landing place
  ``areas/_section.html`` renders since P-UX-A1a, so a lazy body can fill its
  own head out of band.

**The no-controls pin is retired.** It guarded the sections still waiting on
a strand, and S5 filled the last two of them — so there is no placeholder
body left in this Area to hold nothing clickable. Each section left the pin
when a strand filled it, and each to a sharper statement than "no controls"
ever was: New transaction in S4a, to
``tests/web/test_transactions_composer.py`` (five tiles, exactly one
HTMX-wired gesture, four inert ones); the Blotter in P-5a and History in
P-5b, to ``tests/web/test_transactions_blotter.py`` and
``tests/web/test_transactions_history.py`` (a lazy shell each, over the list
endpoint behind it). The section-anchor pin below stays: it is about the
Area's shape, not about what any one section is waiting for.
"""

from __future__ import annotations

from uuid import UUID, uuid4

import pytest_asyncio
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

import modules  # noqa: F401 — importing the package populates the ModuleRegistry
from core.config import get_config
from core.tenant_constants import SENTINEL_TENANT_ID
from modules.module_registry import registry
from services.password_hashing import hash_password


#: The three Sections, in ``web.shell._SECTIONS_BY_AREA`` order.
_SECTIONS: tuple[tuple[str, str], ...] = (
    ("new", "New transaction"),
    ("blotter", "Blotter"),
    ("history", "History"),
)


# ---------------------------------------------------------------------------
# Fixtures (live DB)
# ---------------------------------------------------------------------------


@pytest_asyncio.fixture
async def seeded_user(
    superuser_engine: AsyncEngine,
    reset_schema: None,
) -> tuple[UUID, str, str]:
    """Seed the primary tenant and its owner."""
    plaintext = "correct-horse-battery-staple"
    user_id = uuid4()
    email = "transactions-owner@example.com"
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


# ---------------------------------------------------------------------------
# Area / nav
# ---------------------------------------------------------------------------


async def test_transactions_page_renders_three_sections(
    web_client: AsyncClient,
    seeded_user: tuple[UUID, str, str],
) -> None:
    """``GET /transactions`` renders the area with its three Sections.

    The right-edge section indicator this test used to pin (a
    ``data-section`` dot per slug) was retired by P-UX-A0b; see the
    twin in ``test_cases_area.py``. The second navigation level and
    the per-section body are pinned in its place.
    """
    _id, email, password = seeded_user
    await _login(web_client, email, password)

    response = await web_client.get("/transactions", follow_redirects=False)
    assert response.status_code == 200
    body = response.text
    assert 'data-area="transactions"' in body
    assert "<html" in body.lower()
    for slug, title in _SECTIONS:
        assert f'id="{slug}"' in body, f'missing section anchor id="{slug}"'
        assert f'data-pf-section="{slug}"' in body, f"missing section body for {slug}"
        assert f'data-pf-section-link="{slug}"' in body, (
            f"missing second-level nav entry for {slug}"
        )
        assert title in body, f"missing section title {title!r}"


async def test_the_transactions_area_carries_no_section_pills(
    web_client: AsyncClient,
    seeded_user: tuple[UUID, str, str],
) -> None:
    """No section header here is decorated with a status pill.

    "New transaction" carried a "Draft" one, which named neither a state nor
    a stage: the composer has its own live state chip, and the section it
    sits in is finished. The Planning Desk retired its last pill on the same
    reading, and asserts the same count. The pill *mechanism* stays — the
    provider-credential cards use it for a real per-card state — so the
    assertion is that this Area reaches for it nowhere.
    """
    _id, email, password = seeded_user
    await _login(web_client, email, password)

    body = (await web_client.get("/transactions", follow_redirects=False)).text

    assert body.count('class="pf-section__pill"') == 0


async def test_every_section_head_carries_an_as_of_slot(
    web_client: AsyncClient,
    seeded_user: tuple[UUID, str, str],
) -> None:
    """The R9 stamp has a landing place in every head, filled or not.

    ``areas/_section.html`` renders the span unconditionally since P-UX-A1a,
    with ``id="{slug}-asof"``, so a lazily-loaded body can fill its own head
    out of band — which the Blotter and History bodies do. Empty it shows
    nothing: the title row is left-aligned and wider than its content, so the
    trailing flex gap has nothing after it to push.

    The shell pin lives here rather than with either list because it is the
    section block's shape, not one section's content — every Area gets it.
    """
    _id, email, password = seeded_user
    await _login(web_client, email, password)

    body = (await web_client.get("/transactions", follow_redirects=False)).text

    for slug, _title in _SECTIONS:
        assert f'id="{slug}-asof"' in body, f"missing as-of slot for {slug}"
    # The shell render is no-DB, so all three arrive empty; the two lists
    # stamp themselves when their lazy body lands.
    assert body.count("As of ") == 0


async def test_transactions_htmx_branch_returns_partial(
    web_client: AsyncClient,
    seeded_user: tuple[UUID, str, str],
) -> None:
    """An HTMX swap returns the body partial plus the OOB sidebar."""
    _id, email, password = seeded_user
    await _login(web_client, email, password)

    response = await web_client.get(
        "/transactions", headers={"HX-Request": "true"}, follow_redirects=False
    )
    assert response.status_code == 200
    body = response.text
    assert "<html" not in body.lower()
    assert 'hx-swap-oob="outerHTML"' in body
    assert 'data-area="transactions"' in body


# ---------------------------------------------------------------------------
# Registry
# ---------------------------------------------------------------------------


def test_transactions_modules_registered() -> None:
    """The Area's three Modules register and construct (the VALID_AREAS guard)."""
    classes = registry.list_by_area("transactions")
    assert {cls.module_name for cls in classes} == {"new", "blotter", "history"}
    assert len(classes) == 3

    config = get_config()
    for cls in classes:
        cls(config)
