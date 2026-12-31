# PortfoliFLOW — Roadmap

**Status:** feature-complete since 2026-09-29 — refinement of the existing Areas;
no new Areas and no wholly new functional areas.
**Last updated:** 2026-12-31
**Owner:** Soenke (ProcessReengineer)

This is the steering document for PortfoliFLOW: what is being worked on, what
comes next and in which order, which ideas are on file, what was decided
against, and what has shipped. It records no history — that lives in git and in
[`CHANGELOG.md`](../CHANGELOG.md). Design and rationale live in the ADRs
([`docs/adr/`](adr/README.md)); on any conflict, **the ADR wins**. Terms follow
[`docs/glossary.md`](glossary.md).

**How to read it.**

- Items carry a flat running number (`#001`, `#002`, …) that never encodes the
  bucket and is never reused. **Next free ID: `#107`.**
- An ID sits in exactly one bucket. An item that shipped in part stays where its
  remaining scope is, and its block says what shipped; the Shipped record lists
  items with nothing left. Where a finished item left a separate remainder,
  that remainder is an unnumbered idea naming its origin.
- **Active** is in progress now. **Next** has two parts: a ranked list, whose
  order is the priority, and a stock of items that are decided but not yet
  ranked; an item of the stock gets its rank by an owner decision. A paused
  item stays in the ranked list and says so in its title. **Ideas** are unprioritised
  future directions; an idea becomes an item in Next only by an owner
  decision, and a new Area or a wholly new functional area is not taken up
  while the feature-complete principle holds.

---

## Release plan

One theme per release (owner decision, 2026-12-28). The items stay in their
buckets below; this table only says which release they belong to.

| Release | Theme | Items |
|---|---|---|
| January 2027 | Agents: Shirley takes on a task and hands in the result | #089 |
| February 2027 | Reporting: the review explains what moved and why | #046, #106, #001 |
| The release after | From the document to the book | #096 |

The small points from the acceptance walk of 2026-12-28 go into the January
release.

---

## Active

### #025 — Hosted deployment (Hetzner)

- **Purpose:** a production instance for the first users other than the owner.
  The local installer (ADR-0124) does not cover it.
- **Shipped so far:** the platform database role (ADR-0143): the web process
  reaches its cross-tenant paths as `portfoliflow_platform` and needs no
  superuser credential, with `portfoliflow create-platform-role` for a
  database that already exists; and the hosted deployment pack
  ([`docs/deploy/hosted-deployment.md`](deploy/hosted-deployment.md)):
  Postgres as a podman Quadlet unit, the web unit, the two environment files
  and the `portfoliflow-admin` wrapper, a Caddy site block with named tenant
  hosts (tenant routing is by subdomain), a fail2ban jail for failed logins,
  encrypted backups with a restore check, and a health monitor. CI runs the
  fast tier on Python 3.14 as well. Test tenants (HS-5):
  `portfoliflow import-existing-portfolio` imports a workbook into a
  tenant as its owner, through the import the web route uses
  (`services/workbook_import.py`); the guide's "Adding a tenant" is one
  checklist from the choice of subdomain to the login, and the handbook
  carries the first-steps text for a tester (§3a).
- **Remaining:** the first walk of the guide on the server (bring-up, restore,
  monitor, upgrade rehearsal); then automatic deployment (CD), an application
  container, on-demand TLS or a wildcard certificate, and narrow grants for
  the platform role (the successor ADR-0143 names).
- **ADR:** ADR-0143. **Depends on:** #015 (shipped).

### #089 — Agents: background Shirley jobs landing in a case

- **Purpose:** a multi-step ask ("prepare the general meeting of fund X") runs
  longer than a chat turn; the person's next turn waits behind it, and results
  live only in the ephemeral chat history. An agent takes the task over, works
  through it in the background and hands in a result.
- **Decided (owner, 2026-12-28):**
  - The result lands in a case as a proposal package, accepted item by item
    (ADR-0138 §8). An agent proposes; it never writes into the working file.
  - The turns a person can run at the same time are limited to about four,
    split as they like: a live conversation, work in a case, two agents. A
    limit per tenant stands beside it.
  - Agents are visible and under control: which one works on what, since when
    and at which step, a look at what it has done so far, and a stop. A
    changed ask is a stop and a new start.
- **Shipped so far (strands AG-1 and AG-2 — nothing a person can start
  yet).** The record and the rules (AG-1): the decision of record (ADR-0152);
  the record of a job and its steps
  (`agent_jobs`, `agent_job_steps`, migration `b040`) with a repository that
  owns the state machine; a turn key that names a job, so a job's work steps
  neither wait for their owner's live turn nor hold it up; the machine's and
  the tenant's limit (`AGENT_CONCURRENCY_LIMIT`, `AGENT_JOBS_PER_TENANT`) and
  the limits of a person and of one job as named constants; admission from
  counts alone — run, queued with its reason, or refused; the tenant's
  switch `agents.enabled`, on unless set to `false`, on the Admin card and
  marked dormant there. The loop (AG-2), a service of `services/agents/`
  without a route: the start with its refusals; the queue of the web process;
  one job's four stages up to the landing of its package on the case; the
  limits; the usage per step and per job; the stop; the walk that ends what
  a restart interrupted; the `job_ended` line. No live model has worked a job
  yet. The decisions of both strands:
  `docs/concepts/agents-build-decisions.md`.
- **Remaining, in order:** the surface (AG-3: the Section *Agents* under
  Assistants, the record view, the case's line, the stop); the start (AG-4:
  the two gestures, *Run again*, and last, starting by word); a tool by which
  Shirley tells what an agent is doing and what it found (AG-5, after a
  decision of record of its own).
- **ADR:** ADR-0152; ADR-0138 §8 (landing contract), ADR-0144, ADR-0022.
- **Depends on:** #071 (shipped), #078 (shipped; the landing place).

### #070 — UX overhaul and user manual

- **Purpose:** bring every Area to one consistent, calmer interface — one
  Section per view, intent first, Shirley dockable in every view — and write the
  user manual on top of it.
