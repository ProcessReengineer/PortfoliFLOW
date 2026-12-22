# ADR-0146: Readings and Briefings Record the Model That Answered

- **Status:** Accepted (2026-12-22)
- **Date:** 2026-12-22
- **Deciders:** PortfoliFLOW project owner
- **Implements roadmap item:** none — the follow-up ADR-0145 §7.1 names, in the clean-up and quality round before release `2026.12.0`.
- **Amends:** ADR-0133 §1 (the `model_id` column of `irene_briefing`: "`llm.model` of the call" becomes the model that answered) and ADR-0139 §2 (the provenance field `model` of a reading: the same), as an annex amendment. Both stay Accepted and unedited; this ADR records the revision (ADR-0134 §3 precedence).
- **Honours:** ADR-0145 (the built-in default is an alias; §7.1 left this open), ADR-0142 (every call carries its resolution; the AI core holds no state), ADR-0027 and ADR-0139 §3 (the one-shot call of the Reading Desk, its output budget and retry count), ADR-0086 (the non-streaming synthesis call), ADR-0008 (English-only codebase).
- **Tags:** ai-service, reading-desk, watch-desk, audit, traceability, bait-vait

---

## Context

Verified against the tree image of 2026-12-22 (after ADR-0145):

1. **Two records name a model as provenance.** A reading stores `document_readings.model` and shows it on its page; a briefing stores `irene_briefing.model_id`, and the line that hands a briefing to Shirley names it. No logic reads either field — neither the duplicate check of the Reading Desk nor anything in the Watch Desk.
2. **Both hold the configured name.** The Reading Desk passes `llm.model` of the run to the writer; the briefing step stores `llm.model` before it calls. ADR-0133 defines the column as exactly that.
3. **Since ADR-0145 the configured name can be an alias.** The built-in default `~anthropic/claude-sonnet-latest` resolves per request to the newest Claude Sonnet, and a tenant may name any other alias. A record that says "latest" does not say which model produced the text; after the alias moves, nobody can tell.
4. **The provider says which model answered.** Every chat-completion response carries a `model` field. The AI core reads the response and drops that field: `send_one_shot_extraction` returns the content as a string, `run_synthesis` returns the tool calls and the text.

Audit relevance: traceability of which model produced a reading or a briefing (BAIT/VAIT; ISO 25010 Accountability).

## Decision

### 1. The two fields record the model that answered

1. `document_readings.model` and `irene_briefing.model_id` hold the model the provider names in its response.
2. When the response names none, the configured name stands. For a briefing whose call failed the configured name stands as well: it is the model that was asked. A briefing without a call keeps `NULL`.
3. The columns keep their names and types. No second column, no migration.
4. Rows written before this ADR keep what they hold. Nothing rewrites them.

### 2. The AI core hands the name on

1. `SynthesisResult` gains the field `model`.
2. A new method `send_one_shot_extraction_result` returns a `OneShotResult` — the content and the model. `send_one_shot_extraction` keeps its signature and its string result and is the same call; the web research tool goes on using it.
3. The name is taken from the response as it is. The core does not map, shorten or compare it.

### 3. The consumers store it

1. The scraper service puts the name on each `ReportExtraction`; the Reading Desk writer stores it, and falls back to the run's configured model when an extraction carries none.
2. The briefing step stores the name of its `SynthesisResult`.

### 4. Not decided here

1. **The chat turn.** A turn keeps its model name in the pending-turn store only and persists nothing; the streaming path is unchanged.
2. **Findings of the beat and web research.** Neither stores a model.
3. **Showing both names.** A record does not say that an alias was configured. If that is ever wanted, it is a second column and its own decision.

## Rationale

- A provenance field that can read "latest" is not provenance. The cost of ADR-0145 — a model that changes without a release — is acceptable because each record names the model that actually wrote it.
- The provider's own statement is the only source there is; the application cannot know what an alias resolved to.
- The existing columns already mean "the model that read the document" on every surface that shows them. Storing the answering model makes that true; a second column would keep a name nobody asks for and cost a migration before a release.

## Alternatives Considered

- **A second column for the answering model.** Rejected: see above; and a reader would have to know which of two model fields to trust.
- **Changing the result of `send_one_shot_extraction` itself.** Rejected: the web research tool and its tests rely on the string; a second method leaves them untouched.
- **Resolving the alias through OpenRouter's model list.** Rejected: it is a second request, it can disagree with the request that was served, and no other endpoint offers it.
- **Normalising the provider's name** to the form a tenant would type. Rejected: the mapping would be the application's guess. The field is evidence, not a setting.

## Consequences

### Positive

- A reading and a briefing name the model that produced them, whatever was configured.
- The accepted cost of ADR-0145 has its control: the change of model behind an alias is visible record by record.

### Negative / accepted

- The stored name is the provider's spelling, which need not equal the configured one even without an alias — a provider may answer with a dated or canonical form of the same model.
- Rows written between ADR-0145 and this ADR on an alias keep the alias.
- A provider that names no model, or a wrong one, is recorded as it answered or not at all; the application cannot check it.

### Neutral / follow-ups

- The meaning of the two columns changes without a schema change; this ADR is the record of the date.

## Implementation Notes

- `services/ai_service_core.py`: `OneShotResult`, `SynthesisResult.model`, `send_one_shot_extraction_result`, the helper that reads the response's `model`.
- `services/scraper/models.py` (`ReportExtraction.model`), `services/scraper/service.py`, `services/reading_desk/writer.py`, `services/irene/briefing_step.py`.
- Tests: the one-shot and synthesis tests of the AI core, the scraper service, the Reading Desk writer, the beat; `tests/regression/test_ai_core_holds_no_credentials.py` lists the new method.

## Compliance & Audit Relevance

- **ISO 25010:** Accountability and Non-repudiation (which model produced an output), Maintainability (one helper, two result types).
- **Regulatory references:** BAIT/VAIT traceability of automated processing — with ADR-0145 the configured model can change outside the release process; this ADR records the effective model per output.
- **Audit evidence:** this ADR; `document_readings.model`, `irene_briefing.model_id`; the tests named above.

## References

- ADR-0145 (§7.1), ADR-0133 (§1), ADR-0139 (§2, §3), ADR-0142, ADR-0086, ADR-0027, ADR-0134 (§3).

---

## Revision History

| Date       | Author                     | Change                                                     |
|------------|----------------------------|------------------------------------------------------------|
| 2026-12-22 | PortfoliFLOW project owner | Initial draft; accepted the same day; index row added      |
