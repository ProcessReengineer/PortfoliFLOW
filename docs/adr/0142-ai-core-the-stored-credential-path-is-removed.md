# ADR-0142: AI Core — the Stored-Credential Path Is Removed; Every Call Carries Its Resolution

- **Status:** Accepted (2026-12-06)
- **Date:** 2026-12-06
- **Deciders:** PortfoliFLOW project owner
- **Implements roadmap item:** #072 (Tenant and credential resolution in the bot and the AI core), the AI-core half
- **Amends:** ADR-0123 §3 (the `llm | model` contract of `send_one_shot_extraction`: the `model`-alone half is withdrawn), ADR-0132 §7 and *Not in scope* (the sentences that keep the singleton one-shot path for a desktop entry point) and ADR-0038 *Decision* (the core's ownership list: the "configuration surface" item), as an annex amendment. All three stay Accepted and unedited; this ADR records the revision (ADR-0134 §3 precedence).
- **Completes:** ADR-0112 §4b ("LLM clients are resolved per turn/beat, not configured per process"), which took the credential away from every runtime consumer and left the storage slot in place.
- **Honours:** ADR-0010 (one process-wide `AIServiceCore` instance — unchanged), ADR-0031 (the turn lock — untouched here; roadmap #071 owns it), ADR-0094 (the Qt surface is gone), ADR-0008 (English-only codebase).
- **Tags:** ai-service, multi-tenant, security, credentials, hosting, bait-vait

---

## Context

`AIServiceCore` (`services/ai_service_core.py`) still carries the state of the single-user desktop application it was lifted from: five attributes (`_base_url`, `_api_key`, `_status`, `_available_models`, `_active_model`) and nine methods that set or read them (`configure`, `fetch_models`, `reset`, `get_status`, `set_status`, `get_available_models`, `set_available_models`, `set_model`, `get_model`). Three public methods — `stream_response`, `send_one_shot_extraction`, `run_synthesis` — and the private client factory `_make_async_client` each have a second branch for a call that arrives without a resolution (`llm=None`): it builds the client from the stored endpoint and key and, for the two non-streaming methods, takes the model from a `model` argument. The docstrings call this "the singleton path".

Verified against the tree at tip `79ffad9` (release `2026.11.1`):

1. **No runtime caller takes that branch.** The three public methods have ten call sites in six modules — `bot/telegram_bot.py` (1), `web/routes/chat.py` (4), `services/web_research/service.py` (2), `services/scraper/service.py` (1), `services/irene/beat.py` (1), `services/irene/briefing_step.py` (1). Each passes a `ResolvedLLM` that its own caller types as non-optional.
2. **No runtime caller writes or reads the stored state.** Nothing under `services/`, `web/`, `bot/`, `cli/`, `modules/` or `core/` calls any of the nine methods. Their consumers left one by one: the Qt adapter with ADR-0094, the `/admin#ai-settings` form (ADR-0052) with ADR-0112 F3/F4, and `web/main.py::_configure_ai_core` with ADR-0132 §7.
3. **The records still keep the path.** ADR-0123 §3 says that with `model` alone "the singleton path behaves verbatim as today". ADR-0132 §7 says the path "is unchanged: the Qt-free desktop entry point still uses it", and lists "the Qt desktop path, which keeps the singleton one-shot seam" as not in scope. The tree has no such entry point: `[project.scripts]` declares `portfoliflow` (the CLI) and `portfoliflow-web`, and no module imports Qt.
4. **Only tests reach it.** Seven test modules call `configure` on the core; the class docstring says "only tests call it". Twelve further test modules, all under `tests/web/`, never touch the core's state but carry a stand-in core that mirrors the removed accessors (`get_status`, `set_status`, `get_model`) and import `ConnectionStatus` for it. The chat route calls none of them.

Release `2026.12.0` prepares a hosted instance that serves several tenants from one process. In that process the stored-credential slot is one endpoint, one key and one model on an object every tenant's turn passes through. Nothing fills it today — but nothing prevents a future caller from filling it, and a call that omits `llm` would then run one tenant's turn on whatever key was stored last. ADR-0112 §4b rejected exactly this shape ("racy global mutable state") for the runtime; this ADR removes the place where it could come back.

Audit relevance: tenant isolation of credentials (BAIT/VAIT access control; ISO 25010 Security — confidentiality, accountability).

## Decision

1. **The core holds no endpoint, credential, model or connection state.** The five attributes and the nine methods named above are removed. `AIServiceCore.__init__` registers the default tools and nothing else.
2. **Every call carries its resolution.** `llm: ResolvedLLM` is a required keyword argument of `stream_response`, `send_one_shot_extraction` and `run_synthesis`. The `model` parameter of `send_one_shot_extraction` and `run_synthesis` is removed with the branch it served; the model is `llm.model`. A call without a resolution fails as a `TypeError` where it is written, and a regression guard over the runtime call sites fails the fast test tier before it runs — not as a "not connected" event at run time.
3. **The client of a call is the one its resolution makes** (`ResolvedLLM.make_client()`). `_make_async_client` loses its second branch; whether the one-line factory stays is an implementation choice.
4. **`ConnectionStatus` goes with the state it described.** It leaves `services/ai_models.py`, and the stand-in cores of the web suite lose the accessors that mirrored it. Should the build find a runtime importer outside the core, it stops and reports instead of removing the enum.
5. **What stays, unchanged:** the process-wide instance and `get_ai_service_core()` (ADR-0010); the tool registry, the turn lock and the prompt loading; the `app.state.ai_core` override seam of the chat route; `.env` (`OPENROUTER_API_KEY`, `SHIRLEY_MODEL`, `OPENROUTER_BASE_URL`) as the application scope of the per-call resolution chains.
6. **Tests follow the runtime.** A test that drove a turn, an extraction or a synthesis through the stored path passes a `ResolvedLLM` instead — the HTTP doubles intercept at the transport either way. A test whose only subject was the removed state is deleted. Regression tests pin it: the core has no `configure`, the three public signatures require `llm`, and every runtime call site of the three passes it.

## Rationale

- **One path.** The code a reviewer reads is the code that runs; no branch exists that only the test suite proves.
- **Isolation by construction.** A tenant's credential lives for one call, in an argument. With no slot to park it in, there is no ordering between tenants to reason about.
- **Fail early.** A missing resolution is a type error at the call site instead of a runtime message that names a method (`configure()`) no operator can call.
- **The records match the tree.** Three accepted ADRs describe a path kept for a consumer that no longer exists; an annex states that once, in the open.

## Alternatives Considered

- **Keep the path as a test seam and document it.** Rejected: it stays reachable for any future caller that omits `llm`, the tests keep exercising a branch production never takes, and "only tests reach it" is the sentence an external reviewer asks about first.
- **Keep `model`-alone for a future single-user client.** Rejected: no such client is planned, and one that appears can build a `ResolvedLLM` from its own configuration in one line — the seam costs it nothing.
- **Deprecate first (warn when `llm` is omitted), remove a release later.** Rejected: there is no runtime caller to warn. The only audience of the warning would be the test suite.
- **Make `llm` required but keep the nine methods.** Rejected: state with no reader is the same slot under another name.

## Consequences

### Positive

- The hosted instance has no process-wide credential state in the AI core, and a regression guard enforces it.
- The class docstring, the three method docstrings and the error messages lose every "singleton path" clause.

### Negative / accepted

- About twenty test modules change: seven that drove the stored path, and twelve whose stand-in core only mirrored the removed accessors. The characterisation tests of the stored path are deleted rather than ported where the path was their only subject.
- An out-of-tree script that calls `configure()` or passes `model=` breaks with a `TypeError`. None is known; the tree has none.

### Neutral / follow-ups

- The turn lock, the tool context and the tool registry are not touched; roadmap #071 remains the item for per-user turn serialisation.
- `docs/roadmap.md` and `CHANGELOG.md` record the change with the strand's last prompt.

## Implementation Notes (pointers for the build prompt; not prompts)

- `services/ai_service_core.py` — the class docstring, `__init__`, the "Connection lifecycle" and "State accessors / mutators" blocks, `_make_async_client`, and the `llm is None` branches of `stream_response`, `_stream_response_locked`, `send_one_shot_extraction`, `_send_one_shot_extraction_async`, `run_synthesis`.
- `services/ai_models.py` — `ConnectionStatus`, subject to Decision 4.
- `tests/web/` — the stand-in cores that define `get_status` / `set_status` / `get_model` and import `ConnectionStatus` (twelve modules at tip `79ffad9`, `test_chat_sse.py` among them).
- Tests that call `configure`: `tests/assistants/test_case_add.py`, `test_one_shot_extraction_loop_safe.py`, `test_prompt_composition.py`, `test_resolved_llm_seam.py`, `test_run_synthesis.py`, `test_stream_tool_names.py`, and `tests/characterization/test_ai_service_core.py`. The build prompt re-derives the full list (also `set_model`, `set_status`, `get_model`, `get_status`, `reset`) by search, not from this note.
- No runtime call site changes: all ten already pass `llm=`.

## Compliance & Audit Relevance

- **ISO 25010 quality attributes affected:** Security (confidentiality between tenants), Maintainability (analysability — one credential path).
- **Audit evidence:** the regression tests of Decision 6 (`tests/regression/test_ai_core_holds_no_credentials.py`); a tree-wide search for `.configure(` on the core returning no hit outside history.

## References

- ADR-0010, ADR-0038, ADR-0052, ADR-0094, ADR-0112 §4b, ADR-0123 §3, ADR-0132 §7, ADR-0134 §3.
- Roadmap #072; kickoff KO-HS-1 (hosting readiness, strand 1), decision D-HS-1-3.

---

## Revision History

| Date       | Author                     | Change                                         |
|------------|----------------------------|------------------------------------------------|
| 2026-12-06 | HS-1 (strand chat)         | Draft for the owner's release, status Proposed |
| 2026-12-06 | PortfoliFLOW project owner | Accepted; index row added                      |
| 2026-12-06 | PortfoliFLOW project owner | Editorial: three sentences named `pyright` as what enforces the required `llm`; the core and its callers lie outside the typing islands (ADR-0109 §3), so they now name the regression guard that does. Nothing of the decision changes |
