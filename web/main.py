# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (c) 2025-2026 Sönke Pinkernelle

"""FastAPI app factory and ``portfoliflow-web`` runner.

The app factory's lifespan first sets the turn gate's ceiling
(ADR-0144 §2) and then runs the start-up schema check
(#099, :mod:`services.schema_revision`): it compares the
Alembic ``alembic_version`` table with the shipped migration head,
refuses to start on a schema that is behind, and otherwise populates
``app.state.schema_revision``, ``schema_head`` and ``schema_state``.
Then it builds the engines, mounts static / template directories,
constructs the auth backend, and registers the sub-stream-2b routes.
Static assets are served with ``Cache-Control: no-cache`` so that browsers
revalidate them on every use and a redeployed asset is live on the next
page load instead of staying heuristically fresh for hours.

Before the first request is served the lifespan builds the agents' runner and
walks the tenants once (ADR-0152 §8.5, :mod:`web.agent_runner`): a job the
process before left as running is ended as interrupted, a queued one waits
again. ``app.state.agent_runner`` holds the runner, or ``None`` where one of
the two engines is missing.

On shutdown uvicorn first waits up to ``SHUTDOWN_DRAIN_SECONDS`` for open
connections and then runs the lifespan's shutdown, which stops every reading
run, the agents' runner, the bot and the tick scheduler and waits for the
reading runs in flight before it disposes either engine (D-HS-4-2,
D-HS-4-3). A reading run still in flight after
``web.routes.scraper.READING_SHUTDOWN_GRACE_SECONDS`` is cancelled and writes
nothing.

Two engines are managed:

- ``app.state.engine`` — bound to the unprivileged
  ``portfoliflow_app`` role via ``DATABASE_URL``. This is the engine
  every request handler interacts with for domain-table access; RLS
  policies bind on every query exactly as they will in production.
- ``app.state.audit_engine`` — the privileged, RLS-bypassing engine.
  It is bound to the role ``portfoliflow_platform`` through
  ``DATABASE_URL_PLATFORM`` (RLS bypass and nothing else, ADR-0143), and
  to the Postgres superuser through ``DATABASE_URL_SUPERUSER`` only as a
  fallback when that variable is unset; the lifespan logs once which of
  the two it was built from. Its consumers are **enumerated**, and the
  regression guard
  ``tests/regression/test_audit_engine_only_writes_login_audit.py``
  pins each one to the surface it is sanctioned for, in the order of
  ADR-0143 clause 3: (1) the auth backend's ``login_audit`` writes (the
  asymmetry is documented in ``services/auth/local_password.py``),
  (2) the pre-tenant session resolve, (3) the subdomain lookup, (4) the
  cross-tenant Telegram bot-token scan (ADR-0112 §5), (5) the built-in
  tick scheduler (ADR-0117 §3), (6) the super-admin surface
  (``web/routes/super_admin.py`` → ``services/super_admin/operations.py``:
  ``tenants``, ``users``, ``sessions``, ``super_admin_audit`` and a read
  of ``login_audit``; its seed step runs inside ``tenant_context``), and
  (7) the start-up walk of the agents' runner (ADR-0152 §8.5), one read of
  the tenants' ids. The scheduler and the super-admin seed step carry
  *tenant-table* writes, and their privileged reach is nonetheless
  confined: every tenant-scoped statement runs inside ``tenant_context``,
  which drops the session to the unprivileged ``APP_DB_ROLE`` so RLS is
  enforced regardless of the role the engine connects as (ADR-0078). Under the
  platform role that switch needs membership in ``APP_DB_ROLE`` with the
  set option, which the role is created with (ADR-0143 clause 1).
  Configured only when one of the two URLs is supplied; without either,
  the auth backend cannot be constructed and ``/login`` breaks, and the
  tick scheduler and the agents' runner stay down (the health endpoint
  still reports degraded but liveness).

Per ADR-0041, FastAPI routes do not call ``get_data_store()`` or
import ``PersistentDataStore``.
"""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any
from uuid import UUID

import uvicorn
from fastapi import FastAPI, Request, Response
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from sqlalchemy.ext.asyncio import create_async_engine

