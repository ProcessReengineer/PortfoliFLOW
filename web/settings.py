# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (c) 2025-2026 Sönke Pinkernelle

"""Web-specific settings for the FastAPI variant.

Kept separate from ``core/config.py`` because the latter is the
framework-free ``Settings`` singleton (``get_config()``) that ``core``
(the application database role in ``core/repositories/_session.py``),
the CLI, the module shells and the case-attachment caps in
``web/routes/cases.py`` read; polluting it with web-only knobs would
force every one of those callers to validate FastAPI settings it does
not use.

All values are read from environment variables / ``.env`` via
``pydantic-settings``. The defaults match what an operator running
``portfoliflow-web`` on a developer laptop expects.
"""

from __future__ import annotations

from pathlib import Path
from typing import NamedTuple, Self

from pydantic import field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from services.turn_gate import (
    DEFAULT_TURN_CONCURRENCY_LIMIT,
    MAX_TURN_CONCURRENCY_LIMIT,
    MIN_TURN_CONCURRENCY_LIMIT,
)

# Bounds for ``TICK_SCHEDULER_INTERVAL_SECONDS`` (ADR-0117 §4). Below the
# floor the two due reads stop being "one cheap SELECT now and then" and
# become self-inflicted load; above the ceiling the tick is coarser than an
# hour, which no per-tenant cadence expects.
_MIN_TICK_INTERVAL_SECONDS = 5
_MAX_TICK_INTERVAL_SECONDS = 3600

# The default of ``AGENT_JOBS_PER_TENANT`` (ADR-0152 §4.3). An operating fact,
# settled only under real load: a changed default is a code and changelog
# change, not a revision of the decision of record (ADR-0152 §4.6).
_DEFAULT_AGENT_JOBS_PER_TENANT = 3

# The levels ``LOG_LEVEL`` may name. The same set ``core.config`` validates
# its own ``LOG_LEVEL`` against — one spelling of the knob across both
# entry points, so an operator who sets it once gets it everywhere.
_VALID_LOG_LEVELS = frozenset({"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"})


class PrivilegedDatabaseUrl(NamedTuple):
    """The URL the web process builds its RLS-bypassing engine from."""

    url: str | None
    variable: str | None  # "DATABASE_URL_PLATFORM", "DATABASE_URL_SUPERUSER" or None


