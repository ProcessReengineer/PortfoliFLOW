# ADR-0149: Shirley Loses the DataStore Tools — the First Slice of the DataStore Decommission

- **Status:** Accepted (2026-12-23)
- **Date:** 2026-12-23
- **Deciders:** PortfoliFLOW project owner
- **Implements roadmap item:** the Shirley-facing slice of #035 — register item REL-2 of the clean-up and quality round before release `2026.12.0`.
- **Amends:** ADR-0012, ADR-0022, ADR-0028 and ADR-0069 (the tools they list as registered: four leave the registry, and `generate_chart` loses its DataStore source), ADR-0137 §3.1 (the call allowlist goes from 23 names to 19) and ADR-0139 §8 and §12, question 6 (the context file is renamed and holds the readings only; the convergence of the DataStore tools is taken here instead of with #035), as an annex amendment. These ADRs stay Accepted and unedited; this ADR records the revision (ADR-0134 §3 precedence).
- **Honours:** ADR-0041 (the web application neither fills nor reads the in-memory DataStore), ADR-0094 §5 (the rest of the DataStore complex stays for its own ADR), ADR-0008 (English-only codebase).
- **Tags:** ai-service, shirley, tools, prompts, voice-call, legacy, maintainability

---

## Context

Verified against the tree image of 2026-12-23:

1. **Nothing fills the in-memory DataStore at runtime.** It was the data layer of the desktop version; Postgres replaced it. Its only writers are two module shells, `modules/front_office/data_import.py` and `modules/back_office/saa.py`, and neither `web/`, `bot/`, `cli/` nor `services/` imports the `modules` package. ADR-0069 already called the DataStore tools "inert on the web surface".
2. **Four of Shirley's 23 tools can therefore never return data:** `list_datasets`, `get_dataset_summary`, `get_dataset_slice` and `list_analysis_results` (`services/tools/datastore_tools.py`). Each costs a tool definition on every turn and invites a call that can only answer "no datasets".
3. **Her system prompt contradicts itself.** `prompts/Shirley_AnalysisResults_Context.md` says analysis results are written to the DataStore and tells her to "always check `list_analysis_results` first"; `prompts/Shirley_ToolOrchestration_Context.md`, appended right after it, says that store is "empty by design". The first file also describes four `analysis_results.fo_optimizer.*` datasets that nothing writes.
4. **Two more tool texts point at the store.** `generate_chart` offers `data_source="datastore"` beside inline data, and the description of `list_investments` tells the model to prefer it over `list_datasets`.
5. **The voice call offers the same thing.** `services/voice_call/capabilities.py` lists "Uploaded datasets and saved analysis results." among what Shirley can look up, and the call's addendum treats that list as complete.
6. **`services/results_serialization.py`** (459 lines) turns optimiser results into DataStore datasets. Only its own tests and the tests of the DataStore tools import it.
7. **No decision of record covers the removal.** ADR-0139 §12 left the convergence of the DataStore tools with roadmap #035, and ADR-0094 §5 defers the DataStore complex to a follow-up ADR without naming the tools.

The owner's ruling of 2026-12-23: the DataStore is retired and will not come back; no part of it is to stay in use.

## Decision

### 1. The four DataStore tools leave the registry

`list_datasets`, `get_dataset_summary`, `get_dataset_slice` and `list_analysis_results` are unregistered and `services/tools/datastore_tools.py` is removed. The registry holds 19 tools. The voice call's allowlist (ADR-0137 §3.1) stays equal to the registry and holds the same 19.

### 2. `generate_chart` plots inline data only

The arguments `data_source`, `datastore_key`, `columns` and `date_range` are removed; `inline_data` is required. The tool keeps its place in the registry and its class (ADR-0028). Charts of portfolio data go through `get_investment_data` and `render_chart` as before (ADR-0048).

### 3. No prompt names the store

- `prompts/Shirley_AnalysisResults_Context.md` becomes `prompts/Shirley_ReadingDesk_Context.md` and keeps the Reading Desk section only. The dataset schemas and the rules built on `list_analysis_results` go.
- The paragraph on the "legacy in-memory store" leaves `prompts/Shirley_ToolOrchestration_Context.md`.
- The sentence on `list_datasets` leaves the description of `list_investments`.
- `prompts/Soul_Shirley.md` and `prompts/Soul_Shirley_call.md` are not touched.

### 4. The call prompt loses one capability line

"Uploaded datasets and saved analysis results." is removed. The line is part of the call prompt, so the definition hash changes and the vendor agent is brought in line at the next call start (ADR-0137).

### 5. `services/results_serialization.py` is removed

With its tests. Nothing else imported it.

### 6. Not decided here

- `core/data_store.py`, `core/persistent_data_store.py`, the `data_store_entries` table, the DataStore-bound reporting engine, the module shells and the `matplotlib` / `squarify` dependencies stay as they are. They remain roadmap #035 and need the ADR that ADR-0094 §5 announces. `generate_chart` still renders with matplotlib.
- A tool that hands Shirley the Portfolio Optimizer's results from the database is a feature of its own and is not built here.

## Rationale

A tool that cannot answer is worse than no tool: the model pays for its definition, may call it, and then has to explain an empty store to the user. The prompt paragraph that excused this ("empty by design") was a patch on the symptom. Removing the tools removes the need for the excuse, and the contradiction between the two context files with it.

The slice can be cut without the rest of #035 because it has no consumer: no runtime path writes what these tools read. The rest of the DataStore complex is different — the reporting engine shares calculations with the web review — and stays with its own decision.

## Alternatives Considered

- **Leave everything until #035.** Rejected: #035 is not scheduled, and until then every turn carries four dead tools and a prompt that argues with itself.
- **Keep the tools and fill the store from Postgres.** Rejected before, in ADR-0047 and ADR-0069: it re-creates a tenant-blind global singleton next to the database.
- **Keep `data_source` on `generate_chart` with the single value `inline`.** Rejected: an argument with no choice is noise in a tool definition.
- **Keep the name `Shirley_AnalysisResults_Context.md`.** Rejected: the file would describe readings under a name that says analysis results.

## Consequences

### Positive

- Shirley's tool list shrinks from 23 to 19, and every tool on it can return data.
- Her system prompt loses about 70 lines and no longer contradicts itself.
- About 1,000 lines of production code and their tests leave the tree.

### Negative / accepted

- A question about an optimisation result gets no special guidance any more. In practice nothing changes: the tool she was sent to always answered that the store was empty.
- A model that copies an old `generate_chart` call from the history of a conversation begun before the upgrade passes `data_source`; the call fails as any call with an unknown argument does, and the tool definition shows the current arguments.
- Every voice-call agent is provisioned again at its next call start.

### Neutral / follow-ups

- Roadmap #035 keeps the rest of the DataStore complex.
- The tests' stand-in tool, until now registered under the name `list_datasets` in fresh registries, is renamed `stand_in_tool`.

## Implementation Notes

- Prompt P-CQ-9. The tripwire tests keep the allowlist equal to the registry and every allowlisted tool covered by exactly one capability line; the counts they pin go from 23 to 19, and the pinned hash of the call prompt changes.
- `docs/tools.md` is generated; its check is a CI step.
- The owner releases the changed prompt texts from the run report before he commits.

## Compliance & Audit Relevance

None of the removed tools could reach tenant data: the store they read is empty in every deployment. Tool trust classes (ADR-0022) and the per-turn gating are unchanged; no tool changes its class.

## References

- ADR-0012, ADR-0022, ADR-0028, ADR-0041, ADR-0047, ADR-0048, ADR-0069, ADR-0094 (§5), ADR-0134 (§3), ADR-0137 (§3.1), ADR-0139 (§8, §12).
- Roadmap #035.

---

## Revision History

| Date       | Author                     | Change                                                     |
|------------|----------------------------|------------------------------------------------------------|
| 2026-12-23 | PortfoliFLOW project owner | Initial draft; accepted the same day; index row added      |