from bot import telegram_bot
from bot.config import get_bot_config
from core.logging_setup import configure_logging
from services import schema_revision
from services.ai_service_core import get_ai_service_core
from services.auth.local_password import LocalPasswordAuthBackend
from services.tenant_resolution import (
    SubdomainTenantResolver,
    TenantResolutionError,
    TenantResolver,
)
from services.turn_gate import configure_turn_gate
from web.agent_runner import start_agent_runner, stop_agent_runner
from web.icons import pf_icon
from web.routes.agents import router as agents_router
from web.routes.areas import router as areas_router
from web.routes.benchmarks_attribution import (
    router as benchmarks_attribution_router,
)
from web.routes.cases import router as cases_router
from web.routes.charts import router as charts_router
from web.routes.chat import router as chat_router
from web.routes.cmd_search import router as cmd_search_router
from web.routes.data_import import router as data_import_router
from web.routes.health import router as health_router
from web.routes.investments import router as investments_router
from web.routes.limits import router as limits_router
from web.routes.login import router as login_router
from web.routes.market_data import router as market_data_router
from web.routes.overview import router as overview_router
from web.routes.planning_desk import router as planning_desk_router
from web.routes.portfolio_analysis import router as portfolio_analysis_router
from web.routes.portfolio_review import router as portfolio_review_router
from web.routes.provider_credentials import router as provider_credentials_router
from web.routes.reading_desk import router as reading_desk_router
from web.routes.saa_section import router as saa_section_router
from web.routes.scraper import cancel_scraper_runs, drain_scraper_workers
from web.routes.scraper import router as scraper_router
from web.routes.shell import router as shell_router
from web.routes.statistics import router as statistics_router
from web.routes.super_admin import router as super_admin_router
from web.routes.tenant_users import router as tenant_users_router
from web.routes.transactions import router as transactions_router
from web.routes.watch_desk import router as watch_desk_router
from web.settings import WebSettings, get_web_settings
from web.shell import (
    all_areas,
    config_ok,
    is_sidebar_collapsed,
    section_title,
)
from web.tick_scheduler import start_tick_scheduler, stop_tick_scheduler

_LOG = logging.getLogger("portfoliflow.web")

# uvicorn waits this long for open connections after SIGTERM, then cancels
# their tasks and runs the lifespan's shutdown (D-HS-4-3). It applies to every
# open response: an open Reading Desk stream cannot hold the drain until
# systemd kills the process, and a chat turn in flight is cut off after it as
# well. The hosted unit's stop timeout is written against it
# (``tests/regression/test_stop_budget_fits_the_unit.py``).
SHUTDOWN_DRAIN_SECONDS = 10

_WEB_DIR: Path = Path(__file__).resolve().parent
_STATIC_DIR: Path = _WEB_DIR / "static"
_TEMPLATES_DIR: Path = _WEB_DIR / "templates"


class _RevalidatingStaticFiles(StaticFiles):
    """Serve ``/static`` with ``Cache-Control: no-cache``.

    Starlette sends ``ETag`` and ``Last-Modified`` but no ``Cache-Control``,
    so browsers keep static assets heuristically fresh for hours and never
    ask again — a redeployed script or vendored bundle then stays stale on
    the client. ``no-cache`` keeps the files cacheable but makes every use
    revalidate: an unchanged file costs one ``304``, a changed one is live on
    the next page load. The conditional-request branch is inherited; the
    header is added to both the full and the ``304`` response.
    """

    def file_response(self, *args: Any, **kwargs: Any) -> Response:
        """Return Starlette's file response with ``Cache-Control: no-cache`` set.

        Args:
            *args: Passed through to ``StaticFiles.file_response``.
            **kwargs: Passed through to ``StaticFiles.file_response``.

        Returns:
            The ``FileResponse``, or the ``NotModifiedResponse`` when the
            request's validators match, carrying the added header.
        """
        response = super().file_response(*args, **kwargs)
        response.headers["Cache-Control"] = "no-cache"
        return response


