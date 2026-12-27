# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (c) 2025-2026 Sönke Pinkernelle

"""Tests for the canonical PortfoliFLOW logo partial.

The brand mark is the canonical PortfoliFLOW PNG asset shipped under
``web/static/img/portfoliflow-logo.png``. The partial renders a single
``<img>`` element so the wordmark stays pixel-perfect across themes.
Both the auth surface (login page) and the authenticated shell sidebar
share the same partial.
"""

from __future__ import annotations

from pathlib import Path
from uuid import UUID, uuid4

import pytest_asyncio
from httpx import AsyncClient
from jinja2 import Environment, FileSystemLoader, select_autoescape
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from core.tenant_constants import SENTINEL_TENANT_ID
from services.password_hashing import hash_password


_TEMPLATES_DIR = Path(__file__).resolve().parents[2] / "web" / "templates"


def _render_logo_partial(variant: str | None = None) -> str:
    """Render ``_partials/logo.html`` in isolation for unit assertions."""
    env = Environment(
        loader=FileSystemLoader(str(_TEMPLATES_DIR)),
        autoescape=select_autoescape(["html"]),
    )
    template = env.get_template("_partials/logo.html")
    context: dict[str, str] = {}
    if variant is not None:
        context["variant"] = variant
    return template.render(**context)


def test_web_logo_partial_renders_img() -> None:
    """The default partial renders the canonical PNG via an ``<img>`` tag."""
    body = _render_logo_partial()
    assert "<img" in body
    assert 'src="/static/img/portfoliflow-logo.png"' in body
    assert 'alt="PortfoliFLOW"' in body
    assert "pf-logo__img" in body
    assert "pf-logo__img--full" in body


def test_web_logo_partial_mark_only_uses_variant_class() -> None:
    """``variant='mark-only'`` reuses the same image with a variant class."""
    body = _render_logo_partial(variant="mark-only")
    assert "<img" in body
    assert 'src="/static/img/portfoliflow-logo.png"' in body
    assert "pf-logo__img--mark-only" in body
    assert "pf-logo__img--full" not in body


# ---------------------------------------------------------------------------
# End-to-end: login page and area page render the canonical logo
# ---------------------------------------------------------------------------


@pytest_asyncio.fixture
async def seeded_user(
    superuser_engine: AsyncEngine,
    reset_schema: None,
) -> tuple[UUID, str, str]:
    plaintext = "correct-horse-battery-staple"
    user_id = uuid4()
    email = "logo@example.com"
    async with superuser_engine.begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO tenants (id, name, subdomain) VALUES (:id, :name, 'minathena-capital') "
                "ON CONFLICT (id) DO NOTHING"
            ),
            {"id": str(SENTINEL_TENANT_ID), "name": "Sentinel Tenant"},
        )
        await conn.execute(
            text(
                """
                INSERT INTO users
                    (id, tenant_id, email, password_hash,
                     roles, is_active)
                VALUES
                    (:id, :tid, :email, :hash, ARRAY['owner']::text[], TRUE)
                """
            ),
            {
                "id": str(user_id),
                "tid": str(SENTINEL_TENANT_ID),
                "email": email,
                "hash": hash_password(plaintext),
            },
        )
    return user_id, email, plaintext


async def _login(client: AsyncClient, email: str, password: str) -> None:
    get_response = await client.get("/login")
    csrf = get_response.cookies.get("portfoliflow_csrf_pre_session")
    assert csrf is not None
    await client.post(
        "/login",
        data={"email": email, "password": password, "csrf_token": csrf},
        follow_redirects=False,
    )


async def test_web_login_page_uses_canonical_logo(
    web_client: AsyncClient,
) -> None:
    """``GET /login`` includes the PortfoliFLOW PNG, not a placeholder square."""
    response = await web_client.get("/login")
    assert response.status_code == 200
    body = response.text
    assert 'src="/static/img/portfoliflow-logo.png"' in body
    assert 'alt="PortfoliFLOW"' in body
    assert "pf-logo__img" in body


async def test_web_area_page_uses_canonical_logo(
    web_client: AsyncClient,
    seeded_user: tuple[UUID, str, str],
) -> None:
    """An authenticated area page renders the PortfoliFLOW PNG in the sidebar brand."""
    _id, email, password = seeded_user
    await _login(web_client, email, password)

    response = await web_client.get("/front-office", follow_redirects=False)
    assert response.status_code == 200
    body = response.text
    assert 'src="/static/img/portfoliflow-logo.png"' in body
    assert 'alt="PortfoliFLOW"' in body
    assert "pf-logo__img--full" in body
