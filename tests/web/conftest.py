# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (c) 2025-2026 Sönke Pinkernelle

"""Test fixtures for the FastAPI variant.

Each fixture yields a configured ``httpx.AsyncClient`` bound to the
FastAPI app via ``ASGITransport`` — no live uvicorn process is
required.
"""

from __future__ import annotations

import html
import os
import re
from collections.abc import AsyncGenerator, Generator
from pathlib import Path
from uuid import UUID

import pytest
import pytest_asyncio
from dotenv import load_dotenv
from httpx import ASGITransport, AsyncClient

from tests._db_fixtures import DATABASE_URL, DATABASE_URL_SUPERUSER
from web.main import create_app
from web.settings import WebSettings

load_dotenv(Path(__file__).resolve().parents[2] / ".env")


@pytest.fixture(autouse=True)
def _telegram_bot_disabled(
    monkeypatch: pytest.MonkeyPatch,
) -> Generator[None, None, None]:
    """Force the Telegram bot off for every test in this package.

    The app lifespan (``web/main.py``) starts the in-process aiogram bot
    when ``bot.config.get_bot_config().enabled`` is true, and ~45 test
    modules here run that lifespan. A developer ``.env`` with
    ``TELEGRAM_BOT_ENABLED=true`` therefore made the test process spawn a
    *live* bot: it polls Telegram via ``getUpdates``, which allows exactly
    one consumer per token, so a test run stole the production bot's
    update stream and pumped real updates through a truncated test schema.

    Two seams have to be closed, because the config is a lazily-built
    module-level singleton:

    * the environment variable ``BotSettings`` reads on construction, and
    * the ``bot.config._instance`` cache — a settings object already built
      with ``enabled=True`` (by an earlier test in another package, or by
      an import that beat this fixture) would otherwise ignore the env var
      entirely.

    Invalidating the singleton on both setup and teardown mirrors the
    ``reset_bot_state`` fixture in ``tests/bot`` and keeps the two
    packages from leaking a cached ``BotSettings`` into each other.

    Function-scoped (the default) on purpose: every ``create_app`` call in
    this package happens inside a test function or a function-scoped
    client fixture — there is no session- or module-scoped app — so a
    function-scoped fixture is always in force before app construction.
    ``monkeypatch`` is function-scoped in any case.
    """
    monkeypatch.setenv("TELEGRAM_BOT_ENABLED", "false")

    import bot.config

    bot.config._instance = None
    yield
    bot.config._instance = None


@pytest.fixture(autouse=True)
def _tick_scheduler_disabled(monkeypatch: pytest.MonkeyPatch) -> None:
    """Force the built-in tick scheduler off for every test in this package.

    Same reasoning as ``_telegram_bot_disabled`` above, one ADR later: the
    lifespan starts the in-process tick scheduler by default (ADR-0117 §1),
    and ~45 modules here run that lifespan. The task sleeps a full interval
    before its first tick, so most tests would never reach one — but a test
    that holds a lifespan open past 60 seconds would fire a *real* Irene
    beat and market-data refresh against the developer's database, LLM
    calls and provider I/O included. Off by default; the modules that
    exercise the scheduler enable it explicitly (they pass
    ``tick_scheduler_enabled=True`` to ``WebSettings``, which as an init
    value outranks this environment variable).

    One seam only, unlike the bot: ``WebSettings`` is constructed per app
    rather than cached in a module-level singleton, so the environment
    variable is the whole story.
    """
    monkeypatch.setenv("TICK_SCHEDULER_ENABLED", "false")


@pytest.fixture(autouse=True)
def _local_dev_tenant_subdomain(monkeypatch: pytest.MonkeyPatch) -> None:
    """Set ``LOCAL_DEV_TENANT_SUBDOMAIN`` so ASGI tests resolve.

    Per ADR-0063 §1, single-label hosts (``localhost``, ``testserver``)
    consult this env var. Web tests run against ASGITransport with the
    default ``testserver`` host, so this fixture seats the env var to
    the primary-tenant subdomain unless a test overrides it.
    """
    monkeypatch.setenv("LOCAL_DEV_TENANT_SUBDOMAIN", "minathena-capital")