- **Shipped so far:** the shell, design tokens and component layer (A-0), the
  Transactions Area as the pilot (A-1), the Watch Desk on M-WD-1 v2 (A-6:
  Briefing, Watch points, Journal; seven families added to the vocabulary) and
  Cases (A-3: the Section built on the pf vocabulary by #078, accepted with it
  on 2026-11-18).
- **Remaining, in order:** A-2 Back Office, A-4 Admin and My settings, A-5
  Front Office and the shell, A-7 Assistants, A-8 Planning Desk; then the
  user manual. Investor Communication has one Section, the Portfolio Review,
  and is brought to the standard with that Section's restructure (#046), not
  in a strand of its own.
- **ADR:** ADR-0134 (Section as one view); conventions in
  [`docs/ux/ui-standards.md`](ux/ui-standards.md).
- **Depends on:** none; A-6 shipped 2026-10-10 on #069.

---

## Next

**Ranked** — the order is the priority.

| Rank | ID | Title | ADR |
|---|---|---|---|
| 1 | #046 | Portfolio Review restructure | — |
| 2 | #106 | Explained changes: what moved and why | ADR-0139 |
| 3 | #001 | Portfolio Review PDF export and detail areas | ADR-0073 §5, ADR-0020 |
| 4 | #096 | Reading Desk as a data source for the book | ADR-0139, ADR-0092 |
| 5 | #065 | openai SDK 3.x migration | — |
| 6 | #066 | Installer: `--doctor` re-resolves the engine | ADR-0124 §1.1 |
| 7 | #064 | Provider retry policy in the tick | ADR-0091, ADR-0125 |
| 8 | #035 | DataStore decommission | ADR-0094 §5 |
| 9 | #041 | Functional-currency identifier renames (`*_eur`) | ADR-0099, ADR-0101 |
| 10 | #019 | Limit-set editing | ADR-0055–0057 |
| 11 | #063 | Market-data trading-hours awareness | ADR-0125 |
| 12 | #042 | Live FX-rate supply | ADR-0099 §5, ADR-0091 |
| 13 | #101 | Reading Desk: write each reading as its file completes | ADR-0139 |
| 14 | #036 | Bloomberg live smoke | ADR-0090 – ADR-0093, ADR-0096 |
| 15 | #102 | Preqin connector | ADR-0090 – ADR-0093, ADR-0096 |
| 16 | #103 | SimCorp Dimension connector | — |
| 17 | #007 | Investment sub-class field | — |
| 18 | #031 | Sample-data fidelity follow-ups | ADR-0081 |
| 19 | #067 | Provider channel Stage B: directory, relay, portal (paused) | ADR-0129 |

**Not yet ranked** — decided items, in ID order. Each gets its rank by an owner
decision when it is taken up.

| ID | Title | ADR |
|---|---|---|
| #074 | Register default AI tools from the composition root | — |
| #075 | Speed up the example-portfolio roundtrip test | — |
| #079 | FX-rate series read tool for Shirley | — |
| #080 | Manager view | — |
| #081 | `nav_move` watch family for reported investments | ADR-0116 annex |
| #082 | Press review per investment or manager | ADR-0022, ADR-0023 |
| #083 | Document input for Shirley | ADR-0022, ADR-0023, ADR-0139 |
| #084 | Reading room | ADR-0139 §10 |
| #085 | Reading Desk: monthly-letter profile | ADR-0139 |
| #086 | Stated-vs-book performance reconciliation | — |
| #087 | Prospective-commitment impact | ADR-0104 |
| #088 | Hedge ratio and currency exposure per fund | — |
| #090 | Generated briefing documents | ADR-0073 §5 |
| #091 | Dictated conversation notes | ADR-0136 |
| #100 | Remove the deprecated environment bot-token path | ADR-0112 |
| #104 | View-model layer for the large route modules | — |
| #105 | Split the investment import service | — |

### #046 — Portfolio Review restructure

- **Purpose:** show the whole book hierarchically, with no filter interaction:
  the portfolio aggregate, then one aggregate per sub-asset class, then each
  investment. The six-tile layout goes: it looks like a first version and
  shows figures without telling their story (owner, 2026-12-28).
