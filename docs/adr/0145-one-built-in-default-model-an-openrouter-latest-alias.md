# ADR-0145: One Built-In Default Model — an OpenRouter "Latest" Alias Ends Every Model Chain

- **Status:** Accepted (2026-12-22)
- **Date:** 2026-12-22
- **Deciders:** PortfoliFLOW project owner
- **Implements roadmap item:** none — a finding of the clean-up and quality round before release `2026.12.0`.
- **Amends:** ADR-0112 §3 and §4b (the chain of `openrouter` · `model` gains a last link, the built-in default, for Shirley's turns in the web chat and the Telegram bot), ADR-0123 §2 (the Reading Desk chain: the value and the home of the built-in default) and ADR-0132 §2 (the web research chain: the same), as an annex amendment. All three stay Accepted and unedited; this ADR records the revision (ADR-0134 §3 precedence).
- **Honours:** ADR-0027 and ADR-0075 (the two capability gates and their "no silent fallback" rule — the lists gain an entry, the gates are unchanged), ADR-0112 §1 (scope-major chains, the most specific scope wins), ADR-0124 (the guided installer), ADR-0137 (the voice call's own model default, a different provider), ADR-0008 (English-only codebase).
- **Tags:** ai-service, configuration, multi-tenant, hosting, installer, reading-desk, watch-desk, maintainability

---

## Context

Four AI functions resolve their model per call, along a chain of scopes: Shirley's turn (web chat, Telegram bot), the Watch Desk beat (Irene), the Reading Desk and the web research tool. Verified against the tree image of 2026-12-21 (version `2026.11.1`, ADR head `0144`):

1. **Three of the four chains end at a built-in default, and each carries its own copy of it.** `_DEFAULT_IRENE_MODEL` in `services/scheduler/tick_runner.py`, `_DEFAULT_SCRAPER_MODEL` in `web/routes/scraper.py` (ADR-0123 §2) and `_DEFAULT_RESEARCH_MODEL` in `services/web_research/llm.py` (ADR-0132 §2) all read `"anthropic/claude-sonnet-4.5"`. A fourth copy, `DEFAULT_AI_MODEL` in `scripts/install.sh`, is what the installer proposes and writes into `.env` as `SHIRLEY_MODEL`.
2. **Shirley's chain has no default.** When a credential resolves and no scope names a model, the web chat answers 503 and the Telegram bot sends its configuration reply (`_resolve_llm_through` in `web/routes/chat.py`, `_resolve_bot_llm_through` in `bot/telegram_bot.py`).
3. **On a hosted instance the two facts meet.** The hosted environment file sets neither a key nor a model (`docs/deploy/hosted/env.example`), and the first-steps text of the operator handbook (§3a) asks a new tenant to store its OpenRouter key — nothing more. A tenant that does exactly that gets the Watch Desk and the Reading Desk on the constant, and a Shirley that refuses every turn until a model is chosen.
4. **The constant names a model its vendor has retired.** Anthropic deprecated Claude Sonnet 4.5 on 2026-09-30 and retired it on its own platforms on 2026-11-30 (Anthropic's model deprecations page, read 2026-12-21). Whether a router still serves the name depends on the router's other providers. The general point does not depend on this case: every model name has a retirement date, so a release that ships a name ships an expiry.
5. **OpenRouter offers aliases that do not retire.** A slug of the form `~author/family-latest` is resolved per request to the newest model of that family; `~anthropic/claude-sonnet-latest` is the alias of the Claude Sonnet family. The alias is served on the chat-completions API, accepts text, images and PDF files, is billed at the price of the model that handled the request, and cannot be pinned to a version; the response's `model` field names the model that answered (OpenRouter documentation, "Latest Model Resolution", and the alias's model page, read 2026-12-22).
6. **The alias is not served by in-region routing.** OpenRouter's regional endpoints (`eu.openrouter.ai`, `us.openrouter.ai`; Business and Enterprise plans) are chosen by base URL; the default endpoint `openrouter.ai` routes globally. The alias's model page states that it is currently not available through EU in-region routing.
7. **Both capability lists match a model by a name pattern that starts with the vendor.** `config/scraper_model_capabilities.json` (ADR-0027) and `config/vision_capable_models.json` (ADR-0075) carry `anthropic/claude-*`. A slug that starts with `~` matches neither: the Reading Desk would refuse the alias, and Shirley would treat it as unable to read images.
8. **Records name the configured model.** A reading (`document_readings.model`) and a briefing (`irene_briefing.model_id`) store the name the chain resolved. With an alias that is the alias, not the model that answered.

Audit relevance: availability of the AI functions independent of a vendor's retirement calendar, and change control over which model produces an output (BAIT/VAIT change management and traceability; ISO 25010 Reliability and Maintainability).

## Decision

### 1. One built-in default, defined once

1. `services/llm_defaults.py` defines `DEFAULT_MODEL`. Its value is `~anthropic/claude-sonnet-latest`.
2. No other runtime module and no script carries a default model name. The three private constants and the installer's copy are removed.
3. The module imports nothing, so every layer may import it.

### 2. Every `openrouter` model chain ends at it

1. The chains of the Watch Desk beat, the Reading Desk and the web research tool keep their shape (ADR-0112 §4b, ADR-0123 §2, ADR-0132 §2) and end at `DEFAULT_MODEL` in place of their own constant.
2. Shirley's chain gains the same last link: `user model → tenant model → env SHIRLEY_MODEL → DEFAULT_MODEL`, in the web chat — typed turn, voice message and voice call alike — and in the Telegram bot.
3. A stored credential is therefore enough to run every AI function. A model setting in any scope is a choice, never a precondition.

### 3. "No model" is no longer an outcome

1. A Shirley turn is unconfigured only when no credential resolves. The 503 of the web chat, its SSE `error` frame and the Telegram reply name the credential alone.
2. `portfoliflow status` reports an unset `SHIRLEY_MODEL` as the built-in default; it is not a fault of the AI section.

### 4. The default applies on whatever endpoint resolves

1. The chain does not look at the base URL. OpenRouter's default endpoint serves the alias; a regional OpenRouter endpoint, another provider or a local server does not know it.
2. Whoever sets another endpoint names a model. The Admin card says so under *Base URL*; `.env.example` and the README say so next to `OPENROUTER_BASE_URL`.
3. A default the endpoint does not serve fails with the provider's own error, which names the model. The application adds no check of its own.

### 5. The capability lists carry the alias family

1. `config/scraper_model_capabilities.json` gains the pattern `~anthropic/claude-*` with the format and limits of `anthropic/claude-*`; `config/vision_capable_models.json` gains the same pattern.
2. Both gates stay as they are: a list entry, no change to matching, no fallback.
3. A regression guard holds that `DEFAULT_MODEL` passes both gates and that its value occurs in one runtime module only.

### 6. The installer writes a model only when the operator names one

1. The model question accepts an empty answer, which means the built-in default; `SHIRLEY_MODEL` then stays empty in `.env`. `PORTFOLIFLOW_SHIRLEY_MODEL` is optional in the same sense for an unattended run.
2. An installation that exists keeps what its `.env` and its tenant rows name. Nothing migrates a stored model name.

### 7. Not decided here

1. **Recording the model that answered.** Until that is built, a reading or a briefing made on the default records the alias. It is the next step of the same round.
2. **The voice call's model default** (`claude-haiku-4-5`, ADR-0137): a vendor-side id of another provider, with its own lifecycle.
3. **The embedding model of the RSS clustering**, a pinned code constant by design.
4. **The default base URL**, which several modules spell out for themselves.

## Rationale

- A name in a release expires on someone else's calendar. The alias moves that maintenance to the router, which tracks the family anyway.
- A hosted instance runs on its tenants' own keys. "Store your key" has to be the whole instruction; a second, unstated step — choose a model, or Shirley stays silent — is a support case by design.
- ADR-0112 gives Shirley's model a chain and says nothing about its end; the refusal of a turn with a key and no model came with the build of §4b. Three sibling chains end at a default. This ADR makes the fourth do the same.
- One definition can be guarded by one test; four copies had to be kept in step by hand.
- The cost — a model that changes without a release — is real and was weighed by the owner (see *Negative / accepted*). It is bounded: every scope can name a fixed model, and the change is always to the same family's successor.

## Alternatives Considered

- **A newer concrete model name, updated with releases.** Rejected: it repeats the problem with a later date, and on a hosted instance the functions of every tenant that named no model would depend on the operator's release timing.
- **No built-in default at all** (the alternative ADR-0123 §2 recorded and rejected, applied to all four chains). Rejected: a key alone would run nothing; the installer, `.env.example` and the README would still have to propose a name, which goes stale in the same way; and an upgrade would stop the Watch Desk, the Reading Desk and web research wherever only a key is stored today.
- **The default on the default endpoint only, "no model" elsewhere.** Rejected: five resolution functions would gain a second failure mode and the Reading Desk Section a "no model" state, to replace a provider error that already names the model; the operator who sets an endpoint is told there to name a model.
- **Ignoring a leading `~` in the two capability lookups.** Rejected: the lists are explicit allowlists (ADR-0027, ADR-0075); an alias family is an entry like any other, and an entry is visible where a rule in code is not.
- **An alias table of the application's own** — a name of ours, mapped to a concrete model in configuration. Rejected: it moves the expiring name into a file, where it expires just the same.
- **Writing the alias into `.env` at install time.** Rejected: it would work, but the name in `.env` would outlive a later change of the built-in default; an empty setting follows it.

## Consequences

### Positive

- No release carries a model name that can retire.
- A tenant's stored key runs Shirley, the Watch Desk, the Reading Desk and web research; the first-steps text is complete as written.
- One definition and one guard; the installer and the documents name no model of their own.

### Negative / accepted

- **The model behind the default changes without a release.** When Anthropic ships a new Sonnet, OpenRouter moves the alias; behaviour and price of every function that runs on the default change that day, extraction in the Reading Desk included. Accepted by the owner (2026-12-22). Who needs a fixed model names one, at any scope.
- **The default depends on one router's feature.** OpenRouter's in-region routing does not serve it at present, and no other endpoint knows it. A tenant that requires processing in the EU sets the EU endpoint and a model.
- **Records made on the default name the alias** until the model that answered is recorded (§7.1).
- **The test suite cannot prove that the alias resolves** — no test calls a live service. One live turn and one live reading on the default belong to the release walk.
- With an endpoint that does not serve the alias and no model set, Shirley answers with the provider's error where she used to answer with her own configuration message.

### Neutral / follow-ups

- Existing installations and tenants keep the names they set. A `.env` written by an earlier installer names `anthropic/claude-sonnet-4.5`; the changelog asks operators to empty or replace it.
- ADR-0123 §2 argued for a default from symmetry with Irene. With this ADR the symmetry holds for all four chains.

## Implementation Notes

- `services/llm_defaults.py` (new). The five resolution functions: `_resolve_tenant_llm` (`services/scheduler/tick_runner.py`), `resolve_research_model` (`services/web_research/llm.py`), `_resolve_scraper_model_through` (`web/routes/scraper.py`), `_resolve_llm_through` (`web/routes/chat.py`), `_resolve_bot_llm_through` (`bot/telegram_bot.py`).
- Messages and notices: `_NO_LLM_MESSAGE` in chat and bot, the bot's start-up note (`bot/config.py`), the AI section of `cli/status.py`, the hints for *Model* and *Base URL* in `web/routes/provider_credentials.py`.
- `config/scraper_model_capabilities.json`, `config/vision_capable_models.json`.
- `scripts/install.sh`: `DEFAULT_AI_MODEL` removed, the model question optional.
- `.env.example`, `README.md`, `docs/architecture.md`, `docs/glossary.md`, `docs/operator-handbook.md` (§3a), `CHANGELOG.md`.
- Tests: the three default tests point at `DEFAULT_MODEL`; the two "no model" tests of Shirley assert a turn on the default; the status and capability tests gain the alias; `tests/regression/test_one_built_in_default_model.py` is the guard of §5.3.

## Compliance & Audit Relevance

- **ISO 25010:** Reliability (the AI functions stay available past a vendor's retirement date), Maintainability (one definition), Usability (a key is the whole set-up).
- **Regulatory references:** BAIT/VAIT change management — the model behind the default changes outside the application's release process; that is this ADR's accepted consequence, and a named model at any scope is the control for a tenant that must not accept it. Traceability of which model produced a reading or a briefing is the open follow-up of §7.1.
- **Audit evidence:** this ADR; `services/llm_defaults.py`; the regression guard; the provider's `model` field in each response once §7.1 is built.

## References

- ADR-0112 (§1, §3, §4b), ADR-0123 (§2), ADR-0132 (§2), ADR-0027, ADR-0075, ADR-0124, ADR-0134 (§3), ADR-0137.
- OpenRouter documentation, read 2026-12-22: "Latest Model Resolution" (`openrouter.ai/docs/guides/routing/routers/latest-resolution`), "In-Region Routing" (`openrouter.ai/docs/guides/features/in-region-routing`), the model page of `~anthropic/claude-sonnet-latest`.
- Anthropic documentation, read 2026-12-21: "Model deprecations" (`platform.claude.com/docs/en/about-claude/model-deprecations`).

---

## Revision History

| Date       | Author                     | Change                                                     |
|------------|----------------------------|------------------------------------------------------------|
| 2026-12-22 | PortfoliFLOW project owner | Initial draft; accepted the same day; index row added      |
