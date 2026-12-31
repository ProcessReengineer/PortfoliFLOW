# PortfoliFLOW — Architecture

This document explains the architecture of PortfoliFLOW: not just *what* the structure is, but *why* it is the way it is. It is intended for human developers joining the project, for AI assistants generating new code, and for external reviewers (auditors, compliance, institutional investors, GP partners) who need to understand how the system is organised before they can trust its outputs.

This document is the canonical narrative description of the architecture. Four sister documents complete the picture:

- **`AGENTS.md`** — the *rules* file for coding agents, read automatically at the start of a session by coding agents, Claude Code included. A concise, prescriptive operational subset of this document: dependency rules, AI hard rules, code, UI and test conventions, the working protocol, the Git rules, the Excel import invariants. For depth, `AGENTS.md` references this document (ADR-0134).
- **`docs/glossary.md`** — the *canonical glossary*: every project term with its code mapping and definition, the project-name spellings, and the German-to-English domain equivalents. This document and `AGENTS.md` point to it and carry no copy (ADR-0134).
- **`docs/adr/`** — the *decision log*. Numbered Architecture Decision Records (ADR-0001 onward) that capture each architecturally significant decision, the alternatives considered, and the consequences accepted. ADRs are immutable in spirit; when a decision changes, a new ADR supersedes the old one.
- **`docs/roadmap.md`** — the *steering document*: what is active, what comes next and in which order, the ideas on file, what was decided against, and what has shipped, under flat IDs (`#001`…). It records no history; that lives in git and in `CHANGELOG.md`.

Where documents disagree, an accepted ADR wins over everything; `AGENTS.md` wins on *rules*; `docs/glossary.md` is canonical for *terms*; this document is the narrative and yields to all three (ADR-0134).

Several ADRs still cite legacy A/B/C/D roadmap IDs (e.g. `A1`, `B2`, `B5d`); they resolve to the flat `#NNN` IDs through the appendix of `docs/roadmap.md` and are retained, since accepted ADRs and their cross-references are not rewritten.

---

## Where the project is today

PortfoliFLOW is an AI-native platform for institutional portfolio management. Its scope explicitly *includes, but is not limited to*, fund-of-funds and alternative-investment mandates; it serves institutional allocators broadly (Versorgungswerke, family offices, endowments, asset managers). ADR-0074 is the authoritative product-scope statement and governs where older records still carry the narrower fund-of-funds-boutique framing.

PortfoliFLOW migrated from a PyQt6 desktop application to a FastAPI/Jinja2/HTMX web application over Phases 1–6 of a tagged-strangler migration (ADR-0033, ADR-0039). Phase 6 (Block 1) completed in May 2026, making the web variant the primary surface; the PyQt6 GUI was then removed from the repository in July 2026 (ADR-0094 Stage 1), leaving the web variant as the sole surface.

The data model is Postgres-backed, multi-tenant from the schema upward, and isolated per tenant by row-level security (ADR-0034, ADR-0035). Migrations are managed by Alembic; `alembic heads` names the current head. A single operator CLI (`portfoliflow`, ADR-0040) handles provisioning, key custody, diagnostics and the periodic ticks.

The AI substrate — Shirley, Irene's checks, the Tool Registry, web research, the Report Scraper — runs through a Qt-free core (`services/ai_service_core.py`, ADR-0038). The web variant and the optional Telegram bot consume the same core directly. Tool execution propagates a tenant-scoped context object (ADR-0047) so analytics tools always run against the requesting user's data.

This document describes the system as it exists *today*. Planned-but-unbuilt items are confined to the section "Planned architecture" near the end, and to the roadmap.

---

## Guiding principles

These principles predate the web migration and survived it intact. They are the reason new functionality can still be added in small, reviewable diffs.

**1. Modules are independent units.**
Each module in `modules/` can be developed, tested, replaced, or removed without affecting any other module. A module file never imports from a sibling module. If two modules need to share logic, that logic belongs in `core/`, `services/`, or `services/analytics/` — never in another module.

**2. The presentation layer knows nothing about business logic.**
The web layer under `web/` contains only presentation code: routing, rendering, request/response shaping. It reaches business logic through `services/` and imports nothing from `modules/` (a regression test admits `modules.module_registry` only, and `web/` does not use it at present). It never contains calculations, data transformations, or schema knowledge.

**3. New functionality is always additive.**
Adding a module creates new files and touches existing ones only at fixed registration points: the import in the Area's `__init__.py` (the `@registry.register` decorator does the rest), and — for a view — one `SectionMeta` in `_SECTIONS_BY_AREA`, one include in the Area body partial and one `include_router` call in `web/main.py` (`AGENTS.md`, "Adding a module or a view"). ADR-0016's three-line rule predates the Section catalogue; its intent — append at known points, never restructure — holds. This makes AI-assisted development safe: a prompt for a new module cannot accidentally break existing functionality.

**4. Registries mark the seams.**
`modules/module_registry.py` (ADR-0003) records which modules exist and which Area each belongs to; tests and the module shells consult it, the web surface does not. Which Sections an Area shows is the static catalogue `_SECTIONS_BY_AREA` in `web/shell.py` (ADR-0134 §4), pinned to the Area body partials by `tests/regression/test_section_catalogue_matches_body_partials.py`. For AI tools the single seam holds without qualification: every AI-callable tool registers with `services/tool_registry.py` (ADR-0012) under a trust class, and nothing reaches a tool any other way.

**5. Configuration is injected, not imported.**
Every module receives a `Settings` instance through its constructor, and the entry points read typed settings objects (`Settings`, `WebSettings`, `BotSettings`). Since ADR-0112 most runtime configuration is resolved per call through the scoped-settings chain rather than read from the environment. A handful of call-time `os.getenv` reads remain in `services/` — the market-data adapter hosts — none of them at import time; the voice service reads no environment at all since ADR-0136 (its `VOICE_*` variables are the application-scope links of the scoped-settings chain, resolved per request by the surfaces). `web/` reads no environment variable itself: the upload size limit and the build SHA are `WebSettings` fields (`tests/regression/test_web_no_env_reads.py`).

**6. Pure analytics is dual-consumption-ready.**
The `services/analytics/` layer (ADR-0013, ADR-0045) is pure: no database session, no HTTP, no presentation coupling. It receives its inputs as arguments — DataFrames, arrays, and DTO dataclasses from `core/repositories/` — and returns structured result objects. Anything that depends on the database or the request shape is *above* analytics, never inside it. This is what allowed Phase 5 to migrate the Charts and Statistics surfaces onto the web stack without any rework of the maths.

**7. Decisions are recorded, not remembered.**
Every architecturally significant decision is captured in an ADR before the code lands. The decision log is part of the deliverable. In an audit context (BAIT/VAIT, DORA, SOC 2, ISO 25010), the ADR trail is the evidence that decisions were made deliberately rather than by accident.

---

## Canonical terminology

The binding terms — architecture and layers, the Areas and their work objects,
tenancy, AI and agents, the investment domain, currency and cash, the Watch
Desk and the provider channel — are defined in [`docs/glossary.md`](./glossary.md),
the canonical glossary (ADR-0134). This document uses those terms and does not
repeat their definitions.

---

## Layered architecture and dependency rules

PortfoliFLOW is a strict layered system with one-way dependencies (ADR-0001):

```
  entry points      web/          bot/          cli/
                      │             │             │
                      ▼             ▼             ▼
  business layer    services/  (incl. analytics/)   ◄──  modules/  (registered shells)
                      │                                    │
                      ▼                                    ▼
  infrastructure    core/  (config, exceptions, models, repositories)
```

`core/` sits at the bottom and imports nothing from the project, so every layer can depend on it while it depends on none. `services/` holds the integrations, the orchestration and — in `services/analytics/` — the pure calculations; it is what the three entry points call. `modules/` holds the registered module classes of each Area; they consume `services/` and are not on the web request path (see `modules/` below). `web/`, `bot/` and `cli/` are the entry points: `web/` and `bot/` serve requests as the unprivileged application role (the few sanctioned uses of the privileged engine are named where they occur below), while `cli/` connects as the superuser (ADR-0040 §2).