@pytest.fixture(autouse=True)
def _deterministic_llm_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    """Pin the LLM environment for every test in this package.

    Since ADR-0112 §4b the chat routes resolve a turn's credential,
    model and base URL *before* they touch the (test-overridden) AI
    core. That made ``OPENROUTER_API_KEY`` and ``SHIRLEY_MODEL``
    load-bearing for every chat-route test, not only the ones that
    assert on resolution — and the five pre-F4 chat modules
    (``test_chat_routes``, ``test_chat_sse``, ``test_chat_history``,
    ``test_chat_voice``, ``test_chat_consultation``) seed neither. They
    passed only because the ``load_dotenv`` call above imported the
    *developer's* ``.env``, which happens to carry both: a hidden
    environment dependency that fails on a clean clone and whenever the
    operator blanks a key. Seating deterministic values here removes it
    without touching those five modules.

    The base URL points at an unroutable host on purpose — nothing in
    this package may reach a live OpenRouter endpoint, and a test that
    somehow tried should fail loudly rather than spend a real token.

    ``CREDENTIAL_VAULT_MASTER_KEY`` is *deleted* rather than set,
    because vault-unconfigured is the package default: a fresh
    deployment has no vault, and the tests that want one mint their own
    Fernet key (``test_chat_llm_resolution.py``,
    ``test_provider_credentials.py``).

    Function-scoped and autouse like its neighbours. Non-autouse
    fixtures are set up *after* the autouse ones at the same scope, so
    any module seating its own values — every test that asserts on
    resolution does — still overrides these defaults.
    """
    monkeypatch.setenv("OPENROUTER_API_KEY", "test-key-conftest")
    monkeypatch.setenv("SHIRLEY_MODEL", "test/model-conftest")
    monkeypatch.setenv("OPENROUTER_BASE_URL", "https://openrouter.invalid/api/v1")
    monkeypatch.delenv("CREDENTIAL_VAULT_MASTER_KEY", raising=False)


def _build_settings(*, database_url: str | None) -> WebSettings:
    return WebSettings(
        web_host="127.0.0.1",
        web_port=8000,
        session_cookie_name="portfoliflow_session",
        database_url=database_url,
    )


@pytest_asyncio.fixture
async def web_client_with_db() -> AsyncGenerator[AsyncClient, None]:
    """Client whose engine is built from ``DATABASE_URL`` in .env.

    Skips when the URL is unset so the rest of the suite still runs on
    a contributor laptop without Postgres.
    """
    db_url = os.getenv("DATABASE_URL")
    import pytest

    if not db_url:
        pytest.skip("DATABASE_URL not set; skipping live-DB web smoke test.")

    app = create_app(_build_settings(database_url=db_url))
    transport = ASGITransport(app=app)
    # The lifespan context is entered alongside the client so that
    # ``app.state.engine`` and ``schema_revision`` are populated.
    async with (
        AsyncClient(transport=transport, base_url="http://testserver") as client,
        app.router.lifespan_context(app),
    ):
        yield client


@pytest_asyncio.fixture
async def web_client_no_db() -> AsyncGenerator[AsyncClient, None]:
    """Client built without a configured database URL.

    Health endpoint should report ``status: degraded`` in this mode.
    """
    app = create_app(_build_settings(database_url=None))
    transport = ASGITransport(app=app)
    async with (
        AsyncClient(transport=transport, base_url="http://testserver") as client,
        app.router.lifespan_context(app),
    ):
        yield client


