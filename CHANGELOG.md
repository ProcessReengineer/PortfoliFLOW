# Changelog

All notable changes to PortfoliFLOW are recorded in this file. The format
follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/); versions use
calendar versioning (`YYYY.MM.N`). Planned work is in
[`docs/roadmap.md`](docs/roadmap.md).

## [Unreleased]

### Added

- **Agents, the record and the rules** (ADR-0152, roadmap #089; nothing a
  person can start yet). An agent is Shirley working on one ask in the
  background and handing in a proposal package on a case. This release part
  lays what the runner and the surface stand on:
  - Migration `b040` adds `agent_jobs` and `agent_job_steps`, both under
    row-level security: a job with its ask, state, plan, limits and usage,
    and one row per stage and step with the tools called and their
    arguments — never a tool's result. **Run `alembic upgrade head`**; a web
    process does not start on a schema that is behind.
  - A turn's key can name one of a person's jobs. A job's work steps then
    neither wait for their owner's live turn nor hold it up, and they count
    under the same ceiling, `AI_TURN_CONCURRENCY_LIMIT`.
  - Two settings, checked at start-up and logged beside the ceiling:
    `AGENT_CONCURRENCY_LIMIT` — jobs that may run at once on the machine, 0
    to the ceiling minus one, unset = the ceiling minus one, `0` switches
    agents off — and `AGENT_JOBS_PER_TENANT` — jobs that may run at once for
    one tenant, default 3. A value out of bounds stops the start with the
    reason.
  - The limits of a person and of one job are named constants
    (`services/agents/limits.py`): three running and six unfinished jobs per
    person; six work steps, three press queries, ten tool rounds per step,
    twenty minutes and 800,000 tokens per job.
  - Admission decides from counts alone whether a start runs, is queued —
    saying whether it waits for the person's, the tenant's or the machine's
    limit — or is refused.
  - **Admin › Providers & Credentials** has a card *Agents* with one switch
    per tenant. Agents are on unless it is switched off; nothing stored
    counts as on. The card says that nothing reads the switch yet.
- **Agents, the loop** (ADR-0152, roadmap #089; still nothing a person can
  start). The web process can now work a job from its start to its landing:
  - A job passes four stages, each on record as it starts and as it ends: a
    plan of at most six work steps and three press queries, the press, the
    work steps — one turn each, with read tools only — and a call that
    writes the proposal package. The package lands on the case for review;
    nothing reaches the working file before a person accepts it.
  - What a job asks the press is settled before it reads anything from
    outside, and no request to the web carries text a model chose.
  - A job that reaches its time limit or its token budget skips what is left,
    hands in what it has and says at which step it ended. Five minutes past
    the time limit it fails.
  - A job can be stopped, queued or running, by the person who asked for it
    and by an owner. A job that is stopped, fails or is interrupted keeps its
    record, closes its package without items and leaves one line on its case.
  - Jobs that may not run yet wait in a queue and say why. The queue and the
    count of running jobs are memory of the web process.
  - **A restart ends the jobs that run**, every upgrade included: the next
    start-up records them as interrupted before it serves the first request,
    and puts the queued ones back in the queue. One web process may run per
    database; a second one would end the first one's jobs.
- **Token usage is recorded** for a job, per step and in sum: as the endpoint
  reports it, or estimated and marked as an estimate where it reports none.
  The press stage's own model calls are not counted. A live turn does not ask
  the endpoint for its usage.

### Changed

- **Closing a case** also resolves a proposal package that was requested and
  has not arrived. A package that arrives at the same moment is waited for
  and discarded with the close; one that arrives later is refused.
- **Web research** logs the length of a query, no longer its text: a query
  names holdings.

## [2026.12.0] — 2026-12-28

### Added