The binding import rules — what each layer may import, the documented exceptions (`cli/irene_tick.py` reading `web.settings`, `web/` starting and querying the in-process bot, and the AI core's default-tool registration) and the regression tests that enforce them — are in `AGENTS.md`, "Dependency rules". This section describes the shape; `AGENTS.md` decides.

---

## Layer responsibilities

### `core/`

Cross-cutting infrastructure that every other layer depends on. Kept minimal and stable; changes here affect everything.

| File / subpackage | Responsibility |
|---|---|
| `base_module.py` | Abstract base class every Module subclasses. Enforces `module_name` and `module_area` at construction time (ADR-0003). |
| `chart_helpers.py` | Shared matplotlib helpers for the DataStore-bound report builders and Shirley's chart tool. Never imported by `web/`. |
| `config.py` | `Settings` dataclass loaded from environment / `.env`. Injected, not global. |
| `exceptions.py` | `PortfoliFlowError` hierarchy. Project exceptions subclass it (ADR-0044, supersedes ADR-0005); the three kinds that stand outside are named in ADR-0151 and pinned by a regression guard. |
| `logging_setup.py` | Logging initialisation. Called once per process from each entry point. |
| `data_store.py` | In-memory named-DataFrame store. A Stage-2 sunset artefact (ADR-0094 §5): still consumed by the DataStore-coupled reporting engine and a few module shells; not used by `web/` per ADR-0041 (ADR-0004). |
| `decimal_input.py` | Server-side parsing of operator-typed numbers in German or English notation (`docs/ux/ui-standards.md` §2.5 R10). |
| `persistent_data_store.py` | Strangler bridge between the in-memory DataStore and Postgres. Not imported by `web/`. |
| `models/` | SQLAlchemy 2 ORM models — `Tenant`, `User`, `Investment`, `InvestmentNav`, `InvestmentCashflow`, `InvestmentCountryWeight`, `InvestmentSectorWeight`, `InvestmentRegionWeight`, `Region`, `RegionCountryMembership`, `Country`, `Sector`, `AssetClass`, `SAAConfiguration`, `SAAAssetClassInput`, `SAACorrelation`, `DataUpload`, `DataUploadSheet`, `AuditLog`, `DataStoreEntry`, `AnlVCategory`, `LimitSet`, `Limit`, `Benchmark`, `BenchmarkObservation`, `AssetClassBenchmarkMapping` (ADR-0061), `InvestmentBondAnalytics`, `InvestmentMaturityWeight`, `InvestmentRatingWeight` (ADR-0079), `FxRate` (ADR-0099), `InstrumentPrice`, `PositionTransaction` (ADR-0097/0098), `InvestmentIdentifier`, `MarketDataSchedule`, `IreneFinding`, `IreneSchedule`, `IreneWatchState` (ADR-0089), `IreneBriefing`, `WatchFamilyScope` (ADR-0133), `Case`, `CaseEntry`, `CaseAttachment` (ADR-0107), `CaseThread`, `CaseKept`, `CaseFigure`, `CaseConversation`, `CasePoint`, `CaseDecision`, `CaseInvestment`, `CaseProposal` (ADR-0138), `ScopedSetting` (ADR-0112), `Watchpoint`, `FloorCalibration` (ADR-0116), `TradeTicket`, `TradeTicketEffect` (ADR-0128), `DocumentReading`, `ReadingPurge` (ADR-0139), `AgentJob`, `AgentJobStep` (ADR-0152). `core/models/__init__.py` exports the full set. |
| `repositories/` | Repository pattern over the ORM (ADR-0018). One repository per aggregate. All queries pass through these; routes and services never touch ORM directly except inside a repository. |
| `chart_theme.py`, `ui_theme.py`, `theme_service.py` | Theme infrastructure (ADR-0021, ADR-0025). |
| `tenant_constants.py` | Sentinel tenant UUID and the GUC name (`app.tenant_id`) used by RLS policies. |

### `services/`

External integrations and business services. The largest layer in line count. Organised by topic, not by Area — services are cross-cutting by definition.

| Subpackage / file | Responsibility | Authoritative ADR |
|---|---|---|
| `ai_service_core.py` | Qt-free AIService core. The streaming generator `stream_response` is the single entry point for every consumer (web routes, bot, tests). | ADR-0038 |
| `tool_registry.py` | Single seam for AI-callable tools. Every tool registers here with an explicit trust class. | ADR-0012 |
| `tool_classes.py` | The four trust classes: `READ_INTERNAL`, `WRITE_INTERNAL`, `READ_EXTERNAL_UNTRUSTED`, `EXTERNAL_EFFECT`. | ADR-0022 |
| `tools/` | Concrete AI-callable tool implementations: `chart_tools`, `investment_tools`, `web_research_tool`, `analysis_tools` (the back-office limit-coverage / SAA-hypothetical / portfolio-statistics tools, ADR-0069), `case_tools` (`list_cases`, `get_case`, `search_cases`; `case_add`, the first `WRITE_INTERNAL` registration — ADR-0138 §10) and `reading_tools` (`list_readings`, `get_reading`, `search_readings`, the Reading Desk's three `READ_EXTERNAL_UNTRUSTED` reads — ADR-0139 §8) — six tool modules; the four DataStore tools were unregistered by ADR-0149 — plus the `_tool_context.py` carrier and `_async_bridge.py` helper used by ADR-0047. | ADR-0012, ADR-0022, ADR-0028, ADR-0047, ADR-0069, ADR-0138, ADR-0139, ADR-0149 |
| `agents/` | Agents — Shirley working on a job in the background (ADR-0152); no route and no gesture starts one yet. **The rules:** `limits.py` (the limits of a person and of one job), `job_limits.py` (the five a job is filed with), `admission.py` (from counts alone: run, queue with a reason, or refuse), `switch.py` (the tenant's switch `agents.enabled`, on unless `false`), `wording.py` (the fixed texts). **What a model is told and offered:** `plan.py`, `work.py` and `compose.py` (the three calls), `context.py` (the bounds and fences they share), `allowlist.py` (the read tools of a work step), `press.py` (the note a press query leaves). **What drives a job:** `start.py` (refuse a start or file it), `runner.py` (the queue and the tally of running jobs), `job.py` (one job's stages up to its landing), `stop.py` (who may stop a job), `restart.py` (the start-up walk). All of these ask the database, the press and the model through ports; `store.py` holds the adapters and is the one module of the package that imports the repositories. The record is `core/repositories/agent_job_repository.py`; the runner of the web process is built in `web/agent_runner.py`. See "AI service architecture". | ADR-0152 |
| `analytics/` | Pure, DB-free, Qt-free calculation layer. Submodules: `investment_returns`, `statistics`, `correlation`, `efficient_frontier`, `portfolio_aggregation`, `benchmark_comparison` (ADR-0061), `limit_coverage` (ADR-0055/0056/0060), plus `portfolio_optimizer` and `sample_window` folded in from the former top-level `analytics/` package (ADR-0045 fold fulfilled by ADR-0094). Irene's judgement layers live here too: `irene_delta` and `irene_floor` (ADR-0087/0088), and — since ADR-0116 §4 — the four signal-family producers `price_watch`, `fx_watch`, `nav_freshness` and `cash_coverage_watch` over the shared `signal_watch` contract. | ADR-0013, ADR-0045, ADR-0116 |
| `auth/` | Local-password backend (argon2-cffi), session repository, login audit. The auth backend's `login_audit` write is the first of seven sanctioned consumers of the privileged engine, enumerated in the `web/main.py` module docstring (ADR-0143 clause 3 names six, ADR-0152 §8.5 the seventh). | ADR-0036 |
| `benchmark_comparison/` | `BenchmarkComparisonService` — orchestrates the per-investment-vs-benchmark, asset-class-composite, and SAA-hypothetical comparisons over the benchmark repositories and the SAA service. Converts into the tenant's functional currency at the ADR-0099 §4 boundary (`build_portfolio_fx_converter`), at all three assembly sites (`_build_investment_return_series`, `_build_composite_series`, `_build_actual_portfolio_returns`), before any return derivation — uniformly, so there is no per-site currency exception. | ADR-0061, ADR-0102 |
| `cases/` | The Cases working file's impure half (ADR-0138): `stand.py` composes "Where we stand" read-only from the Watch Desk resolution, the investment reads, FX and ticket reads — no DB write, no import from `services/analytics` (pinned by `tests/regression/test_cases_stand_reads_only.py`); `system_lines.py` the template texts and writers of the record's system lines; `wake.py` the wake-up's tenant enumeration for the tick runner's case step; `file_text.py` the file as text — Shirley's brief and `get_case`'s answer, one digest-bounded composition; `proposals.py` the pure half of the proposal one-shots. | ADR-0138 |
| `chart_specs/` | Plotly chart-spec generators for the web variant. One spec per chart type. | ADR-0045 |
| `credential_vault/` | Fernet encrypt/decrypt for the `is_secret` scoped-setting rows, plus the provider / setting taxonomy that says which keys exist and which of them are secrets. The master key (`CREDENTIAL_VAULT_MASTER_KEY`) is read from the environment only and never persisted to the database. Consumed by the scoped-setting repository and the `vault-*` CLI commands. | ADR-0112 |
| `data_normalization/` | Excel → DTO transformation pipeline. The parsing path consumed by the web data-import upload. | ADR-0009, ADR-0043 |
| `front_office_charts/` | `ArchetypeChartsService` — per-archetype data assembly for the Front-Office archetype-charts triplet; resolves an investment's presentation archetype and returns the pure tile inputs and KPI payload the route builds Plotly specs from. | ADR-0082 |
| `front_office_overview/` | `FrontOfficeOverviewService` — composes the Front Office "Overview" headline KPI strip and chart row from `PortfolioReviewService` plus the AUM derivation in `services/investments/aum.py` (Σ NAV, ADR-0103 §2). | ADR-0067, ADR-0072 |
| `fx/` | Pure FX conversion layer for the functional-currency model. `FxConverter` (a stateless value object built from a rate frame: identity short-circuit, triangulation via the reference currency, point-in-time `convert` and vectorised `convert_series`, ADR-0060-style carry-forward) plus `PortfolioFxConverter` / `build_portfolio_fx_converter`, which resolve the tenant's functional currency and assemble the conversion boundary. A missing rate raises a typed `MissingFxRateError` — there is **no silent 1:1 fallback anywhere**. Performs no I/O itself; consumed at the ADR-0099 §4 boundary by `PortfolioReviewService` and `LimitsCoverageService` (ADR-0099) and — since ADR-0102 — by `PortfolioAnalysisService`, `StatisticsService`, and `BenchmarkComparisonService`, so `services/analytics/` keeps its single-currency contract and ADR-0013 purity. One conversion idiom, five callers: ADR-0102 added consumers to this seam rather than a variant of it. | ADR-0099, ADR-0100, ADR-0102 |
| `investments/` | `InvestmentService` — orchestrates the Investment / NAV / Cashflow / weights repositories for read-aggregation DTOs and the Excel-import replace-by-investment workflow. Also hosts the position-model trio (ADR-0097/0098): `holdings.py` (pure, stdlib-only holdings derivation over the transaction ledger — purity pinned by `tests/regression/test_holdings_pure.py`), `nav_materialisation.py` (the DB-writing computed-NAV materialisation service: classify-then-write plus stranded-row deletion), and `valuation_mode.py` (the pure flip-precondition predicate shared by the flip action and the positions-panel gating). The live-ingest side adds `live_refresh.py` (the per-tenant refresh core: resolves eligible investments, drives the fetch-kind list off the capability matrix, writes through `ingest_normalized_series` as the tenant system actor with per-investment error containment), `live_schedule.py` (the cross-tenant due read behind the out-of-process tick), `market_linked.py` (the pure live-eligibility predicate — `listed_equity` / `listed_bonds` carrying a primary `isin` / `ticker` / `figi`), `credential_resolver.py` (the single credential façade of ADR-0112 §4: per provider, the vault's user scope, then its tenant scope, then the environment where the provider's fallback policy allows it, and otherwise an explicit failure — ADR-0095 §1 as generalised by ADR-0112 §1), and `cashflow_dedup_key.py` (the pure, DB-free deterministic SHA-256 dedup key over the cashflow identity tuple). | ADR-0043, ADR-0092, ADR-0093, ADR-0095, ADR-0097, ADR-0098 |
| `irene/` | Irene — the Watch Desk heartbeat. Cross-tenant cadence & scheduling, the tenant-scoped beat handler that drives one synthesis and persists surfaced findings, the `surface_finding` synthesis tool (ADR-0088), and the three delta detectors — `internal_delta` (quota), `rss_delta` (press) and `signal_delta` (the four defined signal families, ADR-0116 §4) — over the `b019` persistence layer. Since ADR-0116 the beat holds no calibration of its own: it resolves once per run through `services/watch_desk/overlay.py` and threads the result — one effective `FloorConfig` plus the resolved per-subject WARN thresholds, deltas and mutes — into the pure layers as plain arguments, so `DEFAULT_FLOOR_CONFIG` is only ever the composition input. `signal_delta` is deliberately the **stateful** half alone (watch-state upsert, acknowledged capture, delta decision, mute gate, wording): the fetch-and-produce half it used to own moved to `services/watch_desk/signal_observation.py` so the monitor could render the very same observation without a second path. | ADR-0085, ADR-0086, ADR-0087, ADR-0088, ADR-0116 |
| `limits/` | `LimitsCoverageService` — orchestrates the Phase-7 limit-coverage surface (SAA / AnlV families) over the limits, NAV, FX-rate and asset-class repositories; AUM is Σ NAV (ADR-0103 §2). | ADR-0055, ADR-0056, ADR-0060 |
| `market_data/` | Provider-agnostic live market-data ingest — the second producer feeding the `InvestmentService` write path, parallel to `web_research/` / `voice/`. An async `MarketDataProvider` port, a provider-blind `NormalizedSeries` DTO defined around the target tables, a declarative capability matrix (`config/market_data_capabilities.yaml`) carrying a per-provider `enabled` flag (a disabled provider is dropped from routing) and a per-provider credential policy, Yahoo (native-async) + synthetic (fixture-driven test-event) adapters, a **Bloomberg Desktop-API adapter** (fixture-validated against a synchronous `BloombergGateway` seam, bridged at exactly one `asyncio.to_thread` site; ships `enabled: false` pending a live smoke against an entitled Terminal), and deterministic OpenFIGI ISIN/ticker→FIGI resolution. No DB, LLM, or repository coupling. | ADR-0090, ADR-0091, ADR-0095 |
| `overlay/` | The pure scenario-overlay contract: an ordered list of four transformation kinds (`insert_transaction`, `repace_flows`, `market_shock`, `fx_shock`) applied to assembled plan-world frames. Three fold here as `frames → frames` executors; `fx_shock` is routed out by `partition_fx_shocks` and applied at the FX conversion seam instead, because the plan-world FX path it restates does not live in `PlanFrames`. DB-free, with its own purity guard extending the ADR-0013 idiom; no overlay ever writes book rows. | ADR-0104, ADR-0105 |
| `planning_desk/` | Scenario-input parsing (`scenario_inputs.py`) and deltas-first scenario-result assembly (`scenario_results.py`) for the Planning Desk's Scenario Analysis section — over the overlay contract and the existing engines, never a variant of them. | ADR-0104 |
| `portfolio_analysis/` | Portfolio analysis surface (efficient frontier plus constraints). Converts NAV and cashflow series into the tenant's functional currency at the ADR-0099 §4 boundary (`build_portfolio_fx_converter`) before return derivation, so the frontier is optimised on functional-currency returns and the current-portfolio weights sum in one unit. | ADR-0045, ADR-0102 |
| `portfolio_review/` | Six-tile Portfolio Review orchestrator (portfolio aggregate + per-investment tiles). | ADR-0026 |
| `provider_channel/` | The provider-channel contract (ADR-0129 Stage A): the message and confirmation schemas, the signed provider-directory format and its signature gate, the publishing-key ring, the seam that turns a confirmation into proposed booking fields, and the sealed-box export. No network, disk or state — it only decides whether a document may be believed. | ADR-0129 |
| `provider_directory/` | Arms the directory: fetches the signed publication over HTTPS, keeps it under `DATA_DIR` with a provenance sidecar, and re-verifies the local copy through `provider_channel` on every read. Driven by the `directory-refresh` and `directory-status` commands. | ADR-0129 |
| `reading_desk/` | The Reading Desk's writer and what a reading yields to a case: `compose.py` turns a finished Report Scraper run into readings without a database (findings, reading note, search text, the proposed assignment); `writer.py` holds the short per-file transactions into `document_readings` and the dedup lookup, and writes when the extraction returns, not when the result reaches the client; `keep.py` builds a quote's `reading_excerpt` payload and a finding's Figures row. FastAPI-free: the route layer calls it. | ADR-0139 §5, ADR-0141 |
| `reporting/` | The DataStore-bound reporting engine — data providers, matplotlib chart builders and the `ReportEngine` orchestrator — used by the Portfolio Review module shell. The web Portfolio Review shares only its calculations (`data_providers/_calculations.py`). Its removal or relocation is roadmap #035; PDF export is #001. | ADR-0020 (Proposed), ADR-0026 |
| `saa/` | Strategic Asset Allocation: service, validation, seed installer. | ADR-0042, ADR-0054 |
| `scheduler/` | The one tick implementation (`tick_runner.py`): due read, advisory-lock claim, per-tenant credential resolution, beat or refresh, the waiting cases' wake step (ADR-0138 §4), schedule advance and failure isolation — shared by the built-in scheduler in `web/` and the CLI ticks. | ADR-0117 |
| `scraper/` | Report Scraper backend, the extraction behind the Reading Desk — capabilities catalogue, the document-type profiles (`profiles.py` over the YAML files in `config/scraper_profiles/`), message builder, JSON parser, the bank-detail filter, models, service. The extraction call is sent once per file, without an automatic retry. Pure-Python; decoupled from any presentation framework and from the database. | ADR-0027, ADR-0053, ADR-0139 §3, §4 |
| `statistics/` | Statistics surface (KPI strip + correlation matrix + collapsible detail tables). Converts each NAV series into the tenant's functional currency at the ADR-0099 §4 boundary (`build_portfolio_fx_converter`) before `compute_total_return_series`, so volatility and the correlation matrix are measured on functional-currency returns (FX effect included). | ADR-0045, ADR-0102 |
| `super_admin/` | `services/super_admin/operations.py` — shared platform-operations layer behind the `/super-admin/*` routes and the CLI super-admin subcommands (one implementation, two consumers; audit-in-transaction). | ADR-0064 |
| `telegram_pairing.py` | The in-process pairing-code store that binds a Telegram chat to a user (`/pair <code>`). The one module both `web/` and `bot/` import, which is why it lives here rather than in either surface. | ADR-0112 §5 |
| `tenant_resolution/` | `SubdomainTenantResolver` (production, audit-engine `tenants.subdomain` lookup) and `ExplicitHostHeaderResolver` (tests). Maps a request `Host` header to a tenant id. | ADR-0063 |
| `tenant_users/` | Tenant-scoped user management — what a tenant owner does to their own users: create, deactivate, reactivate, reset a password, change a role — inside the caller's `tenant_context`, audited by the `users` audit trigger. Served at `/admin#users`. | ADR-0121 |
| `transactions/` | The trade-ticket workflow: `TicketService` composes, validates and advances tickets through their lifecycle; `emission.py` writes a booking's ledger, cashflow and NAV rows and enumerates them as effects; `impact.py` maps a ticket to a scenario overlay for the pre-trade impact panel. | ADR-0128, ADR-0130 |
| `voice/` | Channel-agnostic speech-to-text / text-to-speech service for Shirley behind two ports, `SpeechToText` and `TextToSpeech`, with one adapter per half: the OpenAI-wire adapter (`openai_compatible` — any local engine or vendor on that wire, keyless; and the legacy `openai` declaration with OpenAI's defaults until its 2027 shutdown) and a native ElevenLabs adapter over `httpx`. Adapters declare key requirement and defaults in code; one pure assembly (`assemble_stt` / `assemble_tts`) turns the raw per-request values into inactive / active / misconfigured, with no provider default. Turn-based STT pre-processor and post-completion TTS, strict no-silent-fallback discipline; Telegram replies are Ogg-checked and, if needed, transcoded to Ogg/Opus with the optional host `ffmpeg` over pipes. The package imports only the standard library, `openai` and `httpx`. | ADR-0076, ADR-0118, ADR-0136 |
| `voice_call/` | The voice call: a vendor-hosted conversation layer for Shirley. The `CallProvider` port with the ElevenLabs provider as its v1 implementation; the agent definition kept in the repository — the call prompt composed from Shirley's Soul, the call addendum and the capability block — and hashed into the agent's name, so that a changed definition is detected at the vendor; the pure `assemble_call`, which turns a tenant's configuration into inactive, active or a typed configuration error; the tool allowlist of the `ask_shirley` turn; the rewrite of a written answer for the ear (`speakable.py`); and the job records the browser polls (`jobs.py`). The package imports only the standard library and `httpx`. | ADR-0137 |
| `watch_desk/` | The Watch Desk's impure half, between the `b033` repositories and the pure judgement layers. `calibration.py` is the sanctioned calibration write path (composes a desired configuration over the code defaults, validates it whole through the `FloorConfig` constructor **and** the pinned invariants, reduces it to deviations, persists) plus `effective_floor_config`. `overlay.py` is the single per-tenant resolution — effective `FloorConfig` ⊕ tenant WARN default ⊕ per-subject overlays ⊕ effective signal watchpoints — that **both** the beat and the monitor route consume, so a finding's classification and the row the operator reads cannot disagree about the threshold they were measured against; a stored revision that no longer composes fails the tenant's beat loudly rather than degrading to the defaults. `signal_observation.py` is the same promise one layer down, applied to data access: one batched fetch per signal family, then the family's pure producer, **read-only** and shared by the beat and the monitor — so a monitor row is literally the number the next beat will classify rather than a recomputation that agrees today. `seeding.py` is the idempotent default-watchpoint installer and the single home of the default display names and subject-key spellings the add flows reuse. Not to be confused with `services/overlay/` — that is the ADR-0104 scenario-transformation contract, an unrelated sense of the word. | ADR-0116 |
| `web_research/` | Allowlisted, RSS-based news research behind the Web Research AI tool. Includes the Fetcher LLM that wraps untrusted external content in `<external_content trust="untrusted">…</external_content>` before it reaches Shirley. | ADR-0023, ADR-0024 |
| Root helper modules | `ai_models.py` (the AI layer's conversation and attachment models), `ai_usage.py` (what a model call consumed: the endpoint's report, or an estimate marked as one, ADR-0152 §5.3), `llm_defaults.py` (the one built-in default model, ADR-0145), `money_format.py` (the currency prefix rule, ADR-0101 §3), `openrouter_catalog.py` (the live model list for Providers & Credentials), `password_hashing.py` (the Argon2id parameters), `schema_revision.py` (the start-up schema check: the shipped migration head against the database's revision), `tenant_defaults.py` (the per-tenant default catalogues and schedules, shared by `bootstrap` and tenant creation, ADR-0077), `turn_gate.py` and `turn_state.py` (the gate that admits Shirley's turns and each turn's own state, ADR-0144 — see "AI service architecture"), `user_validation.py` (shared email and role checks, ADR-0121 §2), `vision_capabilities.py` (whether the configured model accepts images, ADR-0075), `workbook_import.py` (the Excel workbook import as one seam, shared by the web upload and `import-existing-portfolio`). | — |

`services/analytics/` is **not** a new top-level Area in the canonical glossary sense — it is a sub-module tree under `services/`, accessible from `modules/` and `web/` via normal imports. The former top-level `analytics/` package was folded into it by ADR-0094, fulfilling the fold planned in ADR-0045.

### `modules/`

The module layer. Organised into the nine Areas that mirror a portfolio management company's operational structure (Watch Desk added as the sixth Area by ADR-0089, Planning Desk as the seventh by ADR-0104 §6, Cases as the eighth by ADR-0107, Transactions as the ninth by ADR-0128 §7). Each module is a `BaseModule` subclass registered via `@registry.register`.

| Area | Directory | Modules (current) |
|---|---|---|
| Front Office | `modules/front_office/` | `overview`, `data_import` |
| Watch Desk | `modules/watch_desk/` | `briefing`, `journal`, `calibration` |
| Cases | `modules/cases/` | `working_file` |
| Transactions | `modules/transactions/` | `new`, `blotter`, `history` |
| Planning Desk | `modules/planning_desk/` | `cash_flow_planning`, `scenario_analysis` |
| Back Office | `modules/back_office/` | `saa`, `benchmarks_attribution`, `limits` |
| Admin | — | none; every Admin section is a web route over `services/` |
| Investor Communication | `modules/investor_communication/` | `portfolio_review` |
| Assistants | `modules/assistants/` | `shirley`, `report_scraper` |

A module's public interface is its `run()` method plus any typed public methods it declares. Internal helpers and private state are implementation details.

Most modules are thin registry shells: they exist so the module appears in the registry under its Area, while the logic lives in the corresponding service under `services/`. In the web variant the module classes are not on the request path at all — every view is served by its route over `services/`. Examples: `modules/assistants/report_scraper.py` over `services/scraper/` (ADR-0027); `modules/investor_communication/portfolio_review.py` over `services/reporting/` (ADR-0026); `modules/back_office/saa.py` over `services/saa/` (ADR-0054). Keeping the logic in `services/` is what lets the web routes, Shirley's tools and the Telegram bot share it.

### `cli/`

The operator CLI — `portfoliflow ...` — for deployment and maintenance tasks the running application is not responsible for (ADR-0040). Subcommands:

| Command | Purpose |
|---|---|
| `portfoliflow bootstrap` | Idempotent sentinel-tenant + sentinel-user initialisation. Installs seed data (SAA seeds, unclassified + default asset classes, unclassified sector, default regions, market-data system actor + disabled schedule). |
| `portfoliflow set-password` | Rotate the password of an existing user. Invalidates active sessions on rotation (OWASP guidance). |
| `portfoliflow reset-dev --confirm` | Destructive, dev-only: truncate every domain table, re-bootstrap the sentinel and re-run the full bootstrap seed pipeline (seed parity with `bootstrap`). Schema state (`alembic_version`) is preserved. |
| `portfoliflow status` | Non-destructive diagnostic snapshot: schema head, sentinel state, user count, AI configuration. |
| `portfoliflow create-tenant` | Provision a new tenant with its owner and the per-tenant default seed; one implementation shared with the super-admin route (ADR-0064 §3, ADR-0077). |
| `portfoliflow import-existing-portfolio` | Import a portfolio workbook into an existing tenant as its owner; the same import as the web *Upload and Import* action (`services/workbook_import.py`), then the default watchpoint seed. |
| `portfoliflow create-super-admin` | Create a platform super-admin (ADR-0064 §3). |
| `portfoliflow create-user` | Create a user in a given tenant through the same validation and audit path as the web admin surface (ADR-0064 §3). |
| `portfoliflow create-platform-role` | Create the platform database role `portfoliflow_platform` on a database that already exists, or align it and set its password again (ADR-0143). |
| `portfoliflow inspect-tenant` | Read-only emergency diagnostic of one tenant's data; a mandatory `--reason`, audited on the platform and the tenant side (ADR-0064 §3). |
| `portfoliflow irene-tick` | Tenant-blind Irene heartbeat: beat every tenant whose `irene_schedule` is due. One of two tick sources (ADR-0086, ADR-0117). |
| `portfoliflow market-data-tick` | Tenant-blind live-import tick: refresh every tenant whose `market_data_schedule` is due, mirroring the Irene tick 1:1 (ADR-0093). No AI dependency; `--tenant` / `--provider` test-seam flags. One of two tick sources (ADR-0117). |
| `portfoliflow seed-watchpoints` | Re-run the default watchpoint seed once a first import has made the currency pairs and instruments of the `fx` and `price` defaults derivable (ADR-0116 §8). |
| `portfoliflow vault-generate-key` | Emit a fresh Fernet key for the credential vault (ADR-0112 §2). |
| `portfoliflow vault-rotate-key` | Re-encrypt every secret scoped setting from the old key to the new one in a single transaction (ADR-0112 §2). |
| `portfoliflow directory-refresh` | Fetch the signed provider directory and keep it only if it verifies and is better than the local copy (ADR-0129). |
| `portfoliflow directory-status` | Re-verify the local directory copy and report its provenance (ADR-0129). |

Flags, exit codes and operating procedures are in `docs/operator-handbook.md`.

The CLI and Alembic connect to Postgres as the superuser (`DATABASE_URL_SUPERUSER`); the web process, the bot and the services read that variable only through the one fallback of ADR-0143 clause 2, which `tests/regression/test_superuser_url_readers.py` pins. The two periodic ticks have two interchangeable sources (ADR-0117): by default the built-in scheduler in the web process (`web/tick_scheduler.py`) runs both on a fixed interval; with `TICK_SCHEDULER_ENABLED=false`, the one-shot `irene-tick` and `market-data-tick` commands, driven by systemd timers or cron, take over. Both sources run the same tick (`services/scheduler/tick_runner.py`); per-tenant cadence lives in the database, and each tick claims a tenant with a domain-separated `pg_advisory_lock`, so overlapping sources never double-run a tenant.

### `db/`

The database schema and infrastructure: `init/` for container-init SQL (creates the `portfoliflow_app` role on the first Postgres start), `migrations/` for Alembic versions (the first five revisions predate the `bNNN` names; `alembic heads` names the current head), `alembic.ini`, `postgresql.conf`, and `README.md`. The `init/` SQL is run by the Postgres container entry point on the first start against an empty data volume and never re-runs, so re-triggering it means discarding the volume — `scripts/db-reset.sh`; see `db/README.md`. Migrations are the only path that changes schema; ORM-side `Base.metadata.create_all` is never used in this project. Every revision ships a working `downgrade()` (`db/README.md`).

### `web/`

The FastAPI + Jinja2 + HTMX presentation layer (ADR-0037). Server-side rendering by default; HTMX swaps for incremental interactivity. No SPA framework, no client-side state container, no build pipeline beyond the theme generator.

| Subdirectory / file | Responsibility |
|---|---|
| `main.py` | App factory + the `portfoliflow-web` runner. Manages two engines: `app.state.engine` bound to `DATABASE_URL` (unprivileged) for tenant-scoped request handling, and the privileged `app.state.audit_engine` bound to the role `portfoliflow_platform` through `DATABASE_URL_PLATFORM` (RLS bypass and nothing else), and to the superuser only as a fallback when that variable is unset (ADR-0143 clause 2); its seven sanctioned consumers are enumerated in the module docstring (ADR-0143 clause 3 names six, ADR-0152 §8.5 the seventh, the agents' start-up walk). Its lifespan starts the Telegram bot, the built-in tick scheduler (ADR-0117) and the agents' runner (ADR-0152). It configures no AI client: model and credentials are resolved per call (ADR-0112). |
| `auth.py`, `permissions.py`, `settings.py` | Session-cookie auth, role-based authorisation dependencies, web settings. |
| `shell.py` | The static Area and Section catalogue (`_AREAS`, `_SECTIONS_BY_AREA`, ADR-0134 §4) and the sidebar and status-bar context every render needs. |
| `tick_scheduler.py` | The built-in in-process tick source (ADR-0117). |
| `agent_runner.py` | The start and the end of the agents' runner (ADR-0152 §8.5, §8.6): it builds the runner, walks the tenants once before the first request is served, and ends the runner at the shutdown. The runner is `app.state.agent_runner`, or `None` where a database URL is missing or it could not be built. |
| `brief_stash.py`, `case_keep.py` | The session's active brief (`ActiveBrief(kind, id, thread_id)` — which case and thread Shirley is docked on and Keep writes to) and the Keep helpers: target resolution and picker options, `keep_artifact`, the undo of a keep and of a `case_add` write (ADR-0138 §8, §9). Three surfaces keep through it: the chat, the Planning Desk and the Reading Desk (ADR-0141). |
| `errors.py`, `htmx_poll.py`, `icons.py` | Route-level exception masking, the shared HTMX post-enqueue poll helpers (ADR-0120), the vendored inline SVG icons. |
| `routes/` | One module per area / section: `areas`, `benchmarks_attribution`, `cases`, `charts`, `chat`, `cmd_search`, `data_import`, `health`, `investments`, `limits`, `login`, `market_data`, `overview`, `planning_desk`, `portfolio_analysis`, `portfolio_review`, `provider_credentials`, `reading_desk`, `saa_section`, `scraper`, `shell`, `statistics`, `super_admin`, `tenant_users`, `transactions`, `watch_desk`. |
| `templates/` | Jinja2 templates. `base.html` is the shell; `areas/<area>.html` are the Area views and `areas/_section.html` the frame of one Section view; `_partials/areas/_<area>_body.html` are the Area body partials, one include per Section; `_partials/*_section*.html` are the Section bodies, lazy-loaded once visible; `investments/` and `super_admin/` are stand-alone pages; a case renders inside the shell as its Section's sub-surface (ADR-0138 §12). |
| `static/css/` | One `theme.css` (generated from `config/*.json`, including the `--ui-*` tokens) plus `base.css`, `layout.css`, the shared `components/pf_components.css` and one component file per surface in `components/`. |
| `static/js/` | Vanilla JS, no bundler: `shell.js` (one Section per view — shows the Section the fragment names), `shirley.js` (Shirley's closed, docked and stage states around one chat instance), `chat.js`, `chart_snapshot.js` and per-surface scripts. |

An Area is a route (e.g. `/front-office`); a Section is one view within it, selected by the URL fragment (e.g. `/front-office#charts`). An Area shows exactly one Section at a time, and a Section that is not shown is not loaded: `shell.js` hides the others, and their `intersect once` lazy loaders never fire (ADR-0134 §4, superseding the long-scroll Section of ADR-0058). `_SECTIONS_BY_AREA` defines each Area's Sections, their order, the landing Section and the role gate; `docs/ux/ui-standards.md` holds the normative UI detail. Shirley is an element of the shell rather than a Section — closed, docked beside the work area, or on a stage over it, in every view; the Assistants Area opens on her stage (a case's "Consult Shirley" arrives docked), and showing any other view leaves the stage. SAA was consolidated from standalone pages into a section under `/back-office#saa` (ADR-0054). The Providers & Credentials surface — the write path for scoped settings and credentials — is under `/admin#providers-credentials` (ADR-0112 §6); it replaced the ADR-0052 AI Settings section, which mutated the running `AIServiceCore` singleton and persisted nothing.

CSRF is session-bound and embedded in `base.html` as a meta tag for fetch-based mutating requests; form-based POSTs continue to embed the token as a hidden input. The Reading Desk carries it once, as an `hx-headers` attribute on the Section root (`reading_desk_frame.html`), so no form inside the Section embeds one; its write routes — assign, remove, Keep and its Undo, the retention run — live in `web/routes/reading_desk.py`, eleven routes with the Library's reads, four of them Keep's, while the run routes and the Section frame stay in `web/routes/scraper.py`.

### `bot/`

The Telegram bot — a non-GUI consumer of `AIServiceCore.stream_response` (ADR-0030). Runs in a daemon thread on its own asyncio event loop inside the same PortfoliFLOW process. May import from `core/` and `services/` only; never from `modules/`. The Qt-free invariant is enforced by `tests/bot/test_telegram_bot.py::test_no_qt_import`. aiogram is an optional dependency under the `bot` extra in `pyproject.toml`.

Since ADR-0112 §5 that one thread is **multiplexed**: `bot/token_discovery.py` scans every tenant's stored `telegram.bot_token` at start (a cross-tenant read on an engine of its own built from the privileged engine's URL, the fourth of that engine's seven sanctioned consumers), and each discovered token gets its own `Bot`, `Dispatcher` and supervised polling task on the shared loop. One dispatcher's dead token never touches the others. Authorisation is a **pairing** binding, not a whitelist: a user-scope `telegram.chat_id` row written by `/pair <code>`, redeemed against the in-process store `services/telegram_pairing.py` (the one module both `web/` and `bot/` import, which is why it lives in `services/`). A paired turn resolves its LLM *as that user*. Because each bot polls via `getUpdates` — one consumer per token — the single-uvicorn-worker constraint is now load-bearing for N bots; see `docs/deploy/telegram-multi-bot.md`.

The bot constructs its own `AIServiceCore` instance, distinct from the web surface's. The ToolRegistry and the turn gate (`services/turn_gate.py`, ADR-0144) are one per process and shared by both cores, so a tool has the same trust class on both surfaces, and a paired user's Telegram turn and web turn run one after the other.

---

## Multi-tenancy and row-level security

Every domain table has a `tenant_id` column (ADR-0034, ADR-0035). RLS policies on each table read `current_setting('app.tenant_id')` and filter rows accordingly. The request lifecycle is:

1. The session cookie identifies the user; the user's `tenant_id` is looked up.
2. A FastAPI dependency opens a connection on the unprivileged engine and runs `SELECT set_config('app.tenant_id', :tid, true)` as the first statement in the transaction.
3. Every subsequent query in that transaction sees only rows belonging to that tenant — RLS does the filtering, application code does not need to add `WHERE tenant_id = ?` predicates.
4. The repository layer (`core/repositories/`) wraps the engine and exposes domain-typed read/write methods. A pytest regression suite (`tests/regression/test_rls_schema_invariants.py`, `tests/repositories/test_*_audit_and_isolation.py`) verifies that every table has an active RLS policy and that a query under a different `tenant_id` returns zero rows from another tenant.

The bootstrap CLI (ADR-0040) creates the Primary Tenant + its owner and the System Tenant + super-admin idempotently. Further tenants are provisioned at runtime by `portfoliflow create-tenant` (and the equivalent super-admin route), which installs the same per-tenant default seed as bootstrap — the `unclassified` asset class, the Phase-7 default asset-class catalogue, the `unclassified` sector, the default regions, the SAA seeds, and the market-data system actor + a disabled `market_data_schedule` row (ADR-0093) — so every tenant is import-ready on creation (ADR-0077). Because that seed installer runs on a privileged, RLS-bypassing connection (the superuser from the CLI; from the route the platform role `portfoliflow_platform`, or the superuser as its fallback — ADR-0143), `tenant_context` (`core/repositories/_session.py`) switches the transaction to the unprivileged application role after setting `app.tenant_id`, making RLS enforcement true-by-construction regardless of the connecting role (ADR-0078). Subdomain tenant routing and the `owner/member/auditor` role model shipped with ADR-0063 (migration `b012`), and the CLI-driven super-admin platform-operations surface shipped with ADR-0064 (migrations `b013`/`b014`). Tenant owners manage their own users at `/admin#users` (ADR-0121). Role-bound tool trust — the per-role overlay ADR-0022 names as a follow-up — is not built (roadmap #018): one write-class tool is registered, `case_add` (ADR-0138 §10), additive and scoped to a case's working file.

The auth backend's `login_audit` writes are the first of seven sanctioned exceptions to "request handlers use the unprivileged engine"; the `web/main.py` module docstring enumerates them (ADR-0143 clause 3, and ADR-0152 §8.5 for the seventh). The audit table sits outside the RLS-filtered surface so it can record failed logins (including for non-existent users); writes go through the privileged engine `app.state.audit_engine`, bound to `portfoliflow_platform` (`DATABASE_URL_PLATFORM`) or, as a fallback, to the superuser. The asymmetry is documented in `services/auth/local_password.py`.

---

## Data flow: an end-to-end example

A typical web request — *"render the Portfolio Review view at `/investor-communication#portfolio-review` for the signed-in user"* — exercises every layer. The flow:

```
Browser
  │
  │ GET /api/portfolio-review/section   (the view's lazy loader)
  ▼
web/routes/portfolio_review.py
  │ require_session → user and tenant (web/auth.py)
  │ tenant_context on app.state.engine: SET app.tenant_id = <tid>
  ▼
services/portfolio_review/portfolio_review_service.py
  │ Reads through core/repositories/ (investments, NAVs, cashflows,
  │ region and sector weights, FX rates); converts into the tenant's
  │ functional currency at the ADR-0099 §4 boundary (services/fx/)
  │ Calls services/analytics/ (portfolio_aggregation, investment_returns)
  ▼
services/chart_specs/portfolio_review_*
  │ Produces Plotly chart specs from the aggregated data
  ▼
web/templates/_partials/portfolio_review_section.html
  │ Renders the tiles as HTML, embeds the Plotly JSON inline
  ▼
Browser  (HTMX swaps the Section body into the view)
```

Every layer in this chain is independently testable. The repositories are testable against the live Postgres container with a per-tenant fixture. The service layer is testable against in-memory DTOs. The analytics is testable with synthetic numpy/pandas inputs and pinned to tight numerical tolerances. The chart-spec generators are testable with golden-JSON snapshots. The route is testable with `httpx.AsyncClient` against the FastAPI app.

This is what "dual-consumption-ready" means in practice: the same `services/` code serves the web view, Shirley's tools and the Telegram bot, and would serve any further surface — a PDF exporter, for instance — without changes.

---

## The module lifecycle

A module goes through four stages.

**1. Specification.** Before any code is written, a module spec is filled in using `docs/module_spec_template.md`. The spec defines inputs, outputs, dependencies, public API, and the area it belongs to. The spec is the prompt basis for AI-assisted code generation.

**2. Scaffold.** The module file is created with the correct class structure, typed method signatures, and Google-style docstrings (ADR-0007), but no implementation. `run()` returns `{"status": "not_implemented"}`. The module is registered and appears in the area's `__init__.py`. At this point the module exists structurally, can be discovered by the registry, and is testable for its metadata.

**3. Implementation.** Business logic is added — usually by delegating to a service under `services/` or to analytics under `services/analytics/`. Each method is implemented and tested independently. The module can be developed in isolation without running a surface.

**4. Surface integration.** If the module needs a view, the pieces land under `web/`: a router under `web/routes/` included in `web/main.py`, a `SectionMeta` in `_SECTIONS_BY_AREA`, one include in the Area body partial, the Section partials under `web/templates/_partials/`, and a component CSS file if the surface needs one. The route resolves session → tenant, calls the service layer, renders the template. This is the only step that touches the presentation layer.

Step 4 is *not* required — a module that is only consumed by AI tools (a `READ_INTERNAL` data lookup, for instance) needs no surface at all. The Tool Registry is its own seam.

Across all four stages, adding a module appends at known registration points and never restructures an existing file (ADR-0016; principle 3 above). If a diff needs more, it is changing an existing module, not adding one, and says so.

---

## AI-assisted development workflow

PortfoliFLOW is built by a single developer with AI assistance, with a human in the loop (ADR-0015). The working pattern:

- **Decide first.** A change of architectural weight is decided in an ADR before its code lands (see "Architecture review protocol" below).
- **One task, one prompt.** Work is cut into self-contained tasks, each handed to a coding agent as a written prompt that states the facts it relies on — paths, anchors, counts — and what is out of scope.
- **Verify first, stop on a mismatch.** The agent checks those facts against the tree before it writes, and stops with a report on any discrepancy (`AGENTS.md`, "Working protocol").
- **Human review and commit.** Agents use git read-only; the human reviews every diff, runs the suite and commits (Conventional Commits, ADR-0014).
- **Whole-repository context.** A Repomix snapshot of the repository is the shared context for design discussions and reviews.

`AGENTS.md` holds the binding rules for agents; `docs/roadmap.md` says what is worked on and in which order.

---

## AI service architecture

The AI substrate has three concentric layers.

**1. AIService core (`services/ai_service_core.py`, ADR-0038).** A Qt-free, asyncio-native streaming generator. `AIServiceCore.stream_response(conversation, …, llm=…)` yields typed `StreamEvent` records: `turn_waiting`, `chunk`, `tool_called`, `tool_completed`, `chart_artifact`, `case_write`, `call_usage`, `stream_finished`, `error` — `call_usage` only for a caller that asks for it, today an agent's work step. The core knows nothing about Qt, FastAPI, or aiogram. It stores no endpoint, credential, model or connection state: every call carries its own `ResolvedLLM` (ADR-0112 §4b, ADR-0142). It composes Shirley's system prompt from `prompts/Soul_Shirley.md`, the generated tool inventory and the two `Shirley_*_Context.md` files. The web surface shares one instance (`get_ai_service_core()`); the bot constructs its own (below).

**2. Adapters.** Two adapters wrap the core for the two surfaces:

- **`web/routes/chat.py` + SSE** — translates `StreamEvent` records into typed Server-Sent Events served at `/chat/stream/<turn_id>`. The HTMX shell swaps tokens in incrementally.
- **`bot/telegram_bot.py`** — translates `StreamEvent` records into Telegram messages, accumulating tokens until a sentence boundary, posting chart artefacts as photos. Runs on the bot's own asyncio loop in a daemon thread, one dispatcher per tenant (ADR-0112 §5); handler state, including the conversation history, is keyed by `(tenant_id, chat_id)`, since one private chat id is the same for every tenant's bot.

**3. Tool Registry (`services/tool_registry.py`, ADR-0012).** The single seam for AI-callable tools. Every tool registers with an explicit trust class (`READ_INTERNAL` / `WRITE_INTERNAL` / `READ_EXTERNAL_UNTRUSTED` / `EXTERNAL_EFFECT`, ADR-0022). The trust class drives per-turn gating: once a `READ_EXTERNAL_UNTRUSTED` tool has fired in a turn, `WRITE_INTERNAL` and `EXTERNAL_EFFECT` tools are locked for the rest of that turn. Content from untrusted tools must pass through the Fetcher LLM and be wrapped in `<external_content trust="untrusted">…</external_content>` before reaching Shirley's conversation. Twenty-three tools are registered since ADR-0139 (ADR-0138 counted twenty; ADR-0137 §3 sixteen, all reads): eighteen `READ_INTERNAL`, four `READ_EXTERNAL_UNTRUSTED` and one `WRITE_INTERNAL`, `case_add` — the class's first member, additive and scoped to a case's working file, with the turn lock exercised on the real tool. The four untrusted reads are `web_research` and the Reading Desk's `list_readings`, `get_reading` and `search_readings` (ADR-0139 §8): these three make no Fetcher call of their own — a stored reading was composed from what the Report Scraper's one-shot extraction returned — and the registry wraps what they return as untrusted, because storing a GP's text does not change where it came from. Any of the four, a listing of readings included, locks `case_add` for the rest of the turn. The voice call's allowlist still equals the registered set (D-CS-M-17): a call may read the readings and add to a case, and says so.

**Tool execution context (ADR-0047).** When the web variant invokes a tool, it passes a tenant-scoped `ToolExecutionContext` carrying `tenant_id`, the database URL and, where a person is bound to the turn, `user_id`. It carries the URL, not the engine: a tool runs its database work on an event loop of its own and builds a short-lived engine there (ADR-0047 as amended). The tool implementation under `services/tools/` reads the context from the turn's state, which is bound through a contextvar only while the tool runs (ADR-0144 §5), and opens a connection that sets `app.tenant_id` before any query — so analytics tools see exactly what the requesting user sees on screen. The Telegram handler builds the same context for the paired user's tenant (ADR-0112 §5).

**Turn gate (`services/turn_gate.py`, ADR-0144).** Every Shirley turn is admitted by one in-process gate before it runs. Turns of one person — the session's user on the web, the paired user or, on the whitelist path, the chat in Telegram — run one after the other; turns of different people run at the same time, up to a ceiling for the whole process (`AI_TURN_CONCURRENCY_LIMIT`, 1–16, default 4; 1 restores serial turns). A waiting turn holds no thread and says why it waits: the chat shows a status line, the call panel a busy line. Each turn keeps its gating state, tool context and data cache in its own turn state (`services/turn_state.py`), bound only while one of its tools runs, so concurrent turns cannot see each other's tenant, data handles or locked classes. The gate is one process's memory, like the chat histories (ADR-0050), so the deployment runs a single worker. It replaces the module-level lock of ADR-0031, which serialised every turn of the process. Since ADR-0152 a turn's key names a person or one of that person's jobs: the work steps of an agent's job run under the job's key, so they neither wait for their owner's live turn nor hold it up, and they count under the same ceiling. How many jobs may run at once is bounded for the machine (`AGENT_CONCURRENCY_LIMIT`, 0 to the ceiling minus one, unset = the ceiling minus one) and per tenant (`AGENT_JOBS_PER_TENANT`, default 3); the limits of a person and of one job are constants in `services/agents/limits.py`. A job takes a place in the gate for one work step and gives it back after it.

**Agents (`services/agents/`, ADR-0152).** A job is one ask on one case, worked on in the background, with a proposal package as its result; no gesture starts one yet. The runner of the web process (`runner.py`, `app.state.agent_runner`) files a start, or refuses it with its text, and holds in memory which jobs run and which wait. A job passes four stages (`job.py`), each on record as it starts and as it ends: **plan**, one call that reads the ask and the working file and settles the work steps and the press queries; **press**, where the runner itself runs those queries through `services/web_research/`; the **work steps**, one `stream_response` turn each under the job's key, offered read tools only; and **compose**, one call that turns the notes into the package. The package lands on the case and waits there for a person, item by item. Two channels lead out of the instance and no third: the model calls, and the feed and article requests of the press, which carry no text a model chose. A job that reaches its time limit or its token budget composes with what it has. One that is stopped, fails or is interrupted leaves its record, a package closed without items and a `job_ended` line. The queue is one process's memory, like the gate: at a restart the start-up walk (`restart.py`, `web/agent_runner.py`) ends what was running as interrupted and puts the queued jobs back, before the first request is served.

The rules that follow from this design — LLM access only through the core, every tool through the registry with a trust class, untrusted content only through the Fetcher LLM, the lock after an untrusted fetch — are binding in `AGENTS.md`, "AI rules".

---

## Domain schema

The Postgres schema is built migration by migration; `alembic heads` names the current head. The high-level shape:

**Identity and tenancy.** `tenants`, `users`, `sessions`, `login_audit`. The `users` table carries `password_hash` (argon2), `is_active`, `roles` (one or more of `owner`, `member`, `auditor` — ADR-0063 §2) and `is_super_admin`. Sessions are server-side; the session cookie is the only client-side state. The `sessions` table holds the SHA-256 of the session token, never the token (ADR-0150).

**Audit substrate (ADR-0019).** Domain tables carry `created_by`, `created_at`, `modified_by`, `modified_at`, `source`, populated by a trigger on insert and update from the `app.tenant_id` and `app.user_id` GUCs set per request. The append-style Irene and Cases tables deliberately install no audit triggers (the `b019` idiom).

**Reference data.**
- `countries` (ISO 3166-1 alpha-2; global, not per-tenant; carries `region_default`). The `XX` sentinel marks unallocated country splits.
- `sectors` (per-tenant; `(tenant_id, code)` UNIQUE; each tenant gets an `unclassified` sentinel at bootstrap).
- `regions` + `region_country_memberships` (M1 Strict-Partition; pre-seeded with 12 regions at bootstrap, per ADR-0046).
- `asset_classes` (per-tenant; each tenant gets an `unclassified` fallback at bootstrap, per ADR-0043).

**Investment domain (ADR-0043).** `investments` is the aggregate root, keyed by `(tenant_id, name)`. It carries `investment_type` (one of eight canonical values: `private_equity`, `private_debt`, `real_estate`, `infra_equity`, `listed_equity`, `listed_bonds`, `cash`, `other` — `'cash'` added by ADR-0100 §1, migration `b027`) and a 1:1 link to an `AssetClass`. Three child tables hang off it:

- `investment_navs` — per `(investment_id, as_of_date, nav_kind)` with `nav_kind ∈ {'plan', 'actual'}`. Plan and actual coexist; neither overwrites the other.
- `investment_cashflows` — per `(investment_id, ts, flow_kind, flow_type)`; **no UNIQUE constraint**, because multiple capital calls or fees can share a day. `flow_type ∈ {'capital_call', 'distribution', 'fee', 'carry', 'dividend', 'coupon', 'other', 'investor_flow'}` (`'investor_flow'` added by ADR-0103 §5, migration `b028`).
- Three composition-weight tables — `investment_country_weights`, `investment_sector_weights`, `investment_region_weights`. Each is a per-investment percentage allocation; **weights for one investment do not have to sum to 100** — partial allocation is valid. These were **historised to time-series** by ADR-0080 (migration `b017`): each row now carries an `as_of_date` and a `basis` (`'reported'` | `'computed'`) discriminator in its natural key, so composition snapshots accumulate over time instead of overwriting the prior generation. The non-summation rule holds per snapshot; the pure aggregation layer stays indifferent to historisation, and the repository resolves "which snapshot is current".

**Region model (M1 Strict-Partition, ADR-0046).** Region weights live in `investment_region_weights`. Country weights in `investment_country_weights` remain reserved for ISO-granular sources (e.g. the GP report scraper). Excel imports populate region weights strictly: unknown region labels are hard import errors, not soft fallbacks.

**Liquid-asset archetypes (ADR-0079, migrations `b016`–`b018`).** The per-investment data layer for the liquid archetypes (fixed income, listed equity) landed in June 2026. Migration `b016` added three tenant-scoped **time-series** tables for the Fixed-Income archetype — `investment_bond_analytics` (`ytm`, `eff_duration`, `oas`, `convexity` per `(investment_id, as_of_date)`), `investment_rating_weight` (credit-rating distribution over eight canonical buckets), and `investment_maturity_weight` (maturity ladder over six canonical buckets) — each keyed on `as_of_date` and carrying the same `basis` (`'reported'` | `'computed'`) discriminator, plus an additive `investment_navs.basis` column (NULL ⇒ treated as `'reported'`, no backfill). No total-return column is persisted: the archetype total-return series is derived on read (ADR-0079 §3), keeping the analytics layer pure (ADR-0013). Migration `b017` historised the composition-weight tables to this same pattern (ADR-0080, above), and migration `b018` corrected the AnlV category catalogue to the statute (ADR-0083, see the Phase 7 block below). The archetype-aware analytics, the Excel import-format extension and sample data, and the Front-Office universe-chart triplet are covered by ADR-0081 and ADR-0082 respectively — see those ADRs rather than reproducing the detail here.

**Irene persistence (ADR-0085; migration `b019`).** Three tenant-scoped tables for the Watch Desk heartbeat, landed July 2026: `irene_watch_state` — the typed world state, upserted once per beat per subject, with the `acknowledged_*` pair the delta logic diffs against (ADR-0086); `irene_finding` — the append-only findings and journal, carrying the `surface_finding` payload (ADR-0088); and `irene_schedule` — the per-tenant cadence and due cursor the tick reads.

**Live data import (ADR-0090 – ADR-0093; migrations `b020`–`b023`).** `investment_identifiers` makes an investment addressable by external providers — one row per `(investment, scheme, value)` over ISIN, ticker, FIGI, CUSIP and internal schemes — in a child table, because most of a private-markets book carries no market identifier. `b021` added `ingest_origin` to the target tables — the field the Excel-precedence guard decides on, so a live write never overrides an Excel row (ADR-0092). `market_data_schedule` is the market-data analogue of `irene_schedule`, and `b023` added provider-native fund identifier schemes.

**Position model (ADR-0097, ADR-0098; migrations `b024`–`b025`).** A transaction-driven, unitised valuation path for listed instruments, landed July 2026. Migration `b024` added two tenant-scoped tables and one column. `position_transactions` is an append-style ledger of `txn_type ∈ {'opening', 'buy', 'sell', 'transfer'}` rows carrying `trade_date`, signed `units`, optional `price_per_unit` / `consideration`, and `ingest_origin`; a partial unique index admits at most one `opening` row per investment. `instrument_prices` is a per-unit price series keyed `(investment_id, as_of_date)` — distinct from `investment_navs`, which stores *position* values. `investments.valuation_mode ∈ {'reported', 'unitised'}` selects the write path per investment; the flip to `'unitised'` is a one-way operator act gated on the investment type and an anchoring `opening` transaction (ADR-0097 §6). **Holdings are never stored** — units held on a date are a pure derivation over the ledger (`services/investments/holdings.py`, ADR-0097 §4); the materialised computed-NAV rows are the persisted read product. Migration `b025` extended `investment_navs.ingest_origin` to `{'excel', 'live', 'manual', 'system'}`, where `'system'` marks a row written by the materialisation service — orthogonal to `basis` (`basis='computed'` says *how* the number was formed; `ingest_origin` says *who wrote it*), with book precedence `'excel'` > `'manual'` > `'system'`. Consumers of the NAV-series contract (analytics, charts, limits, Irene, reporting) are unchanged: computed NAVs arrive as ordinary `actual` rows. Synthetic unitisation of private-markets positions is specified in ADR-0097 §8 and deferred.

**Multi-currency (ADR-0099, ADR-0100, ADR-0101; migrations `b026`–`b027`).** The functional-currency model, landed July 2026. Migration `b026` added `tenants.functional_currency` (the portfolio's reporting currency, per tenant) and the tenant-scoped `fx_rates` table, whose rows are quoted against a **reference currency** — the base of the rate dataset, a property of the *data* rather than of the portfolio, and deliberately distinct from the functional currency even when the two coincide. `fx_rates` is RLS-protected through the standard `apply_tenant_rls(...)` policy like every other domain table. Rates are supplied by the Excel `FX rates` market-reference sheet in v1; a live FX-rate producer is roadmap #042. Migration `b027` added `'cash'` as the **eighth** `investment_type`, so a foreign-currency cash balance becomes a first-class `investments` row — an **explicit cash position** — converted, limit-checked and AnlV-classifiable through the machinery that already exists, rather than being folded into a residual that structurally cannot represent it (ADR-0100 §§1–2). Conversion happens at exactly **one boundary** (ADR-0099 §4): the data-assembly seam in front of the analytics layer, where `PortfolioReviewService` and `LimitsCoverageService` convert position-currency series into the functional currency via `services/fx/`. **ADR-0102 extended that boundary to the portfolio-analysis layer** — `PortfolioAnalysisService`, `StatisticsService`, and `BenchmarkComparisonService` now convert at the same seam, through the same `build_portfolio_fx_converter` idiom, so the frontier, the statistics KPIs, and the benchmark comparisons are measured in the functional currency (returns therefore include the FX effect, matching the FX-inclusive IRR/TVPI/DPI the review path already shipped) and no longer disagree with the Review header on a mixed-currency book. Decomposing that return into asset-performance and currency components is roadmap #045. Analytics therefore never sees a mixed-currency frame — it keeps the *stronger* single-currency contract it always had, and its ADR-0013 purity is untouched. A missing rate is a typed `MissingFxRateError`, never a silent 1:1; the affected section routes catch it and render an error partial with HTTP 200 (the ADR-0101 Overview / limits precedent). The ADR-0055 **cash residual** (`aum_total − Σ nav_functional`) was narrowed by ADR-0100 §3 to the functional-currency float and then **retired outright by ADR-0103 §2** (migration `b030` drops `portfolio_aum`): all cash — functional-currency included — is an explicit position, so AUM is defined uniformly as `Σ nav_functional(t)` over the whole book, with one shared formulation in `services/investments/aum.py` that the Overview hero, the coverage denominator and the `AUM`-sheet reconciliation control all resolve through. A denominator derived from the NAVs cannot go stale against them, which is what the residual's negative-suppression rule existed to paper over. On the surface, ADR-0101 adds a currency-exposure donut as the fourth Overview chart tile, an FX-cash card, and currency-aware money labels — all **conditionally rendered**, so a single-currency tenant's Overview is byte-for-byte what it was before the programme.

**Cases workflow (ADR-0107; migration `b031`).** The persistence layer for the eighth Area, landed July 2026. Three tenant-scoped tables land together: `cases` — a unit of decision work opened manually or from an Irene finding and closed exactly once with a mandatory `closing_note` (enforced in application code, not by a CHECK); `case_entries` — the append-only timeline, one row per situation, carrying a JSONB `payload` opaque to persistence that backs notes, decisions, and the three pin classes (documents, scenario snapshots, Shirley consultation excerpts); and `case_attachments` — in-database file bytes addressed only through their pin entry. All three carry a required `tenant_id` under the standard `apply_tenant_rls(...)` policy (ADR-0035); no audit triggers are installed (the `b019` idiom), and the `state` / `kind` / `actor` vocabularies are TEXT enforced in application code rather than SQL enums. The tables are wrapped by `case_repository` and `case_attachment_repository` in `core/repositories/`.

**Cases — the working file (ADR-0138; migration `b037`).** Over the `b031` tables the case gained a mutable layer in November 2026: `case_threads`, `case_kept`, `case_figures`, `case_conversations`, `case_points`, `case_decisions`, `case_investments` and `case_proposals`, each tenant-scoped under `apply_tenant_rls(...)` with `tenant_id` denormalised, plus `wait_until`, `owner_user_id`, `counterparty`, `due_on`, `framing` and `updated_at` on `cases`. `case_entries` is the record and keeps its append-only contract; it is written only by the milestone path in `CaseRepository` (`create`, `wait`, `lift_wait`, `hand_over`, `record_decision`, `close`), each of which writes the milestone and a `frozen` entry — the whole file as a snapshot, kept artefacts by reference with `payload_sha256`, generated documents by value — in one transaction, and by `add_system_line`. The generic `append_entry` is gone; legacy `note` / `pin` rows are read, never migrated. States are `open` · `waiting` · `closed`; the wake-up is a third step of the shared tick runner (`run_case_wake_tick` in `services/scheduler/tick_runner.py`, its tenants enumerated by `services/cases/wake.py`, lock domain `cases`), lifting on the first tick of `wait_until`'s day or when a system-line writer touches a waiting case's subject.

**Agents (ADR-0152; migration `b040`).** Two tenant-scoped tables under `apply_tenant_rls(...)`, landed December 2026. `agent_jobs` holds one row per job: its case, its package (`proposal_id`, unique), who asked and what, the state (`queued` · `running` · `landed` · `stopped` · `failed` · `interrupted`), the reason it waits or ended, the plan, the limits it was filed with, the usage and the times. `agent_job_steps` holds one row per stage and step: its kind, title and instruction, the tools called with their arguments, the note, the model, the usage and how it ended — never a tool's result. Neither table carries an audit trigger; they are the record themselves. `agent_job_repository` owns the state machine.

**Reading Desk (ADR-0139, ADR-0140, ADR-0141; migration `b038`).** Two tenant-scoped tables under `apply_tenant_rls(...)`, landed November 2026. `document_readings` holds one **reading** per document read — its identity (a per-tenant `reading_number`, file name, `sha256`, size, page count, read at, read by, `origin`), the head as read, the assignment (an investment or a manager name; a CHECK allows at most one) and three payload columns, `findings`, `note` and `search_text` — and never the document. Removal leaves a **tombstone**: the three payload columns are NULL, `removed_at` and `removed_by` are set, and either a `removal_reason` or a `purge_id` says why; a second CHECK enforces that shape. `reading_purges` holds one row per retention run. The audit images of `document_readings` are written by `audit_trigger_function_excluding`, which leaves the three payload columns out (ADR-0140), so `audit_log` does not undo a removal; `reading_purges` carries the generic trigger. The vocabularies (`origin`, `document_type`, `trust`) are TEXT held in `document_reading_repository`, so a new profile needs no migration. `origin` and `case_attachment_id` are written as constants: reading a case attachment (ADR-0139 §10) was dropped from v1 and is roadmap #084. Cases gained no table: `reading_excerpt` is the **seventh kept class** of `case_kept` (ADR-0141) — written only by the PM's Keep, its payload copied by value from the reading — and a kept finding is a `case_figures` row with the source `document`.

**Watchpoint registry and Watch Desk calibration (ADR-0116; migration `b033`).** Two tenant-scoped, **historised, audit-triggered** tables landed in August 2026, and with them the Watch Desk stopped being configured in code.

- `watchpoints` — what the desk observes and at which thresholds. A stable `watchpoint_id` with **immutable version rows** keyed `(tenant_id, watchpoint_id, effective_from)`, following the `limit_sets` pattern (ADR-0056): an edit inserts a new version, nothing is updated in place, and retirement is a version with `retired = true` so the identity and its history stay queryable and a past finding stays explainable. Seven families in one table, with **two shapes** enforced by per-family CHECKs. For the derived families (`saa`, `anlv`, `rss`) a watchpoint is a *sensitivity overlay only* — `muted`, `warn_threshold_pct`, `re_trigger_delta`, and for `rss` the mute alone — because the subject is enumerated from the effective limit sets or the curated tag vocabulary, and there is never a second edit point for a ceiling. For the four **defined** families (`price`, `fx`, `freshness`, `liquidity`) the watchpoint *defines* the subject and must carry its family's parameter columns. `freshness` and `liquidity` are **singletons**: at most one live identity per tenant, enforced in the repository, because their parameters apply to every investment or to the book as a whole.
- `floor_calibration` — the tenant's `FloorConfig` deviations, on the same versioned pattern. **An absent row means the code defaults**: nothing is seeded, so a later change to a platform default still reaches every tenant that never overrode it, and the editor always renders the *effective* value with a per-field default/customised marker. Composition (defaults ⊕ revision ⊕ per-subject overlays) re-runs the full `FloorConfig` validation on every read, so a historical row a later boundary edit would invalidate cannot silently produce an inverted configuration — and a revision that no longer composes fails the tenant's beat **loudly** rather than degrading to the defaults, because running a configuration nobody chose is worse than not running.

  Four **pinned invariants** are not tenant knobs under any framing, and the editor renders them locked with their rationale rather than merely refusing them on save: `fund_closure` floor = cap = 10 (a fixed level, not calibration — it has no column to be stored in); the `limit_breach` floor must sit inside the critical band, so a regulatory breach can never render below critical; and the caps on the RSS source and on `all_clear` stay at or below the informational boundary, so a standalone press cluster never outranks an internal finding and an all-clear is never itself urgent. Everything else — band cut points, the remaining floors and caps, the options gate, the WARN default, the per-family re-trigger deltas — is per-tenant calibration.

**The four signal families** (ADR-0116 §4) state their magnitude in **badness units** — a scalar where larger is always worse — so ADR-0087's direction-agnostic edge arithmetic is reused with no branch. Internally the statuses stay `OK`/`WARN`/`BREACH`; every surface renders them **Calm / Approaching / Triggered**, because "breach" is regulatory language reserved for the quota families. As implemented (the deviation from the ADR's magnitude table is explained below the table):

| Family | Subject | Magnitude, as implemented | Trigger |
|---|---|---|---|
| `price` | `price:{instrument_id}` | adverse (downward) move in pp over the window | move ≥ `drop_pct` |
| `fx` | `fx:{BASE}/{QUOTE}` | absolute move in pp over the window | \|move\| ≥ `move_pct` |
| `freshness` | `freshness:{investment_id}` | the **age** of the newest actual NAV in days, against `max_age_days` as the threshold | age ≥ `max_age_days` |
| `liquidity` | `liquidity:cash_coverage` | percent of the way down to the floor, `100 × min_coverage_ratio ÷ ratio`, on a fixed 100-point scale | magnitude ≥ 100 |

The last two depart from the ADR's magnitude table, and identically: the ADR's "excess beyond the threshold" phrasing is zero right up until the threshold is crossed, which leaves the WARN band unreachable and degrades the family to a binary. Measuring the quantity itself against the operator's own number restores Approaching on the same machinery the other two use. `liquidity`'s 100-scale is **arithmetic, not communication**: every human-facing string speaks in ratios (`1.08× against your 1.20× floor`), and the 100-scale never renders.

**One resolution, one observation, three call sites.** `effective_watchpoints` is *the* read, and the promise runs three layers deep: the beat and the monitor share one **resolution** (`services/watch_desk/overlay.py`), one **fetch** per family and one **producer** call (`services/watch_desk/signal_observation.py`, read-only). The monitor derives its rows live at request time from that shared path — never from `irene_watch_state`, whose acknowledged figures it reads only to explain a silence — so a row cannot disagree with the classification the next beat will make, and merely looking at the Watch Desk can never consume an edge. `tests/regression/test_watch_desk_single_resolution.py` pins all three layers structurally.

**Watch Desk refinement (ADR-0133; built under roadmap #069).** Three changes extend this passage. A **second synthesis step**: after the deterministic floor, Irene writes a two-part briefing — markets and press read against the whole priceable book, then the watched families — persisted append-only with the timestamp of the check that wrote it, never generated on page load; its prompt is its own block in `prompts/Soul_Irene.md`. A **scope structure**: the historised, audit-triggered table `watch_family_scope` holds one on/off switch per family, separate from mute; a family that is off is not evaluated, not shown in the monitor and not mentioned in the briefing. A **per-family WARN step**: `floor_calibration` gains one nullable WARN column per scalar family, so the Approaching mark resolves per-subject overlay → family → tenant default → code default, set through the presets Quiet · Standard · Nervous. Built (DC-WD-B, 2026-10): the beat writes the briefing in a savepoint after the floor (`services/irene/briefing_step.py`), the Briefing and the Journal read it, the Watch points rows switch and preset the families, and "Discuss briefing with Shirley" hands a written briefing to the chat's consultation stash as a second kind beside the case brief (ADR-0133 §6). The surface's restyle on M-WD-1 is UX strand A-6's (roadmap #070).

**Scoped settings (ADR-0112; migration `b032`).** One tenant-scoped `scoped_settings` table carrying per-field key-value rows for the application → tenant → user resolution chain, so a single setting can be defaulted globally, overridden per tenant, and overridden again per user. Its natural key is `UNIQUE NULLS NOT DISTINCT` — the scope columns are nullable at the broader levels, and the NULL-distinct default would have let duplicates through. The table carries the standard `apply_tenant_rls(...)` policy like every other domain table. Rows flagged `is_secret` are Fernet-encrypted through `services/credential_vault/`, whose master key (`CREDENTIAL_VAULT_MASTER_KEY`) comes from the environment and is never stored in the database. Written through `/admin#providers-credentials` and read through the `CredentialResolver` façade; see the Configuration section for the consumer detail.

**Transactions (ADR-0128; migration `b034`).** `trade_tickets` holds one intended or recorded portfolio change per row, carried through a single lifecycle (`draft` → `proposed` → `approved` → `booked`, or `cancelled`); `trade_ticket_effects` enumerates the rows a booking emitted into the ledger, cashflows and NAVs, which makes a booking reversible and its provenance machine-readable. Both are tenant-scoped under the standard RLS policy, with TEXT + CHECK vocabularies. The channel states `sent`, `acknowledged` and `executed` exist in the schema and stay unwritable until the provider channel is armed (ADR-0129).

**SAA domain (ADR-0042).** `saa_configurations` (per-tenant SAA scenarios), `saa_asset_class_inputs` (expected return + volatility per asset class per scenario), `saa_correlations` (pairwise correlation matrix, lower-triangular storage).

**Excel uploads.** `data_uploads` records every uploaded workbook with metadata + hash. `data_upload_sheets` records the per-sheet parse outcome. The Excel transformation pipeline lives in `services/data_normalization/`; `InvestmentExtractor` is its public entry point.

**Audit log.** `audit_log` is a generic append-only log, tenant-scoped under RLS (ADR-0035 §7): one row per write to an audited table, with `table_name`, `record_id`, `operation`, the acting `user_id` and the row images `old_data` / `new_data`. Most domain tables carry the audit trigger — the investment, SAA, limit, benchmark, FX-rate, position, trade-ticket, watchpoint and reading tables and `users` among them. The append-style Irene and Cases tables carry none (the `b019` idiom), and neither does `scoped_settings`, so that no ciphertext is copied into the log. Where a table carries the audit trigger, the trigger writes whole row images; the images of `document_readings` leave out its payload columns `findings`, `note` and `search_text` (ADR-0140).

**Phase 7 — Anlagegrenzen-Überwachung (ADRs 0055/0056/0057).** A coordinated set of three tables landed in 2026-05-19 with migration `b010`:

- `anlv_categories` — global stammtabelle of German Anlageverordnung classification codes (e.g. `§ 2 Abs. 1 Nr. 1 AnlV`), seeded from `services/data_normalization/fixtures/anlv_categories.json`. Investments link via the nullable `investments.anlv_code` FK (ADR-0057).
- `limit_sets` + `limits` — historised investment-limit catalogue. A `limit_set` is identified by `(family, effective_from)` with `family ∈ {'saa', 'anlv'}`; the row is immutable. Historical limit evaluations resolve via `effective_from` lookup so that past coverage stays reproducible across catalogue changes (ADR-0056).

The data layer, the coverage engine (`services/analytics/limit_coverage.py`), the Excel-import path, and the read-only web surface at `/back-office#limits` are all in production. The editing surface — limit-set CRUD with validation and audit — is roadmap #019.

The full ORM model lives in `core/models/`; the repositories that wrap them in `core/repositories/`. Cross-aggregate orchestration lives in services like `services/investments/investment_service.py`, not in the repositories themselves.

---

## Cross-cutting concerns

### Theming

All visual parameters — chart colours, fonts, line widths, layout tokens, pill styles — live in JSON files under `config/`:

- `chart_theme.json` (default dark), `chart_theme_light.json`, `chart_theme_print.json` — ADR-0021.
- `ui_theme.json` (default dark), `ui_theme_corporate_blue.json`, `ui_theme_light.json` — ADR-0025; the `--ui-*` layout, typography and component tokens of the UX overhaul extend it (`docs/ux/ui-standards.md`).

`core/chart_theme.py` and `core/ui_theme.py` load and validate them. `core/theme_service.py` owns the active theme dict. The web variant materialises tokens into CSS variables via `scripts/generate_theme_artifacts.py` (writes `web/static/css/theme.css`); a pre-commit hook regenerates `theme.css` whenever a relevant JSON source changes.

No chart or widget code contains hardcoded colours, fonts, or line widths.

### Logging

`core/logging_setup.py` is the only place that configures logging. Called once per process by the entry point that owns it: `web.main.run` for `portfoliflow-web`, and the `cli/` commands, each for itself (the two `directory-*` commands excepted: they only print). The Telegram bot runs inside the web process and configures no logging of its own. Logger hierarchies are nested by package: `portfoliflow.web`, `portfoliflow.cli`, `services.web_research`, etc. `print()` is forbidden outside CLI scripts.

### Configuration

All settings flow from `.env` (via `python-dotenv` and `pydantic-settings`) through `core/config.py` (`Settings`) and `web/settings.py` (`WebSettings`). The bot has its own `BotSettings` in `bot/config.py` so it can load without first importing `core.config` (which the bot regression-guard test forbids). Shirley's three runtime keys (`OPENROUTER_BASE_URL`, `OPENROUTER_API_KEY`, `SHIRLEY_MODEL`) are shared by web and bot. `SHIRLEY_MODEL` may stay empty: every model chain ends at the one built-in default, `DEFAULT_MODEL` in `services/llm_defaults.py` — an OpenRouter alias for the newest Claude Sonnet (ADR-0145).

Since ADR-0112 the environment is only the **application scope** of a three-scope chain (application → tenant → user). Tenant- and user-scope rows live in `scoped_settings`, secrets encrypted by `services/credential_vault/` under `CREDENTIAL_VAULT_MASTER_KEY`, and are written through `/admin#providers-credentials` (§6). `services/investments/credential_resolver.py` is the single façade that resolves the chain for consumers. Note which consumers are wired: the market-data path (OpenFIGI) resolves through it end to end, and so does OpenRouter — the chat route resolves per turn, the Irene tick per beat and per tenant, and the Telegram handler per turn (as the *paired user*, since ADR-0112 §5), each inside that tenant's context, so a row applies without a restart (ADR-0112 §4b). The Telegram **bot token** is read too, but at bot start rather than per turn, and by a cross-tenant scan rather than through the façade — a token change therefore applies at the next restart (ADR-0112 §5). The two one-shot extraction consumers resolve through the façade as well: the Report Scraper per run (ADR-0123), and the web research tool per call, inside the turn's `ToolExecutionContext` and carrying its user (ADR-0132). **No consumer reads the application scope alone**, and `web/main.py` parks nothing on the `AIServiceCore` singleton — `.env` is the last link of a chain walked per call, not a second source of truth.

### Excel import format

The multi-sheet Excel import format (ADR-0009) is the primary path
for investor onboarding and portfolio data refresh. Three structural
invariants:

- Column A is the label/date column; columns to its right are data columns.
- Row 1 has investment names, row 2 has types (investment sheets only), row 3 has sub-classes (investment sheets only); the parser discovers column counts dynamically from row 1.
- Three sheet categories: Attributes (key-value), investment time-series (date-indexed, cross-sheet column-consistent), market reference (date-indexed, independent namespace).

The format is designed so adding investments requires only adding columns to the Excel file — never changing the import code.

The persisted database identifier `format_version = "v2"` (in `data_uploads.format_version`) is preserved as an immutable historical handle (ADR-0059); the format is described in prose as the "Excel import format".

---

## The strangler migration (Phases 1–6)

PortfoliFLOW migrated from PyQt6 to FastAPI under a tagged-strangler pattern (ADR-0039) where the GUI and the web variant ran side-by-side on different ports, sharing the AI substrate but with no shared data path during transition (ADR-0041).

| Phase | Scope | Key ADRs |
|---|---|---|
| 1 | Foundations: layered architecture, registry, DataStore, exceptions, glossary, ADR system | ADR-0001 … ADR-0016 |
| 2 | AI substrate + theming: AIService, ToolRegistry, chart theming, UI theming, reporting Phase 1, Report Scraper, web research | ADR-0020 … ADR-0028 |
| 3 | Headless Shirley + Telegram bot + Strangler architecture decision: AIServiceCore Qt split, persistence backend, multi-tenancy via RLS, authentication, frontend stack | ADR-0029 … ADR-0041 |
| 4 | SAA domain + Investment domain + persistence entry points: schema migrations b005–b006, repository pattern wiring | ADR-0042 … ADR-0044 |
| 5 | Charts + Statistics + Portfolio Analysis web migration; analytics-service foundation under `services/analytics/`; sector/country weights schema | ADR-0045 |
| 6 (Block 1) | Frontend re-architecture: sidebar IA, area + section pattern, region model, Shirley embedded in Assistants, SAA lifted into Back Office section, AI Settings under Admin | ADR-0046 … ADR-0054 |
| 7 | Anlagegrenzen-Überwachung: AnlV-Klassifikation, AUM time-series, historised limit sets; data-layer landed 2026-05-19 (migration `b010`); coverage engine, import path, and read-only web surface (`/back-office#limits`) delivered, editing surface deferred | ADR-0055 … ADR-0057, ADR-0060 |
| Post-7 (roadmap-driven) | Shipped work after the strangler phases, tracked by flat roadmap IDs rather than a phase number: Benchmarks & Attribution (migration `b011`), multi-tenant activation & super-admin (`b012`–`b014`), the Front-Office welcome header / `users.display_name` (`b015`), cash-flow-adjusted frontier, Front-Office Overview (KPI strip + chart row), single-investment reviews, per-tenant seed parity & RLS-in-`tenant_context`, multimodal & voice I/O for Shirley, and the liquid-asset archetypes (`b016`–`b018`) | ADR-0061, ADR-0063/0064, ADR-0068, ADR-0066, ADR-0067/0072, ADR-0073, ADR-0075/0076, ADR-0077/0078, ADR-0079 … ADR-0083 |

Phase 6 Blocks 2–4 (multi-user and permissions, GUI sunset, consolidation) were folded into roadmap items #015, #016 and smaller items after Block 1 completed.

During the migration each phase ended at a tagged known-good state, so the GUI and the web variant could be co-deployed.

The migration closed with the **Qt sunset** (ADR-0094 Stage 1, July 2026): the `gui/` tree, the `main.py` desktop entry point, the Qt AIService adapter and its `services/ai_service.py` deprecation shim, and the PyQt6 (and Qt test) dependencies were removed, and the former top-level `analytics/` package was folded into `services/analytics/`. The in-memory DataStore complex the GUI left behind is deferred to a Stage-2 decommission (ADR-0094 §5, roadmap #035).

---

## Planned architecture (not yet implemented)

The following decisions are made or scoped but not yet built. **Do not implement them unsolicited.** If a prompt asks for one, read the linked ADR or roadmap item first and confirm scope.

| Topic | Source |
|---|---|
| Provider channel Stage B — directory arming, relay, portal (paused) | ADR-0129; roadmap #067 |
| Data connectors — Preqin (concept first) and SimCorp Dimension (feasibility check first) | roadmap #102, #103 |
| DataStore complex decommission (Qt-sunset Stage 2) | ADR-0094 §5; roadmap #035 |
| Limit-set editing | ADR-0055 – ADR-0057; roadmap #019 |
| Portfolio Review PDF export and the three-layer reporting design | ADR-0020 (Proposed); roadmap #001 |
| Hosted deployment, the remainder: automatic deployment, an application container, on-demand TLS or a wildcard certificate, narrow grants for the platform role | ADR-0143; roadmap #025 |
| Shirley code generation; Shirley full app control | roadmap Ideas #017, #018 |

The rules that apply to any work on these items are in `AGENTS.md`; the distinction between the News Scraper and the Report Scraper is in `docs/glossary.md`.

---

## What does *not* belong in this codebase

Everything this document describes rests on a few prohibitions: no hardcoded theme values, no `print()` outside the CLI, no PyQt6, no DataStore or `matplotlib` in `web/`, no module-to-module imports, no lazy import to break a cycle, no untyped exceptions. They are rules, so their binding form and the regression tests that guard them are in `AGENTS.md`. Packaging is `pyproject.toml` (PEP 621) only; there is no `setup.py`. PortfoliFLOW runs from a source checkout (`git clone` plus `pip install -e .`, see `README.md`) and is not distributed as a wheel; the runtime files outside the Python packages — `config/` and the system prompts in `prompts/` — are read relative to that checkout, and no runtime loader reads from `docs/`.

---

## Architecture review protocol

When a substantial architectural change is on the table — a new persistence layer, a refactor of the service split, the introduction of a new top-level layer — the workflow is:

1. Generate a Repomix snapshot.
2. Submit it for review with a focused prompt. Example:
   > "Review this PortfoliFLOW codebase with focus on separation of concerns. Identify every place where business logic sits in a route handler or a template rather than in `services/`, and prioritise the findings by refactoring effort."
3. Capture the resulting decision in a new ADR before any code is written.
4. The ADR is the basis of the implementation prompts for the coding agent.

This protocol is documented in ADR-0015 as the AI-assisted development workflow; ADR-0134 placed its description here.

---

## How to read the ADR index

The ADR index lives in `docs/adr/README.md`. Numbered chronologically, ADR-0001 onward, with an explicit thematic tag (`architecture`, `process`, `data`, `integration`, `ui`, `security`, `web-migration`, `multi-tenant`, etc.) and a status:

- **Proposed** — drafted, not yet decided.
- **Accepted** — in effect. The codebase reflects it.
- **Deprecated** — no longer recommended; new code should not rely on it.
- **Superseded by ADR-XXXX** — replaced by a later decision. The old ADR stays in the repo unchanged for historical traceability.

ADRs are immutable in spirit. When a decision changes, write a new ADR rather than editing the old one. Status transitions are recorded in the revision history table at the bottom of each ADR. The decision *log* is the deliverable — not just the current snapshot.

Where an ADR has been renumbered for housekeeping (e.g. ADR-0058
was renumbered from a draft 0046 to resolve a number collision —
see ADR-0058's revision history), the new file is the canonical
reference and the old slot is left unused. Such renumberings are
recorded in the affected ADR's revision history.

If something in this document and an ADR disagree, the ADR is authoritative.