@pytest_asyncio.fixture
async def web_client(
    seeded_user: tuple[UUID, str, str],
) -> AsyncGenerator[AsyncClient, None]:
    """Client on the test database, for the tenant and user the module seeds.

    ``seeded_user`` is deliberately not defined here: each module defines its
    own, with the tenant, the roles and the rows its tests need, and returns
    ``(user_id, email, password)``. A module that has to build its app
    differently defines its own ``web_client``.
    """
    settings = WebSettings(
        web_host="127.0.0.1",
        web_port=8000,
        session_cookie_name="portfoliflow_session",
        csrf_cookie_name="portfoliflow_csrf_pre_session",
        database_url=DATABASE_URL,
        database_url_superuser=DATABASE_URL_SUPERUSER,
        session_cookie_secure=False,
    )
    app = create_app(settings)
    transport = ASGITransport(app=app)
    async with (
        AsyncClient(transport=transport, base_url="http://testserver") as client,
        app.router.lifespan_context(app),
    ):
        yield client


def chooser_markup(section: str) -> str:
    """Slice the MD-1 flow chooser out of a rendered Transactions Section.

    A rendered Section is the *shell's*, not the composer's: every Area
    body includes ``web/templates/areas/_section.html``, whose sticky view
    header P-UX-A0b gave a command-palette button. A control count taken
    over the whole Section therefore counts shell chrome alongside the flow
    tiles, and moves again the next time the shell gains or loses a
    control. Tests that mean "the chooser's controls" slice with this
    first, so that what they pin stays the Transactions composer's markup.

    The chooser became a ``pf-flows`` list in P-UX-A1b (§2.2.6); the
    selector moved with it, which is the whole reason it lives here and
    not in the two modules that call it.

    Shared by ``test_transactions_composer.py`` and
    ``test_transactions_wizard.py``, which both state the tile count —
    deliberately, per ``_chooser.html``'s header comment — and so must
    move together.

    Args:
        section: Rendered markup of the New-transaction Section.

    Returns:
        The ``<ul class="pf-flows">`` element, its own tags included and
        everything the shell wraps around it excluded.

    Raises:
        ValueError: If the Section carries no chooser, or the chooser's
            ``<ul>`` nesting is unbalanced.
    """
    start = section.find('<ul class="pf-flows">')
    if start == -1:
        raise ValueError("the Section carries no flow chooser")
    depth = 0
    for match in re.finditer(r"<ul\b|</ul\s*>", section[start:]):
        depth += 1 if match.group().startswith("<ul") else -1
        if depth == 0:
            return section[start : start + match.end()]
    raise ValueError("the flow chooser's <ul> is unbalanced")


# ---------------------------------------------------------------------------
# A-6 test seam (D-UX-A6-5)
# ---------------------------------------------------------------------------

#: The one attribute family the Watch Desk partials name their elements by
#: (P-UX-A6-0 §4). Companions carry a value beside the name.
WD_HOOK = "data-pf-wd"

#: Companion suffixes in the order the templates render them.
_WD_COMPANIONS = ("state", "count", "kind", "name", "subject")

#: Elements without an end tag: their block is the start tag alone.
_VOID_ELEMENTS = frozenset(
    {
        "area",
        "base",
        "br",
        "col",
        "embed",
        "hr",
        "img",
        "input",
        "link",
        "meta",
        "source",
        "track",
        "wbr",
    }
)

_START_TAG = re.compile(
    r"<([a-zA-Z][a-zA-Z0-9-]*)"
    r"((?:\s+[^\s=>/]+(?:\s*=\s*(?:\"[^\"]*\"|'[^']*'|[^\s>]+))?)*)"
    r"\s*(/?)>"
)
_ATTRIBUTE = re.compile(r"""([^\s=>/]+)(?:\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s>]+)))?""")
_ANY_TAG = re.compile(r"<!--.*?-->|</?[a-zA-Z][^>]*>", re.DOTALL)


def _wd_attributes(attribute_run: str) -> dict[str, str]:
    """Parse a start tag's attribute run into ``{name: value as written}``."""
    attributes: dict[str, str] = {}
    for match in _ATTRIBUTE.finditer(attribute_run):
        name, double, single, bare = match.groups()
        value = next((v for v in (double, single, bare) if v is not None), "")
        attributes.setdefault(name.lower(), value)
    return attributes