- **Remaining:** everything, a concept with a mockup first — what takes the
  place of the six tiles, a reporting period the reader chooses instead of a
  single as-of date, and the place of the commentary (#106) at each level.
  Aggregation reuses the converted review seam server-side
  (`investment_ids`). A short surface ADR at kickoff. The rebuilt Section is
  also Investor Communication's part of the UX overhaul (#070): it is built
  on the pf vocabulary and closes the Area's row of the acceptance checklist
  in [`docs/ux/ui-standards.md`](ux/ui-standards.md).
- **Depends on:** #013 (shipped). Starting basis for #047.

### #106 — Explained changes: what moved and why

- **Purpose:** a chart shows that a figure moved, not why. A short text joins
  the two sources PortfoliFLOW already has: the book gives the movement, the
  Reading Desk the reason — "the NAV of fund A rose by 10 % in the period;
  the quarterly report names the revaluation of company B".
- **Decided (owner, 2026-12-28):** no commentary that repeats what the reader
  sees in the chart; the period is chosen, not fixed to the time since the
  last sign-in.
- **Remaining:** everything, with a decision of record. The movement is
  computed, not written by the model, and separates payments from valuation:
  a NAV that rose because of a capital call has gained nothing. The reason
  comes from the readings assigned to the investment; the quarterly profile
  has fields for material valuation changes, new investments and exits. Each
  reason names its reading and page, as the model read them (#097). To
  settle: what the text says when no reading covers the period, whether it is
  stored, and whether an agent (#089) writes it.
- **ADR:** ADR-0139 for the readings; one of its own at kickoff.
- **Depends on:** #095 (shipped), #046 for the surface. #093 would take the
  explanation down to the portfolio companies, #045 separates the currency
  effect.

### #001 — Portfolio Review PDF export and detail areas

- **Purpose:** turn the review into a report an investor can pull at any time,
  exportable as PDF, with detail areas and reproducible snapshots.
- **Remaining:** PDF export over the existing bundle contract (server-side
  Plotly via `kaleido`, ADR-0073 §5); detail areas; branding with the tenant's
  logo and colours. PDF vs. HTML with print CSS is still open.
- **ADR:** ADR-0073 §5; ADR-0020 (Proposed — the three-layer reporting design).
- **Depends on:** #046. #090 names this item's export path.

### #096 — Reading Desk as a data source for the book

- **Purpose:** a reading holds the NAV and the cashflows a GP document
  states, but nothing of it reaches the book — #095 writes no book table,
  and the PM types the figures in by hand. As long as that is so, the book is
  only as current as the last workbook or the last typing.
- **Direction (owner, 2026-12-28):** the way into the book starts at the
  document, which every tenant receives, not at a connector per bookkeeping
  system. GP mails are forwarded to an address of the tenant's own; the
  Reading Desk reads the attachment and turns it into a booking proposal with
  source and page; one person checks, a second releases. Downstream systems
  get a neutral export file.
- **Remaining:** a decision of record, then the build, in slices that can
  ship one by one: the proposal from a reading, the release by a second
  person, the mail intake, the export. To settle:
  - the booking object. Capital calls and distributions are ordinary
    cashflows, not trade tickets (ADR-0128, R-3), so the ticket flow does not
    cover them; whether the cash position moves with the booking.
  - the release. Trade tickets record who proposed and who approved, but one
    person may be both; nothing enforces two people yet.
  - the mail intake. Nothing receives mail today: which senders count, how an
    attachment from outside is handled, and what a local installation does.
  - provenance (`ingest_origin`), conflicts with values already in the book,
    and precedence beside the Excel import, Yahoo Finance and Bloomberg.
  - bank details stay excluded (ADR-0139): a proposal books, it does not pay.
- **ADR:** ADR-0139 (no book writes in v1); ADR-0092 for `ingest_origin`
  and the Excel precedence; ADR-0128 for the approval columns.
- **Depends on:** #095 (shipped).

### #065 — openai SDK 3.x migration

- **Purpose:** lift the `openai<3` bound in `pyproject.toml`, which is a freeze,
  not a fix: 3.x moved its HTTP layer to `httpx2`, which the test doubles do not
  intercept.
- **Remaining:** move the LLM and voice clients to 3.x and the test doubles off
  transport-level `httpx` mocking; then remove the bound.

### #066 — Installer: `--doctor` re-resolves the engine

- **Purpose:** `scripts/install.sh --doctor` resolves the container engine by
  precedence again instead of using the one chosen at install time, so on a host
  with both engines it can inspect the wrong one.
- **Remaining:** persist the resolved engine in `.env` at install time; doctor
  reads it before falling back to precedence.
- **ADR:** ADR-0124 §1.1.

### #064 — Provider retry policy in the tick

- **Purpose:** a transient provider failure (timeout, rate limit, 5xx) costs an
  investment its whole refresh round; ADR-0091 assigned retries to the tick and
  none were built.
- **Remaining:** bounded retries with backoff for `ProviderFetchError`, never
  for `IdentifierNotResolvableError`; per investment, inside the existing
  failure isolation.
- **ADR:** ADR-0091 (assignment), ADR-0125 §Consequences.

### #035 — DataStore decommission

- **Purpose:** retire the in-memory DataStore complex left behind by the Qt
  sunset (`core/data_store.py`, `core/persistent_data_store.py`, the
  DataStore-bound report engine and its module shells).
- **Done:** the Shirley-facing slice (ADR-0149): the four DataStore tools,
  the DataStore source of `generate_chart` and
  `services/results_serialization.py` are gone, and no prompt names the
  store.
- **Decided:** the DataStore is retired, will not come back, and no part of it
  stays in use (owner, 2026-12-23).
- **Remaining:** about 5,800 lines: `services/reporting/` (3,600), the module
  shells under `modules/` (1,700) and the two DataStore modules (450). First a
  short ADR scoping the removal; its open question is the `modules/` registry,
  which the web surface does not consult: keep it as a record of the Areas, or
  retire it together with step 2 of "Adding a module or a view" in
  `AGENTS.md`. Then move out of `services/reporting/` what the application
  still imports from it — `compute_irr` (three importers) and
  `attributes_partition.py` (the workbook extractor); relocate `load_excel`
  off the DataStore path; drop `data_store_entries` by forward migration;
  re-check the `matplotlib` / `squarify` dependencies.
- **ADR:** ADR-0094 §5, ADR-0149. **Depends on:** #001 confirming the bundle-based render
  path needs no DataStore.

### #041 — Functional-currency identifier renames (`*_eur`)

- **Purpose:** values and labels are in the tenant's functional currency, but
  DTO fields and template keys still say `_eur`.
- **Remaining:** one pure rename `*_eur` → `*_functional` across DTOs and the
  context keys built from them, with no behavioural change in the same diff.
  (The `portfolio_aum.aum_eur` column is gone since migration `b030`.)
- **ADR:** ADR-0099 §Follow-ups, ADR-0101 §3; ADR-0044 as rename precedent.

### #019 — Limit-set editing

- **Purpose:** investment-limit monitoring is live read-only at
  `/back-office#limits` (engine, Excel import and surface shipped 2026-05-20);
  limit sets can still only change through the workbook.
- **Remaining:** an edit mode for limit sets — validation, historisation by
  `effective_from` (limit sets stay immutable), audit trail.
- **ADR:** ADR-0055, ADR-0056, ADR-0057.

### #063 — Market-data trading-hours awareness

- **Purpose:** at sub-hourly cadence a tenant spends provider calls all night
  and weekend re-reading prices that cannot change.
- **Remaining:** skip intraday price fetches outside the instrument's exchange
  session; needs an exchange-calendar source and a per-identifier session
  lookup. Concept decision at kickoff (calendar source, where the skip is
  enforced, effect on `last_run_at`).
- **ADR:** commissioned by ADR-0125 §Consequences. **Depends on:** #036.

### #042 — Live FX-rate supply

- **Purpose:** FX rates enter only through the workbook; a missing pair blocks
  conversions and the Planning Desk by design (no silent 1:1 fallback).
- **Remaining:** an `fx_rate` series kind, capability entry and adapter —
  ECB SDMX preferred; decide how a rate series is keyed, since a currency is not
  a security. `FxRateRepository.upsert_live` is already waiting.
- **ADR:** ADR-0099 §5, ADR-0091, ADR-0092. **Depends on:** #036. #079 is the
  read-tool sibling.

### #101 — Reading Desk: write each reading as its file completes

- **Purpose:** the readings of a run are written when the whole run returns
  (RD-D-23). A stop of the process waits up to 90 seconds for a run in
  flight (#098); a run that outlasts the wait, or a crash, loses every file
  the run had already read, though each of them was paid for.
- **Remaining:** write a reading when its file completes, so that a stop or
  a crash loses at most the file in flight; what a run written in part means
  for the run's stream and for dedup. Changes RD-D-23 and needs a decision
  of record for it.
- **ADR:** ADR-0139 §5. **Depends on:** #098 (shipped).

### #036 — Bloomberg live smoke

- **Purpose:** Live Data Import is built (identifiers, provider port and
  adapters, live-ingest contract with Excel precedence, trigger and tick,
  provider-native fund identifiers). The Bloomberg Desktop-API adapter is
  validated against fixtures only and ships `enabled: false`.
- **Remaining:** one live run against an entitled Terminal — install `blpapi`,
  enable the adapter, run a tenant-scoped manual tick. Operator-gated.
- **ADR:** ADR-0090 – ADR-0093, ADR-0096.

### #102 — Preqin connector

- **Purpose:** private-markets reference data from Preqin, for the funds in
  the book and for questions that come up in a conversation with Shirley:
  where a fund stands against its peers, which cash flows Preqin projects for
  it, which comparable funds are raising at the same time. Today `preqin` is
  an identifier scheme only (ADR-0096); nothing reads from Preqin.
- **Remaining:** everything, the concept first — which queries, where the
  connector sits (an adapter behind the provider port of Live Data Import, a
  read tool for Shirley, or both), and a tenant's own API key under Admin →
  Providers & Credentials. No API key is at hand: the build is verified
  against fixtures and finished on a live key when a tenant needs it, as for
  #036.
- **ADR:** ADR-0090 – ADR-0093 and ADR-0096 for the port and the identifier
  scheme; a decision of record of its own at kickoff.
- **Depends on:** none. Takes the Preqin adapter out of the idea
  "Market-data breadth".

### #103 — SimCorp Dimension connector

- **Purpose:** a data connector to SimCorp Dimension, the investment
  management system many institutional investors keep their book in. What it
  is to carry is part of the concept.
- **Remaining:** a feasibility check first — which interface SimCorp
  Dimension offers a third party, under which licence, and what a tenant's IT
  has to open; then the concept: what the connector carries (positions,
  transactions, valuations), in which direction, and how it stands beside the
  Excel import. No access is at hand.
- **Depends on:** none.

### #007 — Investment sub-class field

- **Purpose:** the workbook's "Investment Sub-Class" row (e.g. "Small Cap
  Europe") is discarded on import; the database has no field for it.
- **Remaining:** a nullable column by migration, the extractor reading it, and
  the investment headers showing `{Name}, {Asset class}, {Sub-class}`.

### #031 — Sample-data fidelity follow-ups

- **Purpose:** accepted imprecisions of the liquid-archetype sample data.
- **Remaining:** regenerate the showcase bonds with ex-distribution drops and
  re-verify the two intentional SAA breaches; re-examine the `credit` alias
  against real manager labels; historise equity sector and region composition;
  route listed funds to the total-return surface instead of private-markets
  multiples. (Cash treatment is settled by ADR-0100 and ADR-0103.)
- **ADR:** ADR-0081.

### #067 — Provider channel Stage B: directory, relay, portal (paused)

- **Status:** paused since October 2026. No release since has carried the
  directory publication, and the record names none for it (B-D-24, addendum
  of 2026-10-27). The item resumes by an owner decision.
- **Purpose:** the operated half of the provider channel — the signed directory
  published on portfoliflow.com, a zero-knowledge relay, a provider portal, and
  the instance-side arming of the Stage A contract.
- **Shipped so far (stage B-1):** the publishing-key ring, directory
  verification by key id, the `provider_channel.enabled` setting, the
  `x25519-sealed-box` export contract, and the directory fetch/cache client
  with the `directory-refresh` / `directory-status` commands.
- **Remaining:** the B-1 instance side (the `enabled` switch's consumer, the
  refresh timer and gesture, the directory panel, the suggestion filter and
  the export gesture), then B-2 relay and B-3 portal; the `engagements` object
  last and droppable. Test providers only; real providers are the named
  successor "Stage B.1"; no remuneration mechanics (Stage C is legal-gated).
- **Before it resumes:** the signed `directory_version 1` was never published
  and its validity ended on 2026-12-09, so the first publication signs
  `directory_version 2` (B-D-24). The successor key `portfoliflow-2027-01`
  takes over on 2027-01-01 (B-D-16) and is already in the key ring: decide
  which key signs the first publication, and check how the ring treats a
  document signed by the earlier key after that date.
- **ADR:** ADR-0129; decisions of record in
  [`docs/concepts/provider-channel-stage-b-decisions.md`](concepts/provider-channel-stage-b-decisions.md).
- **Depends on:** #061 (shipped).

### #074 — Register default AI tools from the composition root

- **Purpose:** removes the last sanctioned lazy import
  (`_register_default_tools`, Q-CL-D-9).
- **Remaining:** move the default-tool registration to the composition root.
  The order of the six imports is the order in which the model is offered the
  tools; keep it, and keep the fence that stops ruff from sorting them until
  the order is stated some other way.

### #075 — Speed up the example-portfolio roundtrip test

- **Purpose:** `test_example_portfolio_roundtrip_lands_investments_and_limits`
  takes more than six minutes — DB import, not parsing (Q-CL-D-16). Two web
  tests import the same workbook and take as long or half as long:
  `test_web_import_persists_limits_and_anlv` and
  `test_upload_endpoint_persists_benchmarks_when_sheets_present`. Together the
  three took 17 minutes on 2026-12-27.
- **Remaining:** a slow marker or a smaller fixture, for all three.

### #079 — FX-rate series read tool for Shirley

- **Purpose:** Shirley cannot read an FX-rate series; `fx_rate` is used only
  inside conversions. "Lay USD/EUR beside this fund" is not answerable.
- **Remaining:** one read tool over `FxRateRepository` returning a dated
  series for a pair, chartable as a second series by `render_chart`.
- **Depends on:** none; #042 is the supply-side sibling.

### #080 — Manager view

- **Purpose:** `manager_name` is free text on the investment and nothing
  aggregates by it; "how have this GP's funds developed?" is a per-fund
  exercise today.
- **Remaining:** a manager-level read over the book — funds, vintages,
  commitments, NAV, exposure, multiples — as a Shirley tool first; a Front
  Office surface later. Decide whether `manager_name` is normalised or matched
  as is. A consumer of the Reading Desk's readings (#095), which carry the
  manager as read and as assigned.

### #081 — `nav_move` watch family for reported investments

- **Purpose:** a sharp NAV move on a reported (non-priced) investment is not a
  finding; the `price` family watches instrument prices only.
- **Remaining:** a `nav_move` family over `InvestmentNav` in badness units like
  `price`, with its own watchpoint shape, Approaching/Triggered rendering and
  briefing mention.
- **ADR:** an ADR-0116 annex.

### #082 — Press review per investment or manager

- **Purpose:** the web research tool searches the curated feeds over a short
  window for a free query; a press review on one fund or manager over a longer
  period is not a first-class ask.
- **Remaining:** scope the query to an investment or manager, allow a longer
  window, return the review in a shape a case can keep.
- **ADR:** ADR-0022, ADR-0023 (Fetcher discipline unchanged).

### #083 — Document input for Shirley

- **Purpose:** the chat composer accepts images only; a PDF (a GP special
  report, a PPM page) cannot be handed to Shirley.
- **Remaining:** document attachments in the chat with the Fetcher discipline
  for untrusted documents (summary wrapped as external content, never the raw
  text in the agent's context), excerpt by page, size and type caps. The
  Reading Desk (#095) is meant as its pipeline — door 3 of
  [`docs/concepts/reading-desk-concept.md`](concepts/reading-desk-concept.md):
  the document is read into a reading, and Shirley sees the reading, never
  the raw text.
- **ADR:** ADR-0022, ADR-0023; ADR-0139 for the reading. Takes up document
  reading in the chat; the due-diligence support itself stays with #003.

### #084 — Reading room

- **Purpose:** due diligence means many documents; a case can hold attachments
  but nothing reads them.
- **Remaining:** a bounded, case-scoped document set Shirley reads on request
  and answers questions over; results land in the case as excerpts and
  figures. No DMS semantics — no folders, versions or content-search surface;
  large sets go through an extraction pipeline, and the Reading Desk (#095)
  is that pipeline: one reading per document, by document-type profile.
  "Read" on a case attachment starts here: door 2 of #095, dropped from v1
  on 2026-11-29 (RD-D-18, RD-D-30), joins #083 and #084. The reading is
  written like any other and proposes the case's linked investment when the
  case links exactly one. A build finds `compose_reading` and
  `write_readings` writing `origin` and `case_attachment_id` as constants;
  the column, its `ON DELETE RESTRICT` key and the tombstone rule exist
  since migration `b038`.
- **ADR:** ADR-0139 §10. **Depends on:** #083, #078 (shipped),
  #095 (shipped).

### #085 — Reading Desk: monthly-letter profile

- **Purpose:** the Reading Desk's first profiles are the quarterly report,
  the capital call or distribution notice, the pitch deck or PPM, and
  "other" (#095); a monthly letter has no profile of its own. The narrative
  highlights this item first asked for are taken up by the reading note of
  #095.
- **Remaining:** a monthly-letter profile beside the four; a per-fund "last
  two months" read for #090.
- **ADR:** ADR-0139 §3. **Depends on:** #095 (shipped).

### #086 — Stated-vs-book performance reconciliation

- **Purpose:** the book computes rolling TVPI/DPI/RVPI and IRR per investment;
  laying a GP's stated figures beside ours as of one date, and naming the
  usual reasons for a gap, is manual.
- **Remaining:** a comparison helper over the existing series plus typed
  stated figures (gross/net, as-of, FX, subscription line, fee timing as the
  named candidates); a Shirley tool and a Figures-row shape for #078.

### #087 — Prospective-commitment impact

- **Purpose:** how a new fund would change SAA, AnlV headroom and liquidity is
  the question behind every re-up; the impact panel covers order tickets only
  and `get_saa_hypothetical_comparison` covers SAA only. The U-NEW impact was
  the named fast-follow of the Transactions track and never became an item.
- **Remaining:** U-NEW impact in the impact panel; a hypothetical commitment in
  the plan world; the three lenses as for order tickets.
- **ADR:** ADR-0104; the impact-panel decisions of the Transactions track.

### #088 — Hedge ratio and currency exposure per fund

- **Purpose:** a fund's reported hedge ratio and currency exposure are not data
  points; the gap between USD and EUR performance of a hedged fund cannot be
  attributed.
- **Remaining:** hedge ratio per fund and period as reported data (candidate:
  `type_specific_data`), shown on the investment and readable by Shirley.
  Ties into #045.

### #090 — Generated briefing documents

- **Purpose:** Shirley's output is chat prose; a composed memo — per fund:
  highlights, figures, charts, press — as an editable, exportable artefact does
  not exist.
- **Remaining:** a generated-document artefact kept in a case, PM-editable
  after acceptance, with its sources; export to PDF over the #001 path.
- **ADR:** ADR-0073 §5 for the export path. **Depends on:** #078 (shipped), #085, #089.

### #091 — Dictated conversation notes

- **Purpose:** notes after a call are typed; the voice chain already
  transcribes.
- **Remaining:** dictate into a case's Conversations through the
  speech-to-text port; the transcript lands as a note draft the PM edits.
- **ADR:** ADR-0136. **Depends on:** #078 (shipped).

### #100 — Remove the deprecated environment bot-token path

- **Purpose:** `TELEGRAM_BOT_TOKEN`, `TELEGRAM_ALLOWED_USER_IDS` and
  `SHIRLEY_BOT_TENANT_SUBDOMAIN` are a deprecated, single-tenant way to run
  the Telegram bot beside the per-tenant tokens of the credential vault.
  Since #072 the environment token serves only when it is bound to a tenant;
  the path itself still ships in `2026.12.0`.
- **Remaining:** remove the three variables, the environment-token
  dispatcher and its fallbacks from `bot/` and the web lifespan; say in the
  CHANGELOG how an instance moves its token into the vault.
- **ADR:** ADR-0112. **Depends on:** #072 (shipped).

### #104 — View-model layer for the large route modules

- **Purpose:** "the route is glue" does not hold in five modules: `cases.py`
  (6,300 lines), `transactions.py` (5,660), `chat.py` (4,650), `watch_desk.py`
  (4,340) and `planning_desk.py` (3,320). They hold no database logic; what
  fills them is building the context for the templates, in single functions of
  up to 680 lines (`_derived_context` in `transactions.py`).
- **Remaining:** decide where a view model lives (`web/views/<area>.py`, or a
  presentation module in the Area's service package), then move one Area per
  prompt with no change in behaviour, starting with the Area that changes
  next. For Cases this includes splitting `web/routes/cases.py` along the
  working file's sections, until now an idea of its own from #078.
- **Depends on:** none.

### #105 — Split the investment import service

- **Purpose:** the path every new tenant takes first is the hardest to change:
  `services/investments/investment_service.py` has 5,020 lines, 780 of them in
  one function (`transform_upload_to_investments`), and
  `services/data_normalization/investment_extractor.py` has 3,300.
- **Remaining:** characterise first — the example-portfolio roundtrip exists,
  the rarer sheets need the same — then split both by sheet family, one family
  per prompt, with no change in behaviour.
- **Depends on:** #075 first: every step runs the roundtrip.

---

## Ideas

Unprioritised. One paragraph each; none is scheduled.

**#003 — Due-diligence support.** Real support for the due diligence of a
prospective fund commitment (PPMs, LPA drafts, track record, key-person
clauses), with a concept and a scope of its own that are still to be worked
out. The Reading Desk (#095) does not deliver it: it keeps readings of
documents on funds held or directly related and has no pipeline, deal object
or data-room workflow (ADR-0139, Non-goals). #083 and #084 take up document
reading in the chat and in a case; the due-diligence support itself stays
here.

**#017 — Shirley: code generation and execution.** Shirley writes a Python or
charting snippet that runs in a sandbox with a library allowlist, under a
per-user trust setting and an audit log.

**#018 — Shirley: full app control.** Shirley operates every function of every
Area through tools, never beyond what the user may do. Carries the remainder of
#015: role-bound tool trust (the per-role overlay ADR-0022 names as a
follow-up) only has a subject once Shirley has write tools — today one is
registered, `case_add` (ADR-0138 §10), scoped to a case's working file and
additive only.

**#020 — Shirley: analysis reads, phase 2.** Deterministic read tools for the
remaining surfaces a user sees — portfolio review, benchmark comparison,
efficient frontier (portfolio overview and SAA configuration exist). Carries the
remainder of #022: a tenant-scoped dataset context and explicit negative hints
in the system prompt. ADR-0070 (Proposed, stub).

**#021 — Persistent analysis results.** A tenant-scoped store for run-bound
results, with trust and source kept on re-read. The Report Scraper's half is
taken up by #095: ADR-0139 supersedes the ADR-0071 stub and keeps readings in
a purpose-built table, not a generic store. What stays here is persistence
for any other run-bound result, each with its own decision (ADR-0139 §12).

**#023 — Forward limit forecast.** Project limit utilisation forward on the
plan world. The Takahashi–Alexander generation for plan-less funds shipped
2026-07-17 (ADR-0105); the forecast itself is the open half.

**#032 — Regulatory reporting pre-fill.** Pre-filled, plausibility-checked
drafts of the quarterly BerVersV returns for AnlV-regulated investors, from the
AnlV classification, NAVs and the limit engine already in place — a pre-fill,
not a system of record. Needs a book-value path and an asset-pool split.

**#045 — FX / asset-return attribution.** Split a functional-currency return
into asset performance and currency effect. ADR-0102 §1.

**#047 — Investor report.** Define the investor report as a product artefact —
content on the #046 hierarchy, periodicity, audience, commentary, branding,
format — before building it. Expected to converge with #001.

**#060 — Watch Desk Area switch.** Let a tenant switch the whole Watch Desk Area
off, not only its beat or single families (#069); needs its own ADR on what
happens to existing findings and cases.

**#068 — Tenant-local provider entries.** Tenant-maintained provider lists with
no directory involved; changes the provider channel's trust model. ADR-0129 §1.

**Scenario regimes (from #034).** Timing beyond an immediate shock (ramp, lag,
decay), rate and duration shifts, spreads, default and recovery; named scenario
sets; access from Shirley and Irene.

**Synthetic unitisation (from #038).** Unitised valuation for private-markets
positions, specified and deferred in ADR-0097 §8.

**Watch Desk families (from #057).** Class-level price selectors, book-derived FX
pair sets, a configurable price direction, and a pacing family after #023.

**Market-data breadth (from #036).** FIGI persistence, the weight-DTO successor
ADR, a capability-based live-eligibility rule, a PitchBook adapter,
credentialed Bloomberg variants. The Preqin adapter became #102.

**Limits surface extras (from #019).** PDF export of the limits view and a
drill-down from asset class to investments.

**Course-hold assistance.** Irene assessing the consequences of a deviation
against the plan; a thinking record in
[`docs/concepts/course-hold-assistance.md`](concepts/course-hold-assistance.md),
not before #023.

**Workflow linting.** Lint the GitHub Actions workflows with `actionlint` and
`zizmor`; needs tool installs.

**Underwater tile successor.** Replace the listed-equity "Underwater" drawdown
tile (Tile 2 of the triplet, ADR-0082) with a chart carrying more meaningful
information while keeping its basic optics (filled area against the zero
line); inspiration from Bloomberg-style terminals. Deferred from the
pre-release polish of `2026.10.0`; needs a short concept note before a build
prompt.

**Content-Security-Policy (from #025).** A Content-Security-Policy with
nonces for the web surface. The templates carry inline scripts and inline
style attributes, so a policy needs a nonce on each or their removal first;
the hosted instance sets only the basic security headers at the reverse
proxy.

**Reserved subdomains on a hosted instance (from #025).** With tenants
directly under the domain, tenant subdomains share one namespace with every
other host there. Extend the reserved list beyond `admin`, `www` and `api`
(mail, status, docs and the like), or make it configurable, before people
other than the owner choose tenant names.

**Reading Desk hardening: what stays (from #098).** The bank-detail filter
is best effort and stays so: its module documents what it does not catch,
and that is a recorded limit, not a guarantee. One retry of the extraction
call before a response arrives is not built; it is taken up if real use
shows transient failures.

**Reading Desk stream: late disconnect (from #071).** A typed chat turn
gives up its place as soon as its tab is closed; the Reading Desk's run
stream can see a closed tab up to about 15 seconds late (ASGI spec 2.4),
and a run may start one further file in that time. What was read is written
either way (RD-D-23). The chat's watcher is interwoven with its own stream
and cannot be reused as it is.

**Exception text inside tool bodies (from #098).** The registry no longer
puts a tool's exception text into the answer the model reads (D-HS-4-11),
but three places in tool bodies still do it themselves: one in
`services/tools/analysis_tools.py` and two in
`services/tools/chart_tools.py`. Changing them changes strings the
model sees in three tools; search the tests for the flowing text first.

**"Superuser" names in the Telegram bot (from #098).** `bot/telegram_bot.py`
logs "no superuser URL was injected", and its `superuser_url` /
`_bot_superuser_url` names are older than ADR-0143 clause 2, which made the
platform role the bot's cross-tenant connection. A candidate for the
post-release clean-up prompt.

**Changing one's own password (from #025).** An owner can reset their own
password in the user list (ADR-0121 §4.5), without entering the current
one; a member cannot change theirs at all. A signed-in user's own
"change password" — current password, the existing password policy, the
sessions handled as the reset handles them — is the missing piece once
people other than test-account owners sign in. Due before the first real
tenants, who come at the end of January 2027 at the earliest.

**Sign-in lockout: what it leaves open (from #025).** Five failed sign-ins
within 15 minutes lock an e-mail address (ADR-0036 §8), and a hosted instance
adds fail2ban per IP address. The count runs per address across all tenants,
and attempts made during the lock count as well, so whoever keeps trying can
keep an address's owner out; the owner reads "Invalid credentials" and no
word of a lock. One password tried on many addresses is not noticed by the
application. Decide before the first real tenants sign in whether that is
enough.

**OpenRouter's EU endpoint (from #025).** Most users are in the EU, and a
tenant that needs processing there sets `eu.openrouter.ai` as its base URL.
Nobody has run PortfoliFLOW against it. By OpenRouter's documentation the
"latest" aliases are not served there, web-search plugins do not work, and
PDFs are read by the `native` engine only, while the Reading Desk names no
engine. One reading and one Shirley turn with a Business-plan key and a named
model come first, then a short section in the hosted deployment guide —
before the first tenant asks for it.

**Deleting a tenant's data (from #025).** A test account ends with the
tenant deactivated; its data stays in the database and in the backups.
An operation that removes a tenant's data needs its own decision on audit
rows, backups and the system tenant's records.

**Voice providers: what #076 left (from #076).** The legacy `openai`
declaration of the voice cards is removed once OpenAI's speech models are
gone: text to speech retires on 2027-01-06, transcription on 2027-02-26
(ADR-0136). The implementation walk on a real ElevenLabs key and on a local
engine, which #076 deferred to the voice-call walk, is not on record as done.

**Voice call: conversation style (from #077).** Today the `ask_shirley` tool
call blocks, and an interruption discards the running lookup. Non-blocking
delivery, as sketched under ADR-0137's Alternatives, is a separate owner
decision; spike S-2 and a successor ADR come first.

**Voice call: price and EU residency (from #077).** The vendor's per-minute
price and the EU-residency question are settled before the first tenant uses
the call.

**Platform role: what ADR-0143 left open (from #025).** The two external tick
commands still connect as the superuser; the guided installer does not create
the platform role, so a local installation runs on the fallback of ADR-0143
clause 2; and the name `audit_engine` describes one of the six uses of the
privileged connection.

**Per-loop engine cache for tools (from #071).** The optimisation ADR-0047
names, which ADR-0144 calls more attractive now that turns run concurrently.
Not built.

**Staged lint rules (from #054).** Six ruff rules are still parked in
`pyproject.toml` as staged adoption (ADR-0109 §1): `E501`, `B905`, `B904`,
`RUF043`, `B017` and `B023`. Each needs a decision per site, not a mechanical
fix. A parked rule does not guard new code, so the hits have grown since.

**Test helpers that are still copied (from #073).** The database fixtures
have one definition since 2026-12-27; the helpers around them do not. Nearly
forty modules under `tests/web` define their own `_login`, and 29 modules
there and six under `tests/cli` open an engine of their own, most of them to
seed or read rows.

**Service tests in the fast CI tier (from #073).** About 2,000 of the 2,600
test functions under `tests/services` reach no database since 2026-12-27, but
the fast tier ignores the whole directory, so a push hears of a failure there
only from the full suite about an hour later. Let the fast tier run the
directory, where the database-bound tests skip themselves, or split it.

**Strand prefix on the bare decision IDs (from #061).** Some sixty
citations in the Transactions code name a decision as `D-2` or `D-6a` without
its strand, and the same bare number means different decisions in different
strands. Give each its strand's prefix, and add a section with the
T-strand decisions to
[`docs/concepts/transactions-mockup-decisions.md`](concepts/transactions-mockup-decisions.md);
then the guard that checks every other family can check these as well.

**Analytics typing island (from #054).** `services/analytics/` enters the
pyright island set with the adoption of `pandas-stubs` (ADR-0110), tracked
until now only in #054's post-release note.

**#092 — Fee terms and fee drag.** Fee terms on the investment (management fee
basis and rate, carry, hurdle, catch-up) and a fee-drag comparison across
funds of one manager or vintage; the question behind every re-up that the
book cannot answer today. A consumer of the Reading Desk's readings (#095):
a pitch deck's reading carries management fee, carry and hurdle as read.

**#093 — Look-through from GP reports.** Portfolio-company level extraction in
the Report Scraper, so "the companies did well but the fund did not" can be
checked against data instead of memory. A consumer of the Reading Desk's
readings (#095).

**#094 — Document creation.** Composing, rendering — Markdown or richer —
and exporting documents the PM keeps, generated or typed: a generated
document in a case (#090's artefact), a committee paper, a memo, the PDF
export path of #001. Today a generated document renders plain-text
paragraphs because the tree has no Markdown renderer; the capability is one
several places will come back to, so it is filed once here rather than in
each of them. Owner decision of 2026-11-09 (walk 2 of the Cases build,
relayed through DC-CS-B), not a build decision.

**#097 — Reading Desk: text layer and quote verification.** Keep a document's
text beside its reading so that a quote and its page reference can be checked
against it. In #095 quotes and page references are the model's reading and
unverified, and no PDF parser is added (ADR-0139 §1 and §3, and its
Alternatives Considered). Taken up only if
testing shows the need.

---

## Won't-do

| ID | Title | Closed | Reason |
|---|---|---|---|
| #010 | Portfolio Review filter mechanism | 2026-07-11 | The review shows everything hierarchically instead (#046); the investor perspective is #047. |
| #037 | Provider credential management | 2026-07-29 | Superseded by #055. |

---

## Shipped

| ID | Title | Shipped | ADR |
|---|---|---|---|
| #002 | Report Scraper | 2026-05-19 | ADR-0053 |
| #004 | Shirley base migration | 2026-05-15 | ADR-0048 – ADR-0052 |
| #005 | Strategic Asset Allocation (Back Office) | 2026-05-17 | ADR-0054 |
| #006 | Asset-class name in the chart header | 2026-05-12 | — |
| #008 | Single-investment Portfolio Review | 2026-06-01 | ADR-0073 |
| #009 | Statistics latency fix | 2026-05 | ADR-0065 |
| #011 | Region model for country aggregation | 2026-05-13 | ADR-0046 |
| #012 | Benchmarks and attribution, phase 1 | 2026-05-25 | ADR-0061, ADR-0062 |
| #013 | Front Office overview KPI strip | 2026-05-29 | ADR-0067, ADR-0068 |
| #014 | Front Office overview charts | 2026-06-03 | ADR-0072 |
| #015 | Multi-user and permissions (roles, super-admin, tenant user management) | ≤ 2026-08-16 | ADR-0063, ADR-0064 |
| #016 | Qt sunset — web as the only surface | 2026-07-02 | ADR-0094 |
| #022 | Shirley: tool inventory in the system prompt | 2026-06-02 | — |
| #024 | Shirley: Back Office analysis tools | 2026-06-01 | ADR-0069 |
| #026 | Database reset and init scripts | 2026-05-12 | — |
| #027 | `db/init/` mechanism documented | 2026-07-11 | — |
| #028 | Language and privacy hygiene | 2026-05-10 | — |
| #029 | Image input for Shirley | 2026-06-04 | ADR-0075 |
| #030 | Voice input and output for Shirley | 2026-06-04 | ADR-0076 |
| #033 | Watch Desk and Irene | 2026-07-02 | ADR-0085 – ADR-0089 |
| #034 | Scenario analysis, v1 | 2026-07-17 | ADR-0104 |
| #038 | Position model | 2026-07-09 | ADR-0097, ADR-0098 |
| #039 | Migration round-trip test design | 2026-07-10 | — |
| #040 | Statistics and SAA currency contract | 2026-07-11 | ADR-0102 |
| #043 | Glossary: currency terms | 2026-07-11 | — |
| #048 | Cash as a first-class asset class | 2026-07-13 | ADR-0103 |
| #049 | Planning Desk and cash flow planning | 2026-07-23 | ADR-0104 |
| #050 | Price-movement watch family | ≤ 2026-08-16 | ADR-0116 |
| #051 | Cases | 2026-07-22 | ADR-0107 |
| #052 | AGPL public release | 2026-08-16 | — |
| #053 | UI polish pass | 2026-08-16 | — |
| #054 | CI, lint and type-check hardening | 2026-08-16 | ADR-0109, ADR-0110 |
| #055 | Scoped settings and credential vault | ≤ 2026-08-16 | ADR-0112 |
| #056 | Chart snapshot persistence | ≤ 2026-08-16 | ADR-0114 |
| #057 | Watchpoint registry and signal families | ≤ 2026-08-16 | ADR-0115, ADR-0116 |
| #058 | Built-in tick scheduler | ≤ 2026-08-16 | ADR-0117 |
| #059 | Per-tenant voice settings | ≤ 2026-08-16 | ADR-0118 |
| #061 | Transactions | 2026-09-08 | ADR-0128 – ADR-0130 |
| #069 | Watch Desk refinement: briefing artefact, watch-point scope, presets | 2026-10-12 | ADR-0133 |
| #071 | Per-user / per-tenant AI turn lock | 2026-12-18 | ADR-0144 |
| #072 | Tenant and credential resolution in the bot and the AI core | 2026-12-06 | ADR-0142 |
| #073 | Scope the autouse `reset_schema` in `tests/services` | 2026-12-27 | — |
| #076 | Voice providers, round 2 | 2026-10-27 | ADR-0136 |
| #077 | Shirley voice call | 2026-10-27 | ADR-0137 |
| #078 | Cases rework: the working file | 2026-11-18 | ADR-0138 |
| #095 | Reading Desk v1 | 2026-11-30 | ADR-0139 – ADR-0141 |
| #098 | Reading Desk hardening | 2026-12-21 | ADR-0139 |
| #099 | Start-up check that the schema is at head | 2026-12-06 | — |

---

## Appendix — legacy IDs

Older ADRs cite roadmap items by their pre-June-2026 IDs. They map as follows:
A1 → #001, A2 → #002, A3 → #003, A4 → #004, A5 → #005, A6a → #006, A6b → #007,
A7 → #008, A8 → #009, A9 → #010, A10 → #011, A12 → #012, A13 → #013,
A14 → #014, B1 → #015, B2 → #016, B3 → #017, B4 → #018, B5 → #019, B6 → #020,
B7 → #021, B8 → #022, B9 → #023, B10 → #024, C1 → #025, D1 → #026, D2 → #027,
D3 → #028 (there was no A11). Sub-item labels such as B1c or B5d refer to parts
of their parent item.

`#044` and `#062` were never issued: in both cases an accepted ADR had already
named its follow-up with the next number, and the ADR won.