async def _read_schema_revision(database_url: str | None) -> schema_revision.SchemaCheck:
    """Run the start-up schema check on a per-call engine (#099).

    The engine is built for this one check, used once and disposed — the
    lifespan's own engines do not exist yet when it runs.

    Args:
        database_url: The app-role URL, or ``None`` when no database is
            configured.

    Returns:
        The verdict; ``unknown`` without a reading when no URL is configured
        or the URL cannot be turned into an engine. Ahead and unknown have
        logged their WARNING inside the helper.

    Raises:
        schema_revision.SchemaBehindError: The schema is behind the shipped
            head; the process must not start (D-HS-1-4).
    """
    if not database_url:
        return schema_revision.unchecked()
    try:
        engine = create_async_engine(database_url, future=True)
    except Exception as exc:  # noqa: BLE001 - degraded mode is intentional
        _LOG.warning("schema-revision lookup failed: %s", exc)
        return schema_revision.unchecked()
    try:
        return await schema_revision.require_schema(engine, component="portfoliflow-web")
    finally:
        await engine.dispose()


async def _resolve_env_bot_tenant(resolver: TenantResolver | None, subdomain: str) -> UUID | None:
    """Resolve the tenant the deprecated environment bot token is bound to.

    Never raises: a subdomain that does not resolve costs the
    environment-token dispatcher only, never the per-tenant bots discovery
    starts (D-HS-1-1). Each failure is one WARNING naming the cause;
    :func:`bot.telegram_bot.start_bot` logs the one ERROR that names the
    consequence.

    Args:
        resolver: The lifespan's tenant resolver, or ``None`` when the audit
            engine is missing.
        subdomain: ``SHIRLEY_BOT_TENANT_SUBDOMAIN``.

    Returns:
        The active tenant's id, or ``None`` when it cannot be resolved.
    """
    if resolver is None:
        _LOG.warning(
            "Telegram bot: the tenant resolver is unavailable (audit engine "
            "missing), so SHIRLEY_BOT_TENANT_SUBDOMAIN (%r) cannot be resolved.",
            subdomain,
        )
        return None
    try:
        tenant_id = await resolver.resolve(host=f"{subdomain}.localhost")
    except TenantResolutionError as exc:
        _LOG.warning(
            "Telegram bot: SHIRLEY_BOT_TENANT_SUBDOMAIN (%r) names no active tenant (%s).",
            subdomain,
            exc,
        )
        return None
    except Exception as exc:  # noqa: BLE001 - a bot binding must never block web start
        # The type only, never the text: a connection error may carry the
        # host, the port or the role it tried.
        _LOG.warning(
            "Telegram bot: resolving SHIRLEY_BOT_TENANT_SUBDOMAIN (%r) failed (%s).",
            subdomain,
            type(exc).__name__,
        )
        return None
    _LOG.info("Telegram bot: resolved tenant %r -> %s", subdomain, tenant_id)
    return tenant_id