def _wd_where(where: dict[str, str]) -> dict[str, str]:
    """Spell keyword filters as attribute names: underscores stand for hyphens."""
    return {key.replace("_", "-"): value for key, value in where.items()}


def _hook_literal(
    hook: str, companion_order: tuple[str, ...], name: str, /, **companions: str
) -> str:
    """The attribute literal for one hooked element, companions in canonical order."""
    unknown = set(companions) - set(companion_order)
    if unknown:
        raise ValueError(f"unknown {hook} companion(s): {sorted(unknown)}")
    parts = [f'{hook}="{name}"']
    parts.extend(
        f'{hook}-{suffix}="{companions[suffix]}"'
        for suffix in companion_order
        if suffix in companions
    )
    return " ".join(parts)


def _hook_blocks(markup: str, hook: str, literal: str, name: str, **where: str) -> list[str]:
    """Every element carrying ``hook=name`` and the ``where`` filters, as outer markup.

    ``literal`` is the caller's ``wd(name)`` / ``cs(name)``, used to name the
    element in the unbalanced-nesting error.
    """
    wanted = {hook: name, **_wd_where(where)}
    blocks: list[str] = []
    for start in _START_TAG.finditer(markup):
        attributes = _wd_attributes(start.group(2))
        if any(attributes.get(key) != value for key, value in wanted.items()):
            continue
        tag = start.group(1).lower()
        if tag in _VOID_ELEMENTS or start.group(3):
            blocks.append(start.group(0))
            continue
        depth = 1
        pattern = re.compile(rf"<(/?){tag}(?=[\s>/])", re.IGNORECASE)
        for match in pattern.finditer(markup, start.end()):
            depth += -1 if match.group(1) else 1
            if depth == 0:
                close = markup.index(">", match.end())
                blocks.append(markup[start.start() : close + 1])
                break
        else:
            raise ValueError(f"the <{tag}> carrying {literal} is unbalanced")
    return blocks


def _hook_block(markup: str, hook: str, literal: str, name: str, **where: str) -> str:
    """Exactly one element carrying ``hook=name`` (see ``_hook_blocks``)."""
    blocks = _hook_blocks(markup, hook, literal, name, **where)
    assert len(blocks) == 1, (
        f"expected exactly one {literal} element with {_wd_where(where)}, found {len(blocks)}"
    )
    return blocks[0]


def _hook_count(markup: str, hook: str, literal: str, name: str, **where: str) -> int:
    """How many elements carry ``hook=name`` (see ``_hook_blocks``)."""
    return len(_hook_blocks(markup, hook, literal, name, **where))


def _hook_text(
    markup_or_block: str, hook: str, literal: str, name: str | None = None, **where: str
) -> str:
    """The visible text of a block, or of the one ``hook=name`` element in the markup."""
    if name is None:
        block = markup_or_block
    else:
        block = _hook_block(markup_or_block, hook, literal, name, **where)
    return re.sub(r"\s+", " ", html.unescape(_ANY_TAG.sub(" ", block))).strip()


def wd(name: str, /, **companions: str) -> str:
    """The hook attribute literal for one Watch Desk element.

    Builds the exact attribute run the partials render, so a test can ask
    ``wd("chip") in body`` or ``body.index(wd("strip"))`` without restating
    the attribute syntax. Companions come out in the canonical order the
    templates use (P-UX-A6-0 §4), whatever order the caller passes them in.

    Example: ``wd("res-tag", state="opened_case")`` is
    ``'data-pf-wd="res-tag" data-pf-wd-state="opened_case"'``.

    Args:
        name: The hook name (``data-pf-wd`` value).
            Positional-only, so the ``name`` companion can be passed as a keyword.
        **companions: Companion values keyed by suffix — ``state``,
            ``count``, ``kind``, ``name`` or ``subject``.

    Returns:
        The attribute literal.

    Raises:
        ValueError: If a companion suffix is not one of the five.
    """
    return _hook_literal(WD_HOOK, _WD_COMPANIONS, name, **companions)