class WebSettings(BaseSettings):
    """Runtime configuration for the FastAPI variant."""

    model_config = SettingsConfigDict(
        env_file=str(Path(__file__).resolve().parents[1] / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    web_host: str = "127.0.0.1"
    web_port: int = 8000
    session_cookie_name: str = "portfoliflow_session"
    csrf_cookie_name: str = "portfoliflow_csrf_pre_session"

    # The level ``web.main.run`` configures the application's own loggers at.
    # Read here rather than in ``core.config`` because the serve command must
    # not build the ``core.config`` ``Settings`` singleton just to learn one
    # string; both read the same ``LOG_LEVEL`` variable, so the operator sets
    # it once. Without this, ``portfoliflow-web`` configured no logging at
    # all and every INFO line the app emitted — the Telegram bot's
    # ``dispatcher registered`` lines among them — was swallowed by Python's
    # last-resort handler, which passes WARNING and above only.
    log_level: str = "INFO"

    # The application-wide Postgres connection URL. Read here so the
    # web lifespan can build the engine without re-reading os.environ.
    database_url: str | None = None

    # The two URLs the web process may build its RLS-bypassing engine from
    # (``app.state.audit_engine``). ``database_url_platform``
    # (``DATABASE_URL_PLATFORM``) names the role ``portfoliflow_platform`` —
    # RLS bypass and nothing else (ADR-0143) — and is what the privileged
    # engine is built from. ``database_url_superuser``
    # (``DATABASE_URL_SUPERUSER``) is the fallback when it is unset, so an
    # installer-made or existing installation behaves as before. Only
    # :meth:`privileged_database_url` knows that order. The seven consumers of
    # the engine are enumerated in ``web/main.py`` and pinned by the
    # regression guard
    # ``tests/regression/test_audit_engine_only_writes_login_audit.py``.
    database_url_platform: str | None = None
    database_url_superuser: str | None = None

    # When True (production), session and CSRF cookies are marked
    # ``Secure`` so they are only sent over TLS. Local development
    # over plain HTTP needs this False.
    session_cookie_secure: bool = False

    # OpenRouter (or any OpenAI-compatible) endpoint for Shirley, read
    # from .env. Since ADR-0112 §4b each turn resolves its endpoint, key
    # and model through the credential resolver (vault first, then the
    # environment); ``openrouter_base_url`` is the deployment default
    # when no scope configures one, and the tick runner reads
    # ``openrouter_api_key`` to tell whether any credential is reachable. The bot reads
    # the same three variables — sharing them here means the operator
    # configures Shirley once for both surfaces.
    #
    # ``openrouter_api_key`` is optional so the server still starts on
    # a contributor laptop without LLM access; the chat endpoint then
    # responds 503 with a message pointing the operator at .env.
    openrouter_base_url: str = "https://openrouter.ai/api/v1"
    openrouter_api_key: str | None = None
    shirley_model: str | None = None

    # The built-in tick scheduler (ADR-0117 §4). Which tick source runs is
    # process topology, not domain data, so it is environment scope and
    # deliberately neither UI-editable nor database-resident; per-tenant
    # cadence stays the only tenant-facing scheduling knob.
    #
    # ``False`` starts no in-process task — the operator drives
    # ``portfoliflow irene-tick`` / ``portfoliflow market-data-tick``
    # externally instead (the systemd units under ``docs/deploy/``, cron, …).
    # Running both at once is safe by construction: every beat is claimed
    # with ``pg_try_advisory_xact_lock``, so whichever tick source fires
    # first beats a tenant and the other skips — an existing systemd
    # deployment can therefore migrate in either order.
    tick_scheduler_enabled: bool = True

    # How often the task asks "who is due?". This is the *tick* interval,
    # never a cadence: cadence is per-tenant data in ``irene_schedule`` /
    # ``market_data_schedule``, and no value here changes when a tenant is
    # due — only how promptly a due tenant is noticed. Bounds-checked below.
    tick_scheduler_interval_seconds: int = 60

    # How many of Shirley's turns may run at the same time in this process
    # (``AI_TURN_CONCURRENCY_LIMIT``, ADR-0144 §2). Turns of one person stay
    # serial whatever the value; this bounds the turns of different people.
    # 1 restores process-wide serial turns — the operator's fallback.
    # Bounds-checked below; the bounds live in ``services.turn_gate``.
    ai_turn_concurrency_limit: int = DEFAULT_TURN_CONCURRENCY_LIMIT

    # How many agents' jobs may run at the same time in this process
    # (``AGENT_CONCURRENCY_LIMIT``, ADR-0152 §4.2): between 0 and the turn
    # ceiling above minus one, so at least one place is never taken by an
    # agent. 0 switches agents off on the machine. ``None`` — the variable
    # unset — means the ceiling minus one; read the number through
    # :meth:`resolved_agent_concurrency_limit`, never the field. Checked
    # against the ceiling below, across the two fields.
    agent_concurrency_limit: int | None = None

    # How many jobs may run for one tenant at the same time
    # (``AGENT_JOBS_PER_TENANT``, ADR-0152 §4.3). At least 1, checked below.
    # It has no upper bound and is not checked against the machine's limit: a
    # value above that limit never binds, and a small ceiling must start with
    # this default untouched.
    agent_jobs_per_tenant: int = _DEFAULT_AGENT_JOBS_PER_TENANT

    # Upper bound for one Excel workbook on the Data Import section, in
    # megabytes (``WEB_MAX_UPLOAD_SIZE_MB``). ``web/routes/data_import.py``
    # reads it from the app's settings, so it is fixed at startup like every
    # other field. Bounds-checked below.
    web_max_upload_size_mb: int = 50

    # Short build identifier the status bar and the login footer show and
    # pin the AGPL §13 source link to (ADR-0108). Set by the deployment
    # (``BUILD_SHA``); unset or blank renders as ``"dev"``.
    build_sha: str = "dev"

    @field_validator("log_level")
    @classmethod
    def _validate_log_level(cls, value: str) -> str:
        """Normalise and bounds-check ``LOG_LEVEL``.

        Mirrors ``core.config.Settings.__post_init__``: reject rather than
        fall back. A typo that silently degraded to INFO would look like a
        working configuration while the DEBUG lines the operator turned it
        up for never appeared.

        Args:
            value: The configured level name, in any case.

        Returns:
            The level, upper-cased, when it names a real logging level.

        Raises:
            ValueError: If the value is not one of ``_VALID_LOG_LEVELS``.
                Pydantic surfaces this as a ``ValidationError`` from
                ``WebSettings()``, i.e. before the app is built.
        """
        normalised = value.strip().upper()
        if normalised not in _VALID_LOG_LEVELS:
            raise ValueError(
                f"Invalid LOG_LEVEL {value!r}. Must be one of {sorted(_VALID_LOG_LEVELS)}."
            )
        return normalised

    @field_validator("tick_scheduler_interval_seconds")
    @classmethod
    def _validate_tick_interval(cls, value: int) -> int:
        """Reject an out-of-bounds tick interval at settings load.

        Fail fast rather than clamp: a silently corrected interval leaves
        the deployment ticking at a rhythm nobody configured and nobody can
        see, which is worse than a startup that refuses with the reason.

        Args:
            value: The configured interval in seconds.

        Returns:
            The value, unchanged, when it is within bounds.

        Raises:
            ValueError: If the value is outside
                ``[_MIN_TICK_INTERVAL_SECONDS, _MAX_TICK_INTERVAL_SECONDS]``.
                Pydantic surfaces this as a ``ValidationError`` from
                ``WebSettings()``, i.e. before the app is built.
        """
        if not _MIN_TICK_INTERVAL_SECONDS <= value <= _MAX_TICK_INTERVAL_SECONDS:
            raise ValueError(
                "TICK_SCHEDULER_INTERVAL_SECONDS must be between "
                f"{_MIN_TICK_INTERVAL_SECONDS} and {_MAX_TICK_INTERVAL_SECONDS} "
                f"seconds (got {value})."
            )
        return value

    @field_validator("ai_turn_concurrency_limit")
    @classmethod
    def _validate_turn_concurrency_limit(cls, value: int) -> int:
        """Reject an out-of-bounds turn concurrency limit at settings load.

        Fail fast rather than clamp, as for the tick interval: a silently
        corrected limit would run the deployment at a concurrency nobody
        configured.

        Args:
            value: The configured number of turns that may run at once.

        Returns:
            The value, unchanged, when it is within bounds.

        Raises:
            ValueError: If the value is outside
                ``[MIN_TURN_CONCURRENCY_LIMIT, MAX_TURN_CONCURRENCY_LIMIT]``.
                Pydantic surfaces this as a ``ValidationError`` from
                ``WebSettings()``, i.e. before the app is built.
        """
        if not MIN_TURN_CONCURRENCY_LIMIT <= value <= MAX_TURN_CONCURRENCY_LIMIT:
            raise ValueError(
                "AI_TURN_CONCURRENCY_LIMIT must be between "
                f"{MIN_TURN_CONCURRENCY_LIMIT} and {MAX_TURN_CONCURRENCY_LIMIT} "
                f"(got {value})."
            )
        return value

    @field_validator("agent_jobs_per_tenant")
    @classmethod
    def _validate_agent_jobs_per_tenant(cls, value: int) -> int:
        """Reject a tenant limit below one at settings load (ADR-0152 §4.3).

        Fail fast rather than clamp, as for the turn ceiling. Zero is refused
        too: agents are switched off for the machine by
        ``AGENT_CONCURRENCY_LIMIT=0`` and for one tenant by the tenant's own
        switch, and a third way to say it would only hide which one applies.

        Args:
            value: The configured number of jobs one tenant may run at once.

        Returns:
            The value, unchanged, when it is at least 1.

        Raises:
            ValueError: If the value is below 1. Pydantic surfaces this as a
                ``ValidationError`` from ``WebSettings()``, i.e. before the
                app is built.
        """
        if value < 1:
            raise ValueError(f"AGENT_JOBS_PER_TENANT must be at least 1 (got {value}).")
        return value

    @model_validator(mode="after")
    def _validate_agent_concurrency_limit(self) -> Self:
        """Check ``AGENT_CONCURRENCY_LIMIT`` against the turn ceiling (ADR-0152 §4.2).

        A check across two fields, so it runs after both are loaded; it does
        not run when the ceiling itself was refused. Fail fast rather than
        clamp: a silently lowered limit would leave fewer agents running than
        the operator configured, with nothing saying why. An unset limit is
        not judged — :meth:`resolved_agent_concurrency_limit` computes it
        from the ceiling.

        Returns:
            The settings, unchanged.

        Raises:
            ValueError: If the limit is set and outside
                ``[0, ai_turn_concurrency_limit - 1]``. Pydantic surfaces this
                as a ``ValidationError`` from ``WebSettings()``, i.e. before
                the app is built.
        """
        limit = self.agent_concurrency_limit
        if limit is None:
            return self
        ceiling = self.ai_turn_concurrency_limit
        if not 0 <= limit <= ceiling - 1:
            raise ValueError(
                f"AGENT_CONCURRENCY_LIMIT must be between 0 and {ceiling - 1} — "
                f"AI_TURN_CONCURRENCY_LIMIT ({ceiling}) minus one, so that one "
                f"place is never taken by an agent (got {limit})."
            )
        return self

    @field_validator("web_max_upload_size_mb")
    @classmethod
    def _validate_max_upload_size(cls, value: int) -> int:
        """Reject an upload cap below one megabyte at settings load.

        The same fail-fast rule as the tick interval: a value that silently
        degraded to a default would look like a working configuration while
        the deployment enforced a limit nobody set. A non-integer value is
        already refused by the ``int`` annotation.

        Args:
            value: The configured cap in megabytes.

        Returns:
            The value, unchanged, when it is at least 1.

        Raises:
            ValueError: If the value is below 1. Pydantic surfaces this as a
                ``ValidationError`` from ``WebSettings()``, i.e. before the
                app is built.
        """
        if value < 1:
            raise ValueError(f"WEB_MAX_UPLOAD_SIZE_MB must be at least 1 (got {value}).")
        return value

    @field_validator("build_sha")
    @classmethod
    def _normalise_build_sha(cls, value: str) -> str:
        """Strip ``BUILD_SHA``; a blank value means a development build.

        Args:
            value: The configured identifier.

        Returns:
            The stripped identifier, or ``"dev"`` when it is blank.
        """
        return value.strip() or "dev"

    def resolved_agent_concurrency_limit(self) -> int:
        """Return how many agents' jobs may run at once on this machine (ADR-0152 §4.2).

        Returns:
            ``AGENT_CONCURRENCY_LIMIT`` when it is set; otherwise the turn
            ceiling minus one. 0 means agents are switched off on the machine
            — set so, or the consequence of a ceiling of 1.
        """
        if self.agent_concurrency_limit is not None:
            return self.agent_concurrency_limit
        return self.ai_turn_concurrency_limit - 1

    def privileged_database_url(self) -> PrivilegedDatabaseUrl:
        """Resolve "platform, else superuser" (ADR-0143 clause 2).

        A blank or whitespace-only value counts as unset.

        Returns:
            The URL the privileged engine is built from and the name of the
            variable it came from; both ``None`` when neither is set.
        """
        platform_url = (self.database_url_platform or "").strip()
        if platform_url:
            return PrivilegedDatabaseUrl(platform_url, "DATABASE_URL_PLATFORM")
        superuser_url = (self.database_url_superuser or "").strip()
        if superuser_url:
            return PrivilegedDatabaseUrl(superuser_url, "DATABASE_URL_SUPERUSER")
        return PrivilegedDatabaseUrl(None, None)


def get_web_settings() -> WebSettings:
    """Return a fresh ``WebSettings`` instance.

    Not memoised: the FastAPI app factory builds settings once at
    startup, and tests may want to override the URL on a per-call
    basis.
    """
    return WebSettings()