def create_app(settings: WebSettings | None = None) -> FastAPI:
    """Build a configured FastAPI application."""
    resolved_settings = settings if settings is not None else get_web_settings()

    @asynccontextmanager
    async def _lifespan(app: FastAPI) -> AsyncIterator[None]:
        # The turn gate's ceiling (ADR-0144 §2), set before any engine, the
        # bot or the tick scheduler exists and so before any turn can start.
        configure_turn_gate(resolved_settings.ai_turn_concurrency_limit)
        _LOG.info("AI turn concurrency limit: %d", resolved_settings.ai_turn_concurrency_limit)
        # The agents' two limits (ADR-0152 §4.2, §4.3), stated beside the
        # ceiling they are checked against. The runner built at the end of
        # this start-up judges by them.
        agent_limit = resolved_settings.resolved_agent_concurrency_limit()
        _LOG.info(
            "Agent concurrency limit: %d%s",
            agent_limit,
            "" if agent_limit else " (agents are switched off on this machine)",
        )
        _LOG.info("Agent jobs per tenant: %d", resolved_settings.agent_jobs_per_tenant)

        # Start-up schema check (#099, D-HS-1-4): before any engine, the bot
        # or the tick scheduler exists, so a refusal leaves nothing behind
        # (the gate's ceiling above is a number in memory). Behind refuses;
        # ahead and unknown serve (D-HS-1-5, -6).
        try:
            check = await _read_schema_revision(resolved_settings.database_url)
        except schema_revision.SchemaBehindError as exc:
            _LOG.error("%s", exc.message)
            raise
        app.state.schema_revision = check.revision
        app.state.schema_head = check.head
        app.state.schema_state = check.state

        # App engine — bound to portfoliflow_app, used by every route.
        # pool_pre_ping recovers connections severed by a Postgres
        # restart; pool_timeout converts pool exhaustion into a fast,
        # loud TimeoutError rather than an indefinite hang (ADR-0065 §4).
        if resolved_settings.database_url:
            app.state.engine = create_async_engine(
                resolved_settings.database_url,
                future=True,
                pool_pre_ping=True,
                pool_timeout=10,
            )
        else:
            app.state.engine = None

        # Audit engine — the privileged engine, bound to
        # portfoliflow_platform through DATABASE_URL_PLATFORM, or to the
        # Postgres superuser as a fallback (ADR-0143). Its seven consumers
        # are enumerated in the module docstring above and asserted by
        # tests/regression/test_audit_engine_only_writes_login_audit.py;
        # the fifth, the built-in tick scheduler, and the seventh, the
        # agents' start-up walk, run at the end of this start-up, and the
        # sixth is the super-admin surface. The asymmetry is documented in
        # services/auth/local_password.py. The log line names the variable,
        # never the URL (D-HS-2-16).
        privileged = resolved_settings.privileged_database_url()
        if privileged.url:
            if privileged.variable == "DATABASE_URL_PLATFORM":
                _LOG.info("privileged engine: built from DATABASE_URL_PLATFORM")
            else:
                _LOG.info(
                    "privileged engine: built from DATABASE_URL_SUPERUSER "
                    "(fallback — DATABASE_URL_PLATFORM is not set)"
                )
            app.state.audit_engine = create_async_engine(
                privileged.url,
                future=True,
                pool_pre_ping=True,
            )
        else:
            app.state.audit_engine = None

        # Auth backend — constructed only when both engines exist.
        # When either engine is missing, /login responds with 503;
        # /health still reports liveness.
        if app.state.engine is not None and app.state.audit_engine is not None:
            app.state.auth_backend = LocalPasswordAuthBackend(
                app_engine=app.state.engine,
                audit_engine=app.state.audit_engine,
            )
        else:
            app.state.auth_backend = None

        # Tenant resolver — per ADR-0063 §1. Constructed against the
        # audit engine because resolution runs before any tenant
        # context exists; the regression test for audit-engine usage
        # lists this as the third sanctioned path.
        if app.state.audit_engine is not None:
            app.state.tenant_resolver = SubdomainTenantResolver(app.state.audit_engine)
        else:
            app.state.tenant_resolver = None

        # AI core — the **instance**, carrying no credentials. The chat
        # turn, the Watch Desk beat, the Telegram bot, the Report Scraper
        # (ADR-0123) and the web research tool (ADR-0132) each resolve
        # their own endpoint, credential and model per call, inside the
        # requesting tenant's context, through the credential façade; with
        # ADR-0132 the last web consumer of the parked singleton is gone,
        # so this lifespan parks nothing and ``.env`` is simply the
        # application scope of those chains, consulted when no vault row
        # serves. The instance is registered only for the chat route's
        # override seam: tests that need a different one per app override
        # ``app.state.ai_core`` after lifespan startup completes (see
        # ``tests/web/test_chat_sse.py::web_client_factory``), and the
        # ``getattr(..., "ai_core", None)`` check in
        # :func:`web.routes.chat._ai_core` honours that override.
        app.state.ai_core = get_ai_service_core()

        # In-process Telegram bot (ADR-0063, ADR-0112 §5). Started here so
        # Shirley on Telegram reads the same Postgres data as the web chat.
        # Since ADR-0112 §5 one thread multiplexes **one bot per tenant**:
        # the bot discovers each tenant's stored ``telegram.bot_token`` on
        # the privileged URL injected below, and the deprecated
        # ``SHIRLEY_BOT_TENANT_SUBDOMAIN`` binds only the additive
        # environment-token dispatcher — resolved here because the bot has
        # no RLS-bypass and the ``tenants`` table is unreadable without a
        # tenant context. A subdomain that does not resolve costs the
        # environment-token dispatcher only: the per-tenant bots still start
        # (D-HS-1-1). A bot failure must never block web startup.
        #
        # Single-worker only, and now load-bearing N times over: each bot
        # polls Telegram via ``getUpdates``, Telegram allows exactly one
        # ``getUpdates`` consumer per token, so a second uvicorn worker
        # would start a second copy of *every* tenant's bot and each one
        # would steal half the other's updates. This is the same
        # single-worker assumption already made by ``pending_turns`` and the
        # in-process turn gate (ADR-0144) — see docs/deploy/telegram-multi-bot.md.
        try:
            bot_cfg = get_bot_config()
            if bot_cfg.enabled:
                bot_tenant_id = None
                if bot_cfg.telegram_token:
                    # Only an environment token needs this binding, so only
                    # then is the deprecated subdomain actually used.
                    _LOG.warning(
                        "Telegram bot: TELEGRAM_BOT_TOKEN is set, so "
                        "SHIRLEY_BOT_TENANT_SUBDOMAIN (%r) binds it to one "
                        "tenant. Both are deprecated transition config "
                        "(ADR-0112 §5) — store the token per tenant under "
                        "Admin → Providers & Credentials instead.",
                        bot_cfg.tenant_subdomain,
                    )
                    bot_tenant_id = await _resolve_env_bot_tenant(
                        app.state.tenant_resolver, bot_cfg.tenant_subdomain
                    )
                telegram_bot.start_bot(
                    tenant_id=bot_tenant_id,
                    database_url=resolved_settings.database_url or "",
                    superuser_url=privileged.url or "",
                )
        except Exception:  # noqa: BLE001 — bot must never block web startup
            _LOG.exception("Telegram bot failed to start; web continues without it.")

        # Built-in tick scheduler (ADR-0117) — the default tick source, so
        # a fresh install has a working Irene heartbeat and market-data
        # refresh with no systemd knowledge required. Started after
        # the audit engine it drives the shared runner with (ADR-0117 §3 —
        # no second privileged engine on the same URL) and after the bot,
        # and it sleeps one full interval before its first tick, so it
        # never competes with startup.
        #
        # Single-worker only, like the bot above — though harmlessly so:
        # a second worker's scheduler would find every beat already
        # claimed by pg_try_advisory_xact_lock and skip it.
        app.state.tick_scheduler = None
        if not resolved_settings.tick_scheduler_enabled:
            _LOG.info(
                "tick-scheduler: disabled (TICK_SCHEDULER_ENABLED=false) — no "
                "in-process task; an external tick source is expected (the "
                "systemd units under docs/deploy/, cron, or equivalent). "
                "Without one, no tenant is ever beaten."
            )
        elif app.state.audit_engine is None:
            _LOG.warning(
                "tick-scheduler: neither DATABASE_URL_PLATFORM nor "
                "DATABASE_URL_SUPERUSER is set, so the cross-tenant due read "
                "has no RLS-bypassing connection — the built-in scheduler "
                "stays down (ADR-0117 §3)."
            )
        else:
            app.state.tick_scheduler = start_tick_scheduler(
                app.state.audit_engine, resolved_settings
            )

        # The agents' runner (ADR-0152 §8.5, §8.6), the last step: from here
        # on jobs run. Its walk ends every job that is on record as running,
        # so it must be over before a request can start one; that is why it
        # is awaited here and not run beside the first requests. A database
        # that does not answer costs the walk, not the start-up.
        app.state.agent_runner = None
        if app.state.engine is not None and app.state.audit_engine is not None:
            try:
                app.state.agent_runner = await start_agent_runner(
                    app.state.engine,
                    app.state.audit_engine,
                    core=app.state.ai_core,
                    settings=resolved_settings,
                )
            except Exception:  # noqa: BLE001 — agents must never block web startup
                _LOG.exception("Agents: the runner failed to start; web continues without it.")
        else:
            _LOG.warning(
                "Agents: the application's or the privileged database URL is not set — "
                "the runner stays down and no agent can be started."
            )

        try:
            yield
        finally:
            # Set every reading run's cancel flag first, so that no run
            # starts a further file while the bot and the scheduler stop
            # (D-HS-4-2). The runs in flight are awaited further down.
            try:
                cancel_scraper_runs(app.state)
            except Exception:  # noqa: BLE001 — never let it mask shutdown
                _LOG.exception("Reading run cancel raised; ignored.")
            # End the agents' runner: every run is cancelled, its turn closed,
            # and the record left for the next start-up's walk (ADR-0152
            # §8.5). Before the bot, whose stop blocks the loop, and before
            # the app engine is disposed, on which a run may be writing.
            if app.state.agent_runner is not None:
                try:
                    await stop_agent_runner(app.state.agent_runner)
                except Exception:  # noqa: BLE001 — never let it mask shutdown
                    _LOG.exception("Agents: the runner's stop raised; ignored.")
                app.state.agent_runner = None
            # Then stop the bot — it may be mid-turn, and the turn's tools
            # reach Postgres through their own short-lived engine; signal
            # shutdown before disposing the app engines below.
            try:
                telegram_bot.stop_bot()
            except Exception:  # noqa: BLE001 — never let bot teardown mask shutdown
                _LOG.exception("Telegram bot stop raised; ignored.")
            # Then the tick scheduler — before either engine is disposed,
            # because a tick in flight is holding a transaction on the
            # audit engine. It gets a bounded grace period and is
            # cancelled after it; the advisory-lock transaction rolls
            # back, next_due_at stays unadvanced, and the beat is retried
            # after restart (ADR-0117 §1).
            scheduler = getattr(app.state, "tick_scheduler", None)
            if scheduler is not None:
                try:
                    await stop_tick_scheduler(scheduler)
                except Exception:  # noqa: BLE001 — never let it mask shutdown
                    _LOG.exception("Tick scheduler stop raised; ignored.")
                app.state.tick_scheduler = None
            # Wait for the reading runs in flight — before either engine is
            # disposed, because a run writes its readings through the app
            # engine. Bounded by READING_SHUTDOWN_GRACE_SECONDS; a run still
            # in flight after it is cancelled and writes nothing (D-HS-4-2).
            try:
                await drain_scraper_workers(app.state)
            except Exception:  # noqa: BLE001 — never let it mask shutdown
                _LOG.exception("Reading run drain raised; ignored.")
            if app.state.engine is not None:
                await app.state.engine.dispose()
            if app.state.audit_engine is not None:
                await app.state.audit_engine.dispose()

    app = FastAPI(
        title="PortfoliFLOW (web)",
        lifespan=_lifespan,
    )
    app.state.settings = resolved_settings

    app.mount("/static", _RevalidatingStaticFiles(directory=str(_STATIC_DIR)), name="static")

    # Browsers request ``GET /favicon.ico`` from the document root
    # regardless of the ``<link rel="icon">`` tag in <head>. Serving
    # it here keeps the access log free of spurious 404s and gives
    # Chromium-based browsers a stable hit for the tab-icon cache.
    _favicon_path = _STATIC_DIR / "favicons" / "favicon.ico"

    @app.get("/favicon.ico", include_in_schema=False)
    async def _favicon() -> FileResponse:
        return FileResponse(_favicon_path)

    # Shell-level context processor — every TemplateResponse gets the
    # always-the-same sidebar / status bar variables (build SHA,
    # config flag, sidebar-collapsed cookie, return-to-URL). Starlette
    # merges the processor output AFTER the route-provided context, so
    # the processor MUST NOT supply any key a route is expected to set
    # per-render — ``user_email``, ``active_area``,
    # ``active_area_label``, ``csrf_token``. The status bar template
    # falls back gracefully when ``tenant_name`` is missing (e.g. on
    # the login page).
    #
    # ``redirect_to`` carries the path of the current request so the
    # sidebar collapse form posts back to the same area page; without
    # it the form falls back to ``"/"`` and bounces the user to
    # /front-office on every toggle, which masks the bidirectional
    # flip with an unexpected navigation.
    def _shell_processor(request: Request) -> dict[str, object]:
        # Per ADR-0063, ``tenant_name`` resolves from
        # ``request.state.tenant_name`` if a middleware/dependency
        # populated it; otherwise it falls back to an empty string
        # and the status-bar template handles the absence gracefully.
        # Routes that authenticate end up populating it from the
        # session's tenant id; the login page leaves it empty.
        #
        # ``show_super_admin_link`` (ADR-0064 §1, roadmap B1b) controls
        # the conditional Platform Admin sidebar entry. The dependency
        # chain (get_authenticated_user / require_super_admin) stashes
        # the UserDTO on request.state.user; the processor derives the
        # flag from it. Routes that don't load the user (login page,
        # health page) get show_super_admin_link=False, which is right.
        user = getattr(request.state, "user", None)
        return {
            "sidebar_collapsed": is_sidebar_collapsed(request),
            "build_sha": resolved_settings.build_sha,
            "config_ok": config_ok(request),
            "tenant_name": getattr(request.state, "tenant_name", ""),
            "redirect_to": request.url.path,
            "show_super_admin_link": bool(
                user is not None and getattr(user, "is_super_admin", False)
            ),
        }

    templates = Jinja2Templates(
        directory=str(_TEMPLATES_DIR),
        context_processors=[_shell_processor],
    )

    # Jinja global — resolve an active-area slug into its display
    # label. Used by the status bar template; keeps routes free of
    # the lookup.
    def _pf_area_label(slug: str | None) -> str:
        if slug is None:
            return "PortfoliFLOW"
        for area in all_areas():
            if area.slug == slug:
                return area.label
        return "PortfoliFLOW"

    templates.env.globals["pf_area_label"] = _pf_area_label

    # Jinja global — resolve an ``(area, section)`` slug pair into the
    # section heading from the shell catalogue. Since P-UX-2 the
    # catalogue is the single source of that heading, so the area body
    # partials pass only the slug and ``areas/_section.html`` calls this.
    templates.env.globals["pf_section_title"] = section_title

    # Jinja global — inline one vendored Lucide SVG by its product name.
    # Keeps the icon set addressable from templates without a file path,
    # so an upstream rename is absorbed in web/icons.py (ADR-0037 §9).
    templates.env.globals["pf_icon"] = pf_icon

    app.state.templates = templates

    app.include_router(health_router)
    app.include_router(login_router)
    app.include_router(chat_router)
    app.include_router(data_import_router)
    app.include_router(statistics_router, tags=["statistics"])
    app.include_router(charts_router, tags=["charts"])
    app.include_router(overview_router, tags=["overview"])
    app.include_router(portfolio_analysis_router, tags=["portfolio-analysis"])
    app.include_router(portfolio_review_router, tags=["portfolio-review"])
    app.include_router(saa_section_router, tags=["saa"])
    app.include_router(limits_router, tags=["limits"])
    app.include_router(benchmarks_attribution_router, tags=["benchmarks-attribution"])
    app.include_router(investments_router, tags=["investments"])
    app.include_router(watch_desk_router, tags=["watch-desk"])
    app.include_router(planning_desk_router, tags=["planning-desk"])
    app.include_router(cases_router, tags=["cases"])
    app.include_router(transactions_router, tags=["transactions"])
    app.include_router(market_data_router, tags=["market-data"])
    app.include_router(areas_router, tags=["areas"])
    app.include_router(provider_credentials_router, tags=["providers-credentials"])
    app.include_router(tenant_users_router, tags=["tenant-users"])
    app.include_router(scraper_router, tags=["scraper"])
    app.include_router(reading_desk_router, tags=["reading-desk"])
    app.include_router(agents_router, tags=["agents"])
    app.include_router(shell_router, tags=["shell"])
    app.include_router(cmd_search_router, tags=["cmd-search"])
    app.include_router(super_admin_router)

    return app


