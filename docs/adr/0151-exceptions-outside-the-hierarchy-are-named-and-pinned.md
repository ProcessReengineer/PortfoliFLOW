# ADR-0151: Exceptions Outside the Hierarchy Are Named, and a Guard Pins Them

- **Status:** Accepted (2026-12-23)
- **Date:** 2026-12-23
- **Deciders:** PortfoliFLOW project owner
- **Implements roadmap item:** none — register item TD-3 of the clean-up and quality round before release `2026.12.0`. It settles the roadmap idea "`JsonParseError` in the exception hierarchy".
- **Amends:** ADR-0044, which keeps the hierarchy and the code rules of ADR-0005 in force ("Every PortfoliFLOW exception subclasses `core.exceptions.PortfoliFlowError`") — as an annex amendment. The rule stands; three kinds of exception to it are named, and the rule gets its first guard. ADR-0005 and ADR-0044 stay unedited; this ADR records the revision (ADR-0134 §3 precedence).
- **Honours:** ADR-0139 §5 (the scraper package gains no database and no web import; `core.exceptions` is neither), ADR-0008 (English-only codebase).
- **Tags:** architecture, process, maintainability

---

## Context

Verified against the tree image of 2026-12-23:

1. **The rule does not hold, and nothing checks it.** `AGENTS.md` says that exceptions are typed and derive from `PortfoliFlowError`. In `core/`, `services/`, `modules/`, `web/`, `bot/` and `cli/`, 45 exception classes do not: 22 derive from `Exception` or `ValueError` directly, and 23 are subclasses of those.
2. **The base class decides what a person reads.** `web/errors.py::user_safe_error` passes the message of a `PortfoliFlowError` to the person verbatim and masks every other exception behind a generic text with a correlation id. Moving a class into the hierarchy is therefore a statement about its message.
3. **Twelve of the 22 belong to packages that import nothing from `core/`:** `VoiceError` (`services/voice`), `VoiceCallError` (`services/voice_call`), `MarketDataError` and `BloombergGatewayError` (`services/market_data`), `SchemaError`, `UnsupportedEncryptionKeyType`, `SealedBoxError` and `DirectoryVerificationError` (`services/provider_channel`), `CacheMetaError`, `DirectoryUnavailable` and `SignatureFileError` (`services/provider_directory`), `CatalogFetchError` (`services/openrouter_catalog.py`). Seven of them derive from `ValueError`, and the two provider packages hold seven handlers that catch `ValueError`.
4. **Six are private control-flow classes**, named with a leading underscore, each raised and caught inside one module of `web/routes` or the bot.
5. **Four remain.** `UnsupportedModelError` (`services/scraper/capabilities.py`): its message names the model and the place to set another one, and the Reading Desk already shows it. `ResearchLLMUnavailableError` (`services/web_research/llm.py`): it carries the notice the tool answers with. `ViewParameterError(ValueError)` (`web/routes/planning_desk.py`): the Planning Desk shows its message in its notices, and none of the module's ten `except ValueError` handlers encloses a place that raises it. `JsonParseError` (`services/scraper/json_parser.py`): its message quotes the first 200 characters of the model's response, and the extraction service deliberately does not show it.

## Decision

The owner decided the rule on 2026-12-23 (questionnaire Q-4).

### 1. The rule stands

Every exception class in `core/`, `services/`, `modules/`, `web/`, `bot/` and `cli/` derives from `PortfoliFlowError`, and its message is written for the person who may read it.

### 2. Three kinds of class stand outside, by name

- **The roots of a self-contained package** — a package, or a single module, that imports nothing from `core/`. The six of Context 3. Their subclasses stay inside the package. A package that begins to import `core` loses the exemption.
- **A private control-flow class** — its name starts with an underscore, and it is raised and caught inside one module.
- **`JsonParseError`.** In the hierarchy its message, which quotes the response of a model that has read a document, would be shown verbatim wherever the exception reached a person. It stays outside until its message carries no response text.

### 3. Three classes join the hierarchy

`UnsupportedModelError` and `ResearchLLMUnavailableError` derive from `PortfoliFlowError`. `ViewParameterError` derives from `ValidationError` and is no longer a `ValueError`.

### 4. A guard pins the state

`tests/regression/test_exceptions_derive_from_portfoliflow_error.py` reads the source of the six packages. It fails when a class outside the hierarchy is added that is neither private nor on its lists; when a listed class has left or been re-parented, until the list is shortened; when a subclass of an exempt root lives outside the root's package; and when a self-contained package imports `core`.

### 5. `tools/` is outside the rule

`tools/` holds development tools, not the application.

### 6. Not decided here

- Re-parenting the self-contained packages. It would make them import `core`, and it would make every one of their messages readable by a person without any of them having been written for one.
- The message of `JsonParseError`.

## Rationale

- A rule in `AGENTS.md` that 45 classes break teaches an agent that the rule is optional. A rule with three named exceptions and a guard can be followed.
- The test for joining the hierarchy is the message, because that is what the hierarchy means at run time (Context 2).

## Alternatives Considered

- **Re-parent all 22.** Rejected: see §6. Seven of them are `ValueError` subclasses inside packages that catch `ValueError`; re-parenting would take them out of those handlers.
- **Derive from both** (`PortfoliFlowError, ValueError`). The handlers would keep working. The messages would still reach the person unreviewed. Rejected.
- **Drop the rule.** The carve-out of `web/errors.py` depends on it. Rejected.

## Consequences

### Positive

- The rule is checked. A new exception class either joins the hierarchy or needs a decision.
- Where `UnsupportedModelError` or `ResearchLLMUnavailableError` reaches `user_safe_error`, the person reads what to do instead of a generic text.

### Negative / accepted

- Code outside `web/routes/planning_desk.py` that caught `ViewParameterError` as a `ValueError` would no longer catch it. There is none.
- The guard follows base classes by name and does not follow a base from a third-party library. A project class that derives from a library's exception is not seen by it.

### Neutral / follow-ups

- The self-contained packages are now named as such in `AGENTS.md`; until now only `services/market_data` and `services/overlay` carried guards of their own.

## Implementation Notes

- `services/scraper/capabilities.py`, `services/web_research/llm.py`, `web/routes/planning_desk.py`: the three base classes.
- `services/scraper/json_parser.py`: the docstring of `JsonParseError` says why it stays outside.
- `tests/regression/test_exceptions_derive_from_portfoliflow_error.py` (new).
- `AGENTS.md` ("Code conventions"), `CONTRIBUTING.md`, `docs/architecture.md`: the rule with its exceptions. `docs/roadmap.md`: the idea "`JsonParseError` in the exception hierarchy" is settled and removed.

## Compliance & Audit Relevance

- **ISO 25010:** Maintainability (Analysability, Modifiability), Security (Confidentiality — which exception text may reach a person is decided by a rule that is checked).
- **Regulatory references:** none specific.
- **Audit evidence:** this ADR; the guard named above.

## References

- ADR-0005, ADR-0044, ADR-0134 (§3), ADR-0139 (§5).

---

## Revision History

| Date       | Author                     | Change                                                     |
|------------|----------------------------|------------------------------------------------------------|
| 2026-12-23 | PortfoliFLOW project owner | Initial draft; accepted the same day; index row added      |