def wd_blocks(markup: str, name: str, **where: str) -> list[str]:
    """Every element carrying ``data-pf-wd=name``, as its full outer markup.

    The Watch Desk tests used to slice rendered markup on class names,
    ``dc-*`` ids and closing tags — exactly what the A-6 view prompts
    replace. The hooks stay; this finds them and returns each element
    balanced on its own tag name (nested same-name elements included), so
    an assertion scoped to "this row" or "this group" survives the markup
    around it changing. A void element (``input``, ``br``, …) or a
    self-closing tag is its start tag alone. Lives here, beside
    ``chooser_markup``, because both Watch Desk modules slice with it.

    Args:
        markup: Rendered markup, raw or whitespace-flattened.
        name: The hook name to find.
        **where: Further attributes the start tag must carry with exactly
            this value, as written. Underscores in a keyword stand for
            hyphens: ``data_family="saa"`` is ``data-family="saa"``,
            ``data_pf_wd_subject=…`` is ``data-pf-wd-subject=…``.

    Returns:
        The matching elements in document order; empty when none match.

    Raises:
        ValueError: If a matching element's nesting is unbalanced.
    """
    return _hook_blocks(markup, WD_HOOK, wd(name), name, **where)


def wd_block(markup: str, name: str, **where: str) -> str:
    """Exactly one element carrying ``data-pf-wd=name`` (see ``wd_blocks``).

    Args:
        markup: Rendered markup, raw or whitespace-flattened.
        name: The hook name to find.
        **where: Further exact attribute filters, as for ``wd_blocks``.

    Returns:
        The element's outer markup.

    Raises:
        AssertionError: If no element or more than one matches; the message
            names the hook, the filters and the count.
    """
    return _hook_block(markup, WD_HOOK, wd(name), name, **where)


def wd_count(markup: str, name: str, **where: str) -> int:
    """How many elements carry ``data-pf-wd=name`` (see ``wd_blocks``).

    Args:
        markup: Rendered markup, raw or whitespace-flattened.
        name: The hook name to count.
        **where: Further exact attribute filters, as for ``wd_blocks``.

    Returns:
        The number of matching elements.
    """
    return _hook_count(markup, WD_HOOK, wd(name), name, **where)


def wd_text(markup_or_block: str, name: str | None = None, **where: str) -> str:
    """The visible text of a block, for copy assertions scoped to one element.

    Args:
        markup_or_block: A block, or the markup to find one in.
        name: When given, the text is that of
            ``wd_block(markup_or_block, name, **where)``; otherwise of
            ``markup_or_block`` itself.
        **where: Further exact attribute filters, as for ``wd_blocks``.

    Returns:
        The text with tags and comments stripped, entities unescaped and
        whitespace collapsed to single spaces, trimmed.

    Raises:
        AssertionError: If ``name`` is given and does not match exactly once.
    """
    literal = wd(name) if name is not None else ""
    return _hook_text(markup_or_block, WD_HOOK, literal, name, **where)


#: The one attribute family the Cases partials name their elements by (P-CS-3a,
#: D-CS-B-36 — the A-6 seam applied to the Cases Section).
CS_HOOK = "data-pf-cs"

#: Companion suffixes in the order the Cases templates render them.
_CS_COMPANIONS = ("state", "count", "kind", "name", "case")


def cs(name: str, /, **companions: str) -> str:
    """The hook attribute literal for one Cases element.

    The Cases twin of ``wd``: builds the exact attribute run the Cases
    partials render, companions in their canonical order whatever order the
    caller passes them in.

    Example: ``cs("state", state="open")`` is
    ``'data-pf-cs="state" data-pf-cs-state="open"'``.

    Args:
        name: The hook name (``data-pf-cs`` value).
            Positional-only, so the ``name`` companion can be passed as a keyword.
        **companions: Companion values keyed by suffix — ``state``,
            ``count``, ``kind``, ``name`` or ``case``.

    Returns:
        The attribute literal.

    Raises:
        ValueError: If a companion suffix is not one of the five.
    """
    return _hook_literal(CS_HOOK, _CS_COMPANIONS, name, **companions)


