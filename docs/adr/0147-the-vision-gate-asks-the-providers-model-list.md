# ADR-0147: The Vision Gate Asks the Provider's Model List

- **Status:** Accepted (2026-12-23)
- **Date:** 2026-12-23
- **Deciders:** PortfoliFLOW project owner
- **Implements roadmap item:** none — register item QW-7 of the clean-up and quality round before release `2026.12.0`.
- **Amends:** ADR-0075, section "Vision-capability gate" (the fnmatch allowlist in `config/vision_capable_models.json` is replaced by the provider's model list; the gate, its place in the validation order and its messages stay), and ADR-0145 §5 (the vision half: the allowlist no longer exists, so the built-in default has no pattern to match there), as an annex amendment. Both stay Accepted and unedited; this ADR records the revision (ADR-0134 §3 precedence).
- **Honours:** ADR-0112 §4b (the gate asks about the model the turn resolved), ADR-0112 §6 (the model list is read server-side; a key never reaches a browser), ADR-0142 (the AI core holds no state — the cache of this ADR is not in the core), ADR-0008 (English-only codebase).
- **Tags:** ai-service, shirley, multimodal, configuration, maintenance

---

## Context

Verified against the tree image of 2026-12-23:

1. **The gate is a list of name patterns.** `services/vision_capabilities.py::supports_vision` matches the turn's model against five fnmatch patterns in `config/vision_capable_models.json`: two for Claude, `openai/gpt-4o*`, `openai/gpt-4.1*` and `google/gemini-*`. A model outside the list is refused before the turn starts — in the web chat with an inline message, in the Telegram bot with a reply.
2. **The list is behind, and patterns cannot catch up.** OpenRouter's model list of 2026-12-23 carries OpenAI models under family names no pattern foresees (`openai/gpt-6.3-astra`), and one of the same generation takes no image (`openai/gpt-6.2-cyber`). A tenant on a current OpenAI model is told that it cannot read images. A wider pattern would be a guess, and every model generation would need an edit and a release.
3. **The provider states the answer.** An entry of `GET {base_url}/models` at OpenRouter carries `architecture.input_modalities`, a list such as `["text", "image"]`. The alias family of ADR-0145 has entries of its own. `services/openrouter_catalog.py` already reads that endpoint for the Admin card of ADR-0112 §6; it reads `id` and `name` only.
4. **Not every endpoint states it.** A tenant may set another OpenAI-compatible base URL. Such an endpoint may offer no `/models`, or one without modalities.

The owner's reason for the change: a maintained list raises the maintenance effort with every model generation and gains nothing for a user.

## Decision

### 1. The gate asks the model list of the turn's endpoint

1. `supports_vision` takes the turn's model, base URL and API key and reads the model list of that endpoint.
2. A model that is listed with its inputs is judged by them: with `image` among them the turn goes on; without, it is refused as before, with the same messages.
3. `config/vision_capable_models.json` and the pattern match are removed. No list of models is maintained in the repository for this gate.

### 2. When the list says nothing, the image goes through

1. The list says nothing when it cannot be read (no answer, a refusal, an unreadable body), when the model is not listed, and when the entry states no inputs.
2. In each of these cases the gate lets the image through and the provider's answer to the turn decides. A provider that refuses the image answers with its own error, which the turn shows as any provider error.
3. This reverses the allowlist's default. Until now an unknown model was refused; from now on only a model the provider itself lists without image input is.

### 3. One answer per endpoint is kept for six hours

1. A list that was read is kept in the process, per base URL, for six hours. Kept are model identifiers and one truth value each — no key, no tenant, nothing of a request.
2. A read that failed is not kept; the next image turn asks again.
3. The read uses the key of the turn that triggers it. The list of an endpoint is the same for every key that may read it, so one tenant's read serves the next tenant on the same endpoint.
4. Two turns that find the cache empty at the same moment both read. Nothing guards against it; the second answer replaces the first.

### 4. Not decided here

1. **The Reading Desk's capability map** (`config/scraper_model_capabilities.json`, ADR-0027). It carries a wire format and size limits per model family, which no model list states. It stays a list.
2. **A shorter time limit for this read.** It uses the model list's ten seconds. An endpoint that does not answer delays an image turn by that much, and then the turn itself fails on the same endpoint.
3. **Showing the modality on the Admin card.**

## Rationale

- The only party that knows what a model accepts is the provider. A list in the repository is a copy that ages from the day it is written.
- Letting an unknown model through costs one thing: on a model that takes no image and whose provider lists nothing, a user reads the provider's error instead of the application's sentence. Refusing instead would lock images out for every endpoint that states no modalities and during every outage of the list.
- Six hours keep an image turn from paying for a download of about one megabyte each time, and a new model is judged by its entry on the same working day.

## Alternatives Considered

- **Widening the patterns.** Rejected: see Context 2.
- **Refusing when the list says nothing.** Rejected: see Rationale.
- **Keeping the allowlist as the fallback for that case.** Rejected: the list would stay, and with it the edits this ADR is to end.
- **No cache.** Rejected: the download would precede every image turn.
- **Reading the list at start-up or on a schedule.** Rejected: the endpoint is per tenant and can change at any time; the turn is the one moment at which endpoint, key and model are known together.

## Consequences

### Positive

- A model the provider lists with image input works without a change to the repository.
- One configuration file and its upkeep are gone.

### Negative / accepted

- The first image turn on an endpoint in six hours waits for the list.
- The application's own sentence appears only where the provider states that a model takes no image.
- A cache exists in the process. It holds public data; a restart empties it.
- A model whose inputs change at the provider is judged by the old entry for up to six hours.

### Neutral / follow-ups

- `tests/regression/test_one_built_in_default_model.py` keeps its Reading Desk half and its one-definition guard; the vision half has nothing left to compare.

## Implementation Notes

- `services/openrouter_catalog.py`: `CatalogModel.input_modalities`, read from `architecture.input_modalities`.
- `services/vision_capabilities.py`: `supports_vision` is a coroutine with `base_url` and `api_key`; the cache, `CATALOG_TTL_SECONDS`, `reset_cache`.
- `web/routes/chat.py` (`_validate_uploads` takes the turn's `ResolvedLLM`), `bot/telegram_bot.py`.
- `config/vision_capable_models.json` is removed.
- Tests: `tests/services/test_vision_capabilities.py` (rewritten), `tests/services/test_openrouter_catalog.py` (the modalities), `tests/_vision_catalog.py` (the stub the image tests of the chat and the bot run on, so that no test reads a model list from the network).

## Compliance & Audit Relevance

- **ISO 25010:** Maintainability (Modifiability — no list to keep), Functional Suitability (current models are not refused by name), Reliability (Fault Tolerance — a model list that cannot be read stops no turn).
- **Regulatory references:** none specific. The read sends no tenant data: a `GET` for a public list, with the tenant's key as the Admin card already sends it.
- **Audit evidence:** this ADR; the tests named above.

## References

- ADR-0075, ADR-0145 (§5), ADR-0112 (§4b, §6), ADR-0142, ADR-0134 (§3), ADR-0027.

---

## Revision History

| Date       | Author                     | Change                                                     |
|------------|----------------------------|------------------------------------------------------------|
| 2026-12-23 | PortfoliFLOW project owner | Initial draft; accepted the same day; index row added      |