- **Start-up schema check** (roadmap #099). `portfoliflow-web`,
  `portfoliflow irene-tick` and `portfoliflow market-data-tick` compare the
  database's Alembic revision with the migration head the release ships.
  On a schema that is behind, the web process does not start (exit code 3)
  and the tick commands exit 2 before they touch a tenant; both name the
  command to run. A schema that is ahead, an unreachable database, an
  `alembic_version` the role cannot read, and a missing `db/` directory
  each produce one WARNING and stop nothing. No setting turns the check
  off, and migrations are still never run automatically. See the operator
  handbook, §6b.
- `GET /health` reports `schema` (`ok`, `ahead` or `unknown`) and
  `schema_head` next to `schema_revision`.
- `GET /health` reports `readings_in_flight`: the number of Reading Desk
  runs the process is reading at that moment (roadmap #098).
- **Platform database role** (ADR-0143, roadmap #025). The web process
  reaches its cross-tenant paths — login audit, session resolve, subdomain
  lookup, Telegram token scan, tick scheduler, super-admin surface — as the
  role `portfoliflow_platform` through the new `DATABASE_URL_PLATFORM`. The
  role can do what the application role can do plus address rows across
  tenants; it cannot change the schema, drop policies, manage roles or touch
  files on the database server. A fresh data volume creates it when
  `PLATFORM_DB_PASSWORD` is set; the role has no default password.
- `portfoliflow create-platform-role` creates the role on a database that
  already exists, or aligns it and sets its password again. The password
  comes from `--password-stdin` or `PLATFORM_DB_PASSWORD` and reaches
  neither the output, the log nor a database error.
- **Hosted deployment guide**
  ([`docs/deploy/hosted-deployment.md`](docs/deploy/hosted-deployment.md),
  roadmap #025) with the files it installs under `docs/deploy/hosted/`:
  Postgres as a podman Quadlet unit, the web unit, a wrapper that runs
  Alembic and the CLI with a root-only credential file, a Caddy site block,
  a fail2ban jail for failed logins, an encrypted backup with a restore
  check before encryption and a fourteen-dump retention, and a health
  monitor and backup pull for a second machine, alerting through ntfy.
- **Turn gate** (ADR-0144, roadmap #071). Shirley's turns are admitted by
  one in-process gate: turns of one person run one after the other, turns of
  different people run at the same time. A person is the signed-in user on
  the web and in the voice call, and the paired user — or, without a
  pairing, the chat — in Telegram, so a paired user's Telegram turn and web
  turn still do not overlap.
- `AI_TURN_CONCURRENCY_LIMIT` sets how many turns may run at once in the
  process: 1 to 16, default 4, refused at start-up outside that range. `1`
  runs every turn one after the other, as before. One INFO line per start
  names the value.
- `portfoliflow import-existing-portfolio --subdomain <x> --workbook <path>`
  imports a portfolio workbook into an existing tenant, acting as its owner
  (`--owner-email` when the tenant has several), through the same import as
  the web *Upload and Import* action, then installs the default watchpoints
  the book makes derivable (roadmap #025). It runs the start-up schema
  check first, writes no file, and a second run re-imports the same upload
  and leaves the book as it was. With it, a test tenant on a hosted
  instance gets the example portfolio in one command; the hosted guide's
  "Adding a tenant" is now one checklist, and the operator handbook has a
  first-steps text for testers (§3a).

### Changed

- **Sessions** (ADR-0148). Working in any Area now keeps a session alive.
  Until now only some pages reset the 8-hour idle timer, so a person who
  worked a whole day inside Cases, the chat, Transactions or the Watch Desk
  could be signed out while active. The three background polls still do not
  reset it, so a tab left open does not keep its session alive. The 8-hour
  idle and 24-hour absolute limits are unchanged. A sign-in now also deletes
  the tenant's expired sessions, which were never removed before.
- **Sessions** (ADR-0150). The database no longer holds session tokens. The
  `sessions` table keeps the SHA-256 of each token in `session_token_hash`;
  the token itself exists only in the person's cookie, so a read of the
  table or of a dump yields no usable session. **Upgrading:** migration
  `b039` ends every session. Run `alembic -c db/alembic.ini upgrade head`
  and restart; everybody signs in once more.
- **Hosted monitoring.** `GET /health` reports `last_error_at` and
  `consecutive_failures` of the built-in tick scheduler, and the monitor
  script alerts when the scheduler has stopped or its ticks fail. `status`
  alone stayed `ok` when the database went away after start. Copy the new
  `portfoliflow-monitor.sh` to the home machine to get the alert.
- **Image input** (ADR-0147). Whether a model can read an image is no longer
  decided by a list of model names in the repository. Shirley asks the model
  list of the tenant's endpoint and refuses an image only for a model that
  list names without image input. A model the list does not name, and any
  model while the list cannot be read, gets the image; the provider's answer
  then decides. Current models of any vendor work without a release. The
  list is kept per endpoint for six hours. `config/vision_capable_models.json`
  is gone.
- **Default model** (ADR-0145). One built-in default now ends every model
  chain: the OpenRouter alias `~anthropic/claude-sonnet-latest`, which
  OpenRouter resolves to the newest Claude Sonnet. It replaces the model name
  `anthropic/claude-sonnet-4.5` that the Watch Desk, the Reading Desk and web
  research fell back to, and Shirley falls back to it as well: a stored
  OpenRouter key is enough to run every AI function, and a turn with a key
  and no model no longer answers 503. The model behind the default changes
  when Anthropic ships a new Sonnet, without a release of PortfoliFLOW; set a
  model under Admin → Providers & Credentials or in `.env` to fix one. The
  alias exists on OpenRouter's default endpoint only — with another
  `OPENROUTER_BASE_URL` (a regional OpenRouter endpoint, another provider, a
  local server) a model has to be named.
- **Upgrading:** a `.env` written by an earlier installer names
  `SHIRLEY_MODEL=anthropic/claude-sonnet-4.5`, a model Anthropic has retired
  on its own platforms. Empty the value to follow the built-in default, or
  name a current model. The same holds for a model stored under Admin →
  Providers & Credentials.
- The installer no longer writes a model unless one is named: an empty answer
  to the model question, or an unset `PORTFOLIFLOW_SHIRLEY_MODEL`, leaves
  `SHIRLEY_MODEL` empty.
- `portfoliflow status` shows the built-in default when `SHIRLEY_MODEL` is
  unset and no longer reports that as a fault of the AI section.
- **Readings and briefings record the model that answered** (ADR-0146). The
  model shown with a reading and stored with a Watch Desk briefing is now the
  one the provider names in its response. Until now it was the configured
  name, which with an alias — the built-in default is one — does not say
  which model wrote the text. Where a response names no model, the
  configured name stands. Rows written before keep what they hold; no
  migration.
- `GET /health`: `status` is `ok` only when `schema` is `ok`. Until now it
  was `ok` whenever a revision could be read, so an instance whose database
  is ahead of its code now reports `degraded`. The HTTP status stays 200.
- **Telegram bot** (roadmap #072): the environment-token dispatcher
  (`TELEGRAM_BOT_TOKEN`) no longer starts without a tenant. When
  `SHIRLEY_BOT_TENANT_SUBDOMAIN` does not resolve to an active tenant —
  which includes every deployment without `DATABASE_URL_SUPERUSER` — the
  bot logs one ERROR and the environment token serves nobody; bots of
  tenants that store their own token start as before. Until now such a
  dispatcher ran bound to no tenant, and a subdomain that failed to resolve
  could keep every bot from starting.
- `portfoliflow status` recognises a database that is ahead of the release
  instead of listing every migration as pending.
- **Upgrading:** from this release on, `portfoliflow-web` does not start and
  the tick commands do not run while the database is behind the shipped
  migration head. Stop the service, run `cd db && alembic upgrade head`,
  start it again.
- `portfoliflow-web` builds its privileged engine from
  `DATABASE_URL_PLATFORM` and falls back to `DATABASE_URL_SUPERUSER` only
  when that is unset; one INFO line per start names the variable it used.
  An installation that sets neither new variable behaves as before. A hosted
  instance sets `DATABASE_URL_PLATFORM` and keeps the superuser URL out of
  the web process's environment.
- **Dependencies.** The lower bounds in `pyproject.toml` name the versions the
  full test suite was green on before this release, instead of old versions no
  test run installs. Nothing is pinned and no upper bound is new.
  **Upgrading:** run `pip install -e .` again in the installation's virtual
  environment (with `".[bot]"` or `".[dev]"` where you use them); it brings
  every older package up to its bound.
- CI runs the fast test tier on Python 3.14 (Ubuntu) as well. It is not an
  installer reference platform.
- **Shirley** (ADR-0144, roadmap #071): turns of different users and tenants
  no longer wait for each other. Until now one turn ran at a time in the
  whole process, so a long lookup of one user held up everyone else.
- A turn that has to wait says why. The chat shows a status line above the
  reply — "Shirley is still on your previous request — this one is next."
  behind the same person's earlier turn, "Shirley is busy with other
  requests — hold on." at the ceiling — and removes it when the reply
  starts. The voice call's panel shows the same sentence under "Looking
  that up…" once a lookup has waited for eight seconds, and
  `GET /chat/call/jobs/{id}` carries `wait_reason` while a job waits.
- **Voice call:** interrupting a lookup that is still waiting for its turn
  ends it at once and frees its place. A lookup that is already running
  ends at its next step, as before.
- A typed turn whose browser tab is closed gives up its place at once,
  also while it waits; the next waiting turn starts without delay. A tool
  that is already running finishes, and what it wrote stays.
- Outside a turn, the tool registry runs read tools only: a write or effect
  tool called with no turn in progress is refused (ADR-0144 §6). Shirley's
  turns are not affected.
- **Stopping `portfoliflow-web`** (roadmap #098): a stop no longer cuts a
  Reading Desk run off. Open connections get 10 seconds to end; then a run
  in flight finishes the file it is reading, starts no further file and
  writes the readings of the files that were read. The process waits up to
  90 seconds for that. A file that takes longer is lost together with the
  files of the same run that were already read, and the log names each such
  run in one WARNING. Until now a stop cut every run in flight off and
  nothing of it was written.
- **Upgrading a hosted instance:** install the web unit again
  (`docs/deploy/hosted/portfoliflow-web.service`) and run
  `systemctl daemon-reload` before the start: its stop timeout rises from
  90 to 150 seconds. With the old unit systemd kills a long reading at 90
  seconds. See the hosted deployment guide, section 13.
- **Shirley's reading tools** (roadmap #098): a reading tool that fails
  answers one calm line that names the kind of failure and tells Shirley
  not to guess what a reading contains; the detail goes to the log. Like
  any read of readings it locks adding to a case for the rest of the turn.
- **Retention** (roadmap #098): a run removes only what its preview showed.
  When the readings it would remove have changed since the preview —
  another count or another cutoff date — nothing is removed, and the page
  shows the preview again with "The preview is out of date. Check it again
  before you confirm."
- **Tool registry** (ADR-0022): a tool that fails hands Shirley the kind of
  failure only — `Tool '<name>' failed: <type>`. The failure's text, which
  can carry a path or a stored value, goes to the log with the traceback;
  until now it reached the model. `web_research` does the same when its
  service cannot be built.
- **Tool registry** (ADR-0022): content marked as untrusted can no longer
  end its own block. Inside the block, a `<` that opens or closes an
  `external_content` tag gets a space after it; in the block's `source` and
  `fetched_at`, a `"`, `<` or `>` is written as `&quot;`, `&lt;` or `&gt;`.
  The format of the block does not change.
- **Documentation.** `README.md`, `AGENTS.md`, `CONTRIBUTING.md`,
  `SECURITY.md`, the architecture document, the glossary, the deploy guides
  and the roadmap were checked against the code before this release and
  corrected. On the roadmap, Active holds only what is being worked on, and
  items not yet ranked are kept apart from the ranked ones.
- **Code quality.** The build decisions the code cites for Cases, the Reading
  Desk, the hosted instance and the Watch Desk's interface have registers
  under `docs/concepts/`, and a test keeps them complete. The tests share one
  set of database fixtures; until now some eighty modules carried a copy.
  Eight more packages and modules are type-checked, and imports are sorted
  throughout. Which exception classes may stand outside `PortfoliFlowError`
  is decided and pinned by a test (ADR-0151).

### Removed

- **Shirley's tools** (ADR-0149): `list_datasets`, `get_dataset_summary`,
  `get_dataset_slice` and `list_analysis_results` are gone, and
  `generate_chart` takes inline data only. The four tools read the in-memory
  DataStore of the desktop version, which nothing in the web application
  fills, so they could only answer that it was empty. Shirley has 19 tools,
  and her prompt no longer describes analysis-result datasets; the context
  file is now `prompts/Shirley_ReadingDesk_Context.md`.
- **Voice call** (ADR-0149): the call prompt no longer offers "Uploaded
  datasets and saved analysis results". The prompt's hash changes, so each
  call agent is provisioned again at its next call start.
- `services/results_serialization.py`. Only its tests used it.
- **AI service core** (ADR-0142, roadmap #072): the stored-credential path.
  `configure`, `fetch_models`, `reset`, the status and model accessors
  (`get_status`, `set_status`, `get_available_models`,
  `set_available_models`, `set_model`, `get_model`), `ConnectionStatus` and
  the `model` argument of the call methods are gone; every call takes a
  required `llm` (`ResolvedLLM`). No runtime code used the removed path.
- **AI service core** (ADR-0144, roadmap #071): the module-level lock that
  serialised every turn of the process (ADR-0031, now superseded). The tool
  registry no longer carries a turn's gating state, and
  `services/tools/_tool_context.py` no longer holds the tool context and the
  data cache as module state; all three live in the turn's own state.
- The settings `APP_NAME`, `DEBUG` and `DB_URL` and their lines in
  `.env.example`. Nothing read them; an `.env` that still names them works
  as before.

### Fixed

- **Reading Desk** (roadmap #098): a finding whose key is empty or only
  whitespace is refused when a reading is written. Readings written earlier
  are not changed; a finding with a blank key still offers no Keep.
- **Reading Desk** (roadmap #098): the search for a fenced JSON block in a
  model's answer runs in linear time. A crafted answer could hold a worker
  for tens of seconds.
- Comments and docstrings that still named the Report Scraper Section or
  the superuser engine where the Reading Desk or the privileged engine is
  meant.
- `scripts/install.sh` and `scripts/db-init.sh`: six checks piped into
  `grep -q` while `pipefail` is on. `grep -q` stops reading at the first
  match, which can end the command before it with a broken pipe and turn a
  match into a failure.

## [2026.11.1] — 2026-11-30

### Added

- The **Reading Desk** (ADR-0139, roadmap #095): what PortfoliFLOW has read,
  it remembers. Every document read becomes a **reading** — the document's
  head, its findings with page, quote and confidence, and a reading note —
  kept without the PDF, visible to every user of the tenant and to no other
  tenant, and removable. Four document types have a profile: the quarterly
  report, the capital call or distribution notice, the pitch deck or PPM,
  and "other". Bank details are never extracted or stored: the prompt
  excludes them, a keyword that asks for them is refused, and a filter
  removes valid IBANs, BICs and labelled account numbers from what the model
  returns — best effort, not a guarantee.
- **Read**, **Library** and the reading's own page. A run saves one reading
  per file and proposes its assignment; a document that was read before is
  answered with three choices — "Read only the new files", "Read all again"
  or "Don't read". The Library lists the readings with filters and a search
  over what was captured, not over the documents, and opens a reading as a
  sub-surface of the Section. A reading can be assigned to an investment or
  a manager, unassigned again, and removed with a reason; a removed reading
  stays in the Library as an entry without its content. Values are stored as
  read and shown with thousands grouped.
- **Retention**, for owners: a run removes every reading older than an age
  given in whole years, after a preview of what it would remove; past runs
  are listed. A run cannot be undone.
- **Documents read** on the investment page: a chronological list of the
  readings assigned to the investment.
- Shirley reads the readings with three tools — `list_readings`,
  `get_reading` and `search_readings` — in the chat and on a voice call. A
  reading is untrusted external content (ADR-0022): she cites it as read,
  with the reading's number and the page, and once one of the three ran,
  `case_add` is locked for the rest of the turn. The call prompt changed
  with the new capability line, so the vendor agent is re-provisioned by
  hash at the next call start.
- **Keep** from a reading into a case (ADR-0141): a quote of the reading
  note becomes a kept row of the new class *reading excerpt*, a found
  finding a row of the case's Figures with the source "document" and a link
  back to the reading. Both are copied by value: removing the reading
  changes nothing in a case or in a frozen file.

### Changed

- The Section **Report Scraper** is the **Reading Desk** now, at
  `/assistants#reading-desk`; the Admin label is "Reading Desk model". The
  setting `scraper_model`, the environment variable `SCRAPER_MODEL` and the
  `/scraper/…` run routes keep their names.
- The Reading Desk sends its extraction call once per file: it is not
  repeated automatically after a timeout or an error.
- The audit images of `document_readings` leave out a reading's findings,
  note and search text (ADR-0140), so `audit_log` does not undo a removal.
- **Upgrading:** this release adds migration `b038` (`document_readings`,
  `reading_purges`). Run `alembic -c db/alembic.ini upgrade head` before the
  new version starts.

## [2026.11.0] — 2026-11-18

### Added

- Cases is a working file (ADR-0138, roadmap #078). A case is a question or
  task about the book kept open longer than one conversation: a structured,
  autosaved file — the question or task, where we stand, threads, figures
  with provenance, conversations, open points, decision — over the
  append-only record, which is written only at milestones (opened · handed
  over · waiting set and lifted · decision recorded · closed) and freezes the
  whole file each time; "File as …" on a milestone reopens that frozen
  state read-only, and a closed case reads exactly as it was closed.
- **Where we stand** is composed at render time from the book, the Watch
  Desk and Transactions — the subject now against at opening, linked
  investments with live figures, the counterparty's other funds in the book,
  FX at opening and now, the case's tickets — and is never stored; on a
  closed case it reads "At close" from the last freeze. The program writes
  **system lines** into the record: a finding's subject back within its
  ceiling, a NAV restated, a ticket booked against the case, a Shirley job
  requested and landed.
- A case may **wait** until a date, and wakes on the first tick of that day
  or earlier when the program notices something on its subject; the list
  shows Open · Waiting · Closed · All, Mine and a search over titles, threads,
  figures, conversations and decisions — never over attachment contents.
  Hand-over to another user is a milestone; the decision records its
  options and the chosen one, and a case may record more than one.
- **Keep →** on every Shirley answer and chart and on the Planning Desk's
  result writes it into the active thread or the file in one click; a second
  click chooses another target. Two kept classes are new: a document excerpt
  (passage · page · caption, with the upload) and a generated document
  (Shirley's memo with its sources, editable in place once accepted). Every
  kept row can be removed and the removal undone.
- Shirley reads the file as her brief when docked on a case and has four case
  tools: `list_cases`, `get_case`, `search_cases` (closed cases included —
  the archive as institutional memory) and `case_add`, the platform's first
  writing tool (ADR-0022 `WRITE_INTERNAL`): additive only, scoped to figure ·
  thread · open point · conversation · a line of prose, every write a line in
  the dock with Undo, locked for the turn after web research. From the dock,
  **Summarise into the file** and **Make this a case** produce proposals the
  user accepts item by item; nothing is written until accepted.
- On a voice call Shirley can read cases and, on request, add to one — and
  says what she added and to which case (call addendum rule 4). The call
  prompt changed with it, so the vendor agent is re-provisioned by hash at
  the next call start.

### Changed

- Cases is one Section: the list with its filters, and the case as a
  sub-surface inside the shell (`‹ Cases › CASE-nnnn`, outline left, file
  middle, Shirley docked right). *Recently closed* and *Archive* are the
  Closed filter.
- Legacy record rows of kind `note` and `pin` are read and rendered as before
  and are never migrated (D-CS-M-7); nothing writes them any more. Documents
  attached before this release are listed from the Record and can be kept
  into the file again from the attach composer.
- The sidebar's list fades at an edge while entries lie beyond it, so a list
  longer than the window — Admin with its five Sections on a laptop screen —
  no longer ends without a sign. The scrollbar stays hidden.

### Removed

- The pin dialogs in the chat and on the Planning Desk, the pin-document
  composer and the note and decision composers of the former case detail
  page; their routes are gone. The former stand-alone case page
  (`cases_detail.html`) and the three list sections.
- The **Providers & Credentials** entry under Assistants. It was a pointer to
  Admin → Providers & Credentials and nothing else; the surface itself is
  unchanged and lives under Admin.

## [2026.10.1] — 2026-10-27

### Added

- Shirley takes a live voice call in the web chat (ADR-0137, roadmap #077).
  A vendor-hosted conversation layer (ElevenLabs Agents) carries Shirley's
  persona and knows nothing about the book; every fact comes through one
  read-only tool, `ask_shirley`, which runs an ordinary Shirley turn in the
  user's session and relays the answer — interruption included. The call's
  transcript lands in the chat history with a *Call* chip, answers that needed
  a lookup appear as the usual bubble and chart. Per-tenant opt-in on the new
  **Voice call** Admin card with the tenant's own key; the vendor agent is
  provisioned lazily from a definition in the repository and kept up to date
  by hash. Audio and transcript go to the vendor; the card and handbook §8a
  say so. The browser SDK is vendored and loaded on the first call only.
- The Voice call card loads the vendor's current model list and the account's
  voices on request, behind the Model and Voice fields; deprecated models and
  voices with live moderation (which an agent cannot use) are named but not
  offered. The fields stay free text.
- Shirley's voice messages no longer depend on one vendor (ADR-0136, roadmap
  #076). Speech-to-text and text-to-speech are chosen per tenant and per half
  on the Voice cards: any server speaking the OpenAI audio wire —
  including a local engine on the tenant's own hardware, keyless — ElevenLabs
  natively, or OpenAI until its speech models retire (text-to-speech
  2027-01-06, transcription 2027-02-26). Speech-to-text alone is a supported
  setup; the Voice card shows the state of each half. Telegram voice replies
  are transcoded to Ogg/Opus with the host's `ffmpeg` when a provider delivers
  another container; `ffmpeg` is optional and reported by the installer.
  `docs/deploy/voice-local-engines.md` lists local engines and their licences.
- On/off settings on the Providers & Credentials cards (Voice, Telegram,
  Provider channel) are switches; anything other than `true` / `false` is
  refused on save.

### Changed

- There is no voice provider default any more. A deployment whose `.env` or
  tenant rows name `openai` as provider behaves as before; one that had
  deleted `VOICE_STT_PROVIDER` / `VOICE_TTS_PROVIDER` and relied on the former
  code default finds that half inactive after the upgrade until a provider is
  chosen on the Voice cards or in `.env`. `VOICE_TTS_BASE_URL` is new.
- `/static` is served with `Cache-Control: no-cache`: assets stay cacheable but
  are revalidated on every use, so a redeployed script or stylesheet is live
  on the next page load (an unchanged file costs one 304).
- The voice call's default conversation model is `claude-haiku-4-5` (empty
  **Model** on the Voice call card); it keeps Shirley's character on a call
  more faithfully. Tenants that set a model explicitly are unaffected.
- Shirley's character is stated explicitly in her Soul: a senior-analyst frame
  with institutional portfolio management as home ground and private markets
  as the depth, "Du" in German, no platitudes or lecturing, and next steps only
  where she has the tools to deliver them. The voice-call addendum speaks in
  the first person and treats its capability list as complete, so the call
  agent offers only lookups that exist.
- Assistants opens straight into the conversation with Shirley on the stage;
  the page with the "Open on stage" button is only what lies beneath once
  she is docked or closed. A case's "Consult Shirley" still opens the dock
  with the case named. Navigating from the stage to another view now shows
  that view and moves the conversation to the dock — before, the view
  loaded unseen beneath the stage.
- The Watch Desk briefing runs about half again as long: each part is asked
  for about 60 to 120 words instead of two to four sentences, while a quiet
  check still says so in one sentence. The briefing text box on the Briefing
  view and in the Journal grows to three quarters of the screen height before
  it scrolls.

### Fixed

- The ElevenLabs voice adapter scrubs the tenant's API key from its error
  messages, as the call provider already did; a vendor body quoting the key
  shows `<key>`.
- Two browsers starting a tenant's first voice call at the same moment no
  longer create two vendor agents: first starts are serialised per tenant, an
  agent carrying the definition's name is adopted before a new one is created,
  and a failed session-token mint makes the next start re-read the agent at
  the vendor instead of failing until a restart.
- A disabled on/off row on the Providers & Credentials cards renders as off,
  as the resolver reads it.

## [2026.10.0] — 2026-10-12

### Added

- `AGENTS.md`, the rules file for coding agents, and `docs/glossary.md`, the
  canonical glossary of project terms.
- This changelog.
- The Watch Desk writes a briefing at every check — markets and press against
  the whole book, then what is under observation — kept with the check that
  wrote it and shown on the Briefing with its sources. Watch points can be
  switched on and off per family and set to a sensitivity preset (Quiet,
  Standard, Nervous); switching a quota family off asks first and leaves a
  standing note. The Journal lists every check, silent ones included, by day
  with filters. "Discuss briefing with Shirley" hands a briefing to Shirley in
  place.

### Changed

- Database-backed tests run against their own PostgreSQL container with its
  data in RAM (`compose.test.yml`, port 5433; ADR-0135), never the
  development database. A run migrates it to head by itself, no longer
  empties the development database, and no longer needs a
  `portfoliflow bootstrap` afterwards. Start it with
  `podman compose -f compose.test.yml up -d`.
- The Watch Desk's three views — Briefing, Watch points (the former
  Calibration) and Journal — are drawn from the shared component vocabulary:
  the check clock in the view head with the cadence behind it, the watch list
  with utilisation meters, findings as toned panels with a peer decision set,
  switch-off and retire confirmations inline, and the Journal by day with the
  written briefing beneath each check.
- `docs/roadmap.md` is now a steering document: active work, ranked next
  steps, ideas, decisions against, and a record of what shipped.
- `docs/architecture.md` is reconciled with the code.
- `readme.md` is renamed to `README.md`.
- The AI assistants' runtime prompts moved from `docs/` to `prompts/`.
- CI actions are pinned by commit SHA and watched by Dependabot; the fast tier
  runs on Ubuntu 24.04 (Python 3.11 and 3.13) and macOS 26 (Python 3.13).
- The web server reads its configuration through `WebSettings` instead of raw
  environment variables; an invalid `WEB_MAX_UPLOAD_SIZE_MB` now refuses
  startup.
- The sidebar no longer shows the signed-in e-mail address; it appears as the
  tooltip of the Sign out button. The navigation is the sidebar's scroll
  region and scrolls without a visible scrollbar.
- Charts show the Plotly toolbar only while the pointer is over them.

### Removed

- `CLAUDE.md`, replaced by `AGENTS.md`.

## [2026.09.1] — 2026-09-29

### Added

- A model setting of its own for Shirley's web research (`RESEARCH_MODEL`, or
  per tenant under Admin → Providers & Credentials), resolved per call like the
  other AI functions.

### Changed

- A major overhaul of the user interface: a new application shell and design
  system, one view per Section, and Shirley available beside every view. The
  Transactions Area is the first Area in the new design.
- Simpler setup of the AI assistants and the Telegram bot.

## [2026.09.0] — 2026-09-13

### Added

- The Transactions Area: trade tickets carried from draft through proposal and
  approval to booking, settled against a cash position, with blotter and
  history views and a pre-trade impact preview.
- A recommended-provider list for trade tickets, published as a signed
  directory.

## [2026.08.1] — 2026-08-25

### Added

- A one-line installer (`scripts/install.sh`), including a `--doctor` mode that
  checks the prerequisites and changes nothing.

## [2026.08.0] — 2026-08-16

The initial public release, under the GNU Affero General Public License v3.

### Added

- **Front Office:** a portfolio overview with headline figures and charts,
  per-investment charts, statistics, and portfolio analysis with an efficient
  frontier.
- **Back Office:** strategic asset allocation, benchmarks and attribution, and
  investment-limit monitoring for SAA and AnlV limits.
- **Investor Communication:** the Portfolio Review, for the whole book and for
  single investments.
- **Planning Desk:** cash flow planning and scenario analysis.
- **Watch Desk:** Irene, a background analyst that checks the book on a
  schedule against configurable watchpoints — limits, prices, FX, NAV
  freshness, liquidity and press — and raises findings.
- **Cases:** decision work opened from a finding or by hand, with a timeline,
  pinned documents, scenarios and Shirley excerpts, closed with a note.
- **Assistants:** Shirley, the AI assistant, with read access to the book
  through tools, image input and voice; the Report Scraper for GP quarterly
  reports; web research over curated news feeds.
- **Data:** the Excel import; live market data (Yahoo, OpenFIGI identifier
  resolution, a Bloomberg Desktop API adapter that stays off until validated
  live); a position model for listed instruments; multi-currency books with a
  functional currency per tenant; cash as an asset class.
- **Platform:** multi-tenancy with row-level security; owner, member and
  auditor roles; tenant user management; super-admin operations; scoped
  settings with an encrypted credential vault; a built-in scheduler for the
  periodic checks; a Telegram bot per tenant.