def run() -> None:
    """Entry point for the ``portfoliflow-web`` console script.

    Configures the application's own loggers here, at the one place the
    serve command owns: every ``cli/`` command calls
    :func:`core.logging_setup.configure_logging` for itself, and this
    command had no equivalent — so under ``portfoliflow-web`` every INFO
    line the app emitted went nowhere, Python's last-resort handler
    passing WARNING and above only. Deliberately *not* in
    :func:`create_app` or the lifespan: the test suite builds many apps
    per process and ``caplog`` must keep working unchanged.

    :func:`configure_logging` is idempotent, so a process that already
    configured logging (a CLI command, a test) is unaffected, and
    uvicorn's own loggers keep their handlers — its default logging
    config does not disable existing ones.

    ``timeout_graceful_shutdown`` bounds how long uvicorn waits for open
    connections after SIGTERM (``SHUTDOWN_DRAIN_SECONDS``, D-HS-4-3): an open
    event stream would otherwise hold the drain until systemd kills the
    process, and the lifespan's shutdown — which waits for the reading runs
    in flight — would never run.
    """
    settings = get_web_settings()
    configure_logging(settings.log_level)
    uvicorn.run(
        "web.main:create_app",
        factory=True,
        host=settings.web_host,
        port=settings.web_port,
        timeout_graceful_shutdown=SHUTDOWN_DRAIN_SECONDS,
    )
