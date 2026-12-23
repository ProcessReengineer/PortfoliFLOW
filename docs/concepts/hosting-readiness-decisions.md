# Hosting Readiness — Decision Register

- **Status:** reconstructed from the citations in the tree on 2026-12-23
  (clean-up and quality round, DOC-25). Not a record written at the time.
- **What it holds:** the decisions of the hosting-readiness track (strands
  HS-1 to HS-4, release `2026.12.0`, roadmap #025, #098 and #099) that the
  tree cites as `D-HS-<strand>-<n>`. A row says what the code or a document
  says about a decision, and where.
- **What it does not hold:** the alternatives that were rejected, and the
  decisions of the track that nothing in the tree cites. The track's own
  decision tables were kept outside the repository; for `D-HS-2-n` and
  `D-HS-3-n` the wording of the rows was checked against them.
- **Governed by:** ADR-0142 (the stored credential path is removed),
  ADR-0143 (the platform database role) and ADR-0144 (AI turns, serial per
  person). ADR-0144 records `D-HS-3-1` to `D-HS-3-11` in full; this register
  has rows only for the IDs the tree names one by one. Where a row and an ADR
  differ, the ADR holds and the row is wrong.
- **Strands:** 1 — the start-up schema check and the bot's tenant binding;
  2 — the platform role and the hosted instance; 3 — the turn gate;
  4 — Reading Desk hardening and the stop budget.
- **Convention:** one row per ID. "Cited in" names modules, not lines, as
  they stood on the date above. A new decision of this family gets a row when
  its first citation lands.
  `tests/regression/test_decision_ids_have_a_register_row.py` fails when the
  tree cites an ID that has no row here.

---

## 1. `D-HS-<strand>-<n>`

In the order of the strands.

| ID | What was decided | Cited in |
|---|---|---|
| D-HS-1-1 | No Telegram bot without a tenant: the environment-token dispatcher is built only with a tenant to bind it to, and the bot's token scan follows the resolved privileged URL. A subdomain that does not resolve costs that dispatcher only — the per-tenant bots still start — and a bot failure never blocks web start-up. | `bot/telegram_bot.py`, `bot/token_discovery.py`, `web/main.py`; tests: `tests/bot/test_telegram_bot.py`, `tests/bot/test_token_discovery.py`, `tests/web/test_bot_tenant_binding.py`; docs: `docs/adr/0143-platform-database-role-for-the-web-process.md` |
| D-HS-1-3 | The decision ADR-0142 records (the AI core's stored-credential path is removed); the ADR names it as its origin. | docs: `docs/adr/0142-ai-core-the-stored-credential-path-is-removed.md` |
| D-HS-1-4 | A database behind the shipped migration head is refused: `enforce_schema` raises `SchemaBehindError`, the host logs one ERROR and the process does not start, so no `/health` answers. This is the one deliberate exception to "always start". | `services/schema_revision.py`, `web/main.py`, `web/routes/health.py`; tests: `tests/web/test_schema_startup_check.py` |
| D-HS-1-5 | A database ahead of the shipped tree — an older release on a newer schema — is one WARNING, and the host serves. | `services/schema_revision.py`, `web/main.py`; tests: `tests/web/test_health.py` |
| D-HS-1-6 | When nothing can be compared — the database is unreachable, or the migration tree cannot be loaded — the verdict is `unknown`: one WARNING, and the host serves. | `services/schema_revision.py`; tests: `tests/web/test_health.py` |
| D-HS-1-7 | `/health` carries `schema` and `schema_head` beside `schema_revision`. HTTP is always 200; `status` is `ok` only when `schema` is `ok`, else `degraded`. A running process never reports `behind`. | `web/routes/health.py`; tests: `tests/web/test_health.py` |
| D-HS-1-8 | The external tick commands run the schema check on every engine they build, before any tenant is touched: a schema behind the shipped head is a `ConfigurationError`, exit 2. | `cli/irene_tick.py`, `cli/market_data_tick.py`; tests: `tests/cli/test_irene_tick.py`, `tests/cli/test_market_data_tick.py` |
| D-HS-1-11 | A role that cannot read `alembic_version` yields `unknown`, never `behind`. | `services/schema_revision.py`; tests: `tests/web/test_health.py` |
| D-HS-1-12 | Migrations are never run from the check, and nothing — no process variable, no setting — skips or softens it. The module reads `db/` by path and never runs `db/migrations/env.py`. | `services/schema_revision.py` |
| D-HS-1-13 | For the tick commands too, ahead, unknown and an unloadable migration tree are one WARNING inside the helper, and the tick runs. | `cli/irene_tick.py`, `cli/market_data_tick.py`, `services/schema_revision.py` |
| D-HS-1-14 | `portfoliflow status` reports a revision the shipped tree does not know as ahead of this release, not as a schema with every migration pending. | `cli/status.py` |
| D-HS-2-1 | Tenant hosts sit directly under the domain (`tenant.portfoliflow.com`; the admin host is `admin.portfoliflow.com`). Every tenant host is named in the Caddyfile, one certificate per host over HTTP-01; on-demand TLS and a wildcard certificate stay in #025's remaining scope. | docs: `docs/adr/0143-platform-database-role-for-the-web-process.md` |
| D-HS-2-14 | The CLI command is `create-platform-role`; the password comes by `--password-stdin` or the environment variable `PLATFORM_DB_PASSWORD`; a re-run aligns the role and sets the password again. | tests: `tests/cli/test_create_platform_role.py` |
| D-HS-2-16 | The lifespan's log line on the privileged engine is INFO in both cases, with different texts, and names the variable, never the URL. A blank value counts as unset. | `web/main.py` |
| D-HS-2-19 | Postgres on the server is a Quadlet unit under rootful podman: the same image, init directory and configuration as `compose.yml`, as a systemd service instead of a Compose project. | docs: `docs/deploy/hosted/portfoliflow-postgres.container` |
| D-HS-3-1 | The key of a turn is the person: `(tenant, user)`; a Telegram chat admitted through the deprecated whitelist has no user and keys on `(tenant, chat)`. | `services/turn_gate.py`; docs: `docs/adr/0144-ai-turns-serial-per-person-with-a-process-wide-ceiling.md` |
| D-HS-3-2 | The turns of one person run one after the other, whatever the channel: the web key and a paired Telegram chat's key are equal, so a typed turn, a call job and a Telegram turn of the same person are serial. | `services/turn_gate.py`; tests: `tests/assistants/test_turn_gate.py`, `tests/bot/test_telegram_bot.py` |
| D-HS-3-11 | A waiting turn yields `turn_waiting` (`own_turn` or `capacity`): the typed chat shows a waiting line, the call panel's busy line appears only with a reason, Telegram is unchanged. Every consumer closes its turn with `aclosing`. | docs: `docs/adr/0144-ai-turns-serial-per-person-with-a-process-wide-ceiling.md` |
| D-HS-3-12 | Slots are granted first-in, first-out by the moment a ticket entered the slot queue — became the head of its key — not by its original arrival. A person's queued second turn does not overtake someone already waiting for a slot. | `services/turn_gate.py`; tests: `tests/assistants/test_turn_gate.py` |
| D-HS-3-13 | A call job cancelled while `waiting_for_turn` has its task cancelled at once, which frees its place in the gate; a waiting job holds no thread. A running job is cancelled by the flag at its next event, as before. | `web/routes/chat.py`; tests: `tests/web/test_chat_call.py` |
| D-HS-3-14 | `chat_stream` watches for `http.disconnect` itself: every await of the typed turn races that watcher, independent of the ASGI spec version. A client that disconnects stops the turn where it is and gives up its place in the gate. | `web/routes/chat.py`; tests: `tests/regression/test_turn_generators_hold_nothing_across_a_yield.py`, `tests/web/test_chat_sse.py` |
| D-HS-4-2 | When the process stops, the lifespan first sets every reading run's cancel flag, so no run starts a further file, then waits up to `READING_SHUTDOWN_GRACE_SECONDS` for the workers in flight: a run finishes the file it is on and writes what it read. A worker still in flight after that is cancelled, nothing of its run is written, and one WARNING per run says so. | `web/main.py`, `web/routes/scraper.py`; tests: `tests/regression/test_stop_budget_fits_the_unit.py`, `tests/web/test_scraper_section.py`, `tests/web/test_shutdown_process.py` |
| D-HS-4-3 | `SHUTDOWN_DRAIN_SECONDS`: uvicorn waits this long for open connections after SIGTERM, then cancels their tasks and runs the lifespan's shutdown. It applies to every open response, an open Reading Desk stream and a chat turn in flight included. | `web/main.py`; tests: `tests/regression/test_stop_budget_fits_the_unit.py`, `tests/web/test_shutdown_process.py` |
| D-HS-4-4 | The hosted web unit's stop timeout covers the process's stop budget — drain, bot join, tick in flight, reading runs. `tests/regression/test_stop_budget_fits_the_unit.py` pins the sum against the unit file. | tests: `tests/regression/test_stop_budget_fits_the_unit.py` |
| D-HS-4-5 | `/health` reports `readings_in_flight`, the number of Reading Desk runs whose worker is not done, read from process memory, so an operator can look before a stop. It never changes `status`. | `web/routes/health.py`; tests: `tests/web/test_health.py` |
| D-HS-4-7 | A reading tool that raises answers a calm envelope that names the exception's type and nothing of its text; the exception is logged with its traceback. The answer still counts as an untrusted read and locks `case_add` for the rest of the turn. | `services/tools/reading_tools.py`; tests: `tests/assistants/test_reading_tools.py` |
| D-HS-4-8 | A retention run is confirmed against what its preview showed: when the cutoff or the number of readings it has locked differs, the repository raises `ReadingPurgeChanged` and writes nothing; the route answers 409 and shows the preview again. | `core/repositories/document_reading_repository.py`, `web/routes/reading_desk.py`; tests: `tests/repositories/test_document_reading_repository.py`, `tests/web/test_reading_desk_routes.py` |
| D-HS-4-9 | The writer of a reading refuses a finding key of blanks. A row written before the rule may still hold one. | tests: `tests/web/test_reading_desk_routes.py` |
| D-HS-4-11 | The tool registry does not put a tool's exception text into the answer the model reads: the error string names the exception's type only; the text goes to the log with the traceback. | `services/tool_registry.py`; tests: `tests/assistants/test_tool_registry.py`, `tests/assistants/test_web_research_tool.py`; docs: `docs/roadmap.md` |
| D-HS-4-12 | The registry's wrapper for untrusted content keeps its own delimiters unambiguous: in the body every `<` that opens or closes an `external_content` tag gets a space after it, and `source` and `fetched_at` are collapsed and escaped. The reading tools do not rely on that and make their strings inert themselves. | `services/tool_registry.py`, `services/tools/reading_tools.py`; tests: `tests/assistants/test_tool_registry.py`, `tests/assistants/test_web_research_tool.py` |