def cs_blocks(markup: str, name: str, **where: str) -> list[str]:
    """Every element carrying ``data-pf-cs=name``, as its full outer markup.

    The Cases twin of ``wd_blocks``: each element balanced on its own tag
    name, a void or self-closing element as its start tag alone.

    Args:
        markup: Rendered markup, raw or whitespace-flattened.
        name: The hook name to find.
        **where: Further attributes the start tag must carry with exactly
            this value, as written. Underscores in a keyword stand for
            hyphens: ``data_pf_cs_case="CASE-0001"`` is
            ``data-pf-cs-case="CASE-0001"``.

    Returns:
        The matching elements in document order; empty when none match.

    Raises:
        ValueError: If a matching element's nesting is unbalanced.
    """
    return _hook_blocks(markup, CS_HOOK, cs(name), name, **where)


def cs_block(markup: str, name: str, **where: str) -> str:
    """Exactly one element carrying ``data-pf-cs=name`` (see ``cs_blocks``).

    Args:
        markup: Rendered markup, raw or whitespace-flattened.
        name: The hook name to find.
        **where: Further exact attribute filters, as for ``cs_blocks``.

    Returns:
        The element's outer markup.

    Raises:
        AssertionError: If no element or more than one matches; the message
            names the hook, the filters and the count.
    """
    return _hook_block(markup, CS_HOOK, cs(name), name, **where)


def cs_count(markup: str, name: str, **where: str) -> int:
    """How many elements carry ``data-pf-cs=name`` (see ``cs_blocks``).

    Args:
        markup: Rendered markup, raw or whitespace-flattened.
        name: The hook name to count.
        **where: Further exact attribute filters, as for ``cs_blocks``.

    Returns:
        The number of matching elements.
    """
    return _hook_count(markup, CS_HOOK, cs(name), name, **where)


def cs_text(markup_or_block: str, name: str | None = None, **where: str) -> str:
    """The visible text of a block, for copy assertions scoped to one Cases element.

    Args:
        markup_or_block: A block, or the markup to find one in.
        name: When given, the text is that of
            ``cs_block(markup_or_block, name, **where)``; otherwise of
            ``markup_or_block`` itself.
        **where: Further exact attribute filters, as for ``cs_blocks``.

    Returns:
        The text with tags and comments stripped, entities unescaped and
        whitespace collapsed to single spaces, trimmed.

    Raises:
        AssertionError: If ``name`` is given and does not match exactly once.
    """
    literal = cs(name) if name is not None else ""
    return _hook_text(markup_or_block, CS_HOOK, literal, name, **where)


def cs_inline_text(markup: str, name: str) -> str:
    """The text of one Cases element as a browser shows it: tags join without a gap.

    ``cs_text`` turns each tag into a space, so ``<a>R-0047</a>, p. 7`` reads
    ``R-0047 , p. 7``; this reads ``R-0047, p. 7``. Use ``cs_text`` where the
    tags are blocks, this where they are inline.

    Args:
        markup: The markup to find the element in.
        name: The hook name; it must match exactly once.

    Returns:
        The text with tags removed, entities unescaped and whitespace
        collapsed to single spaces, trimmed.

    Raises:
        AssertionError: If no element or more than one matches.
    """
    bare = _ANY_TAG.sub("", cs_block(markup, name))
    return re.sub(r"\s+", " ", html.unescape(bare)).strip()


def wd_attr(block: str, attr: str) -> str | None:
    """The value of one attribute on a block's start tag, as written.

    Args:
        block: An element's outer markup, as ``wd_block`` returns it.
        attr: The attribute name (``"data-pf-wd-state"``, ``"hx-get"``,
            ``"open"``).

    Returns:
        The value as written (entities not unescaped); ``""`` for a bare
        boolean attribute; ``None`` when the start tag does not carry it.

    Raises:
        ValueError: If the block holds no start tag.
    """
    start = _START_TAG.search(block)
    if start is None:
        raise ValueError("the block holds no start tag")
    return _wd_attributes(start.group(2)).get(attr.lower())
