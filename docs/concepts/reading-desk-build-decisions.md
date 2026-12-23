# Reading Desk — Build Decision Register

- **Status:** reconstructed from the citations in the tree on 2026-12-23
  (clean-up and quality round, DOC-25). Not a record written at the time.
- **What it holds:** the decisions of the Reading Desk build (roadmap #095)
  that the tree cites as `D-RD-<strand>-<n>`. A row says what the code or a
  document says about a decision, and where.
- **How it relates to `RD-D-n`:** the `RD-D-n` decisions are the concept's.
  They were taken before the build, are recorded in
  `docs/concepts/reading-desk-concept.md` §10 and were carried into ADR-0139.
  The `D-RD-<strand>-<n>` decisions were taken while the strands were built
  and work an `RD-D` decision or an ADR clause out in detail. The two
  families are not renumberings of each other.
- **What it does not hold:** the alternatives that were rejected, and the
  build's decisions that nothing in the tree cites — the build numbered about
  sixty in strand 2 alone. Its own decision lists and the mockup M-RD-1 were
  kept outside the repository.
- **Governed by:** ADR-0139 (readings as the reading memory), ADR-0140 (audit
  images of readings) and ADR-0141 (the reading excerpt in a case). Where a
  row and an ADR differ, the ADR holds and the row is wrong.
- **Strands:** 1 — Foundation; 2 — Surface (`D-RD-2-1` to `D-RD-2-20` were
  approved with the mockup, the later ones decided in the build); 3 — Shirley
  and Cases.
- **Convention:** one row per ID. The tests cite two ranges,
  `D-RD-3-15…17` and `D-RD-3-18…20`; the rows are for the IDs they name.
  "Cited in" names modules, not lines, as they stood on the date above.
  `tests/regression/test_decision_ids_have_a_register_row.py` fails when the
  tree cites an ID that has no row here.

---

## 1. `D-RD-<strand>-<n>`

In the order of the strands.

| ID | What was decided | Cited in |
|---|---|---|
| D-RD-1-1 | The keyword editor starts empty: the document type's fields are read anyway, and the editor holds only extra keywords. | `web/routes/scraper.py`; tests: `tests/web/test_scraper_section.py` |
| D-RD-1-3 | Superseded by D-RD-2-5, which now rules a file attached more than once in one upload. The code cites it only as superseded. | `web/routes/scraper.py` |
| D-RD-1-10 | The resolved model is shown read-only, in a hint line that names the Admin field which sets it. There is no picker and no input-shaped value box. | tests: `tests/web/test_scraper_section.py` |
| D-RD-1-12 | While the upload posts, "Read documents" is disabled and "Uploading…" shows. | tests: `tests/web/test_scraper_section.py` |
| D-RD-1-13 | Each progress frame names the file being read; the last one finishes the run view. | tests: `tests/web/test_scraper_section.py` |
| D-RD-1-14 | A confirm of a run that is no longer held answers 404 with a notice fragment. | tests: `tests/web/test_scraper_section.py` |
| D-RD-2-2 | The Section opens on Read for `owner` and `member`; an `auditor` gets no Read tab and lands on Library; only `owner` gets the Retention tab. What a role cannot use is not rendered. | `web/routes/reading_desk.py`, `web/routes/scraper.py`, `web/templates/_partials/reading_desk_frame.html`, `web/templates/_partials/reading_desk_reading.html` |
| D-RD-2-4 | The model is not submitted: it is resolved on the server per run and named in the line under the action bar. The refusal for a model outside the capability map is the one place the Section names the supported models. | `web/routes/scraper.py`, `web/templates/_partials/scraper_section.html`; tests: `tests/web/test_scraper_section.py` |
| D-RD-2-5 | Already read: when a file of the upload already has a live reading in the tenant, the run is stashed and the response asks what to read; the files stay in the run store, so neither answer needs a second upload. A file attached more than once in one upload — the same bytes under any name — is read once, under its first name, and the answer says so. Supersedes D-RD-1-3. | `web/routes/scraper.py`, `web/templates/_partials/scraper_dedup.html`; tests: `tests/web/test_scraper_section.py` |
| D-RD-2-6 | A run in progress is one frame updating in place. Its closing line says what was read, in what time, and what became of it. | `web/routes/scraper.py`, `web/templates/_partials/scraper_progress.html`, `web/templates/_partials/scraper_results.html`; tests: `tests/web/test_scraper_section.py` |
| D-RD-2-7 | The progress frame says what a long document and leaving mean and what Cancel does: the Library can be opened meanwhile; Cancel stops the run after the file being read; that file is still saved, the files after it are not read. | tests: `tests/web/test_scraper_section.py` |
| D-RD-2-8 | One run at a time: "Read documents" is disabled while a run streams and while the already-read notice waits for its answer. | `web/static/js/scraper.js` |
| D-RD-2-9 | The keyword editor starts empty and folded. | `web/templates/_partials/scraper_section.html` |
| D-RD-2-10 | A result block of a run and the stored reading show the same thing: the run view renders each file as the body of its reading, through the reading's own projection. | `services/reading_desk/compose.py`, `web/routes/scraper.py`, `web/templates/_partials/scraper_results.html`; tests: `tests/web/test_scraper_section.py` |
| D-RD-2-11 | The findings are a table, followed by the fields that were not found. | `web/templates/_partials/reading_desk_findings_table.html` |
| D-RD-2-12 | Values are shown as stored. Amended by D-RD-2-36 for the grouping of thousands. | `web/routes/reading_desk.py`; docs: `docs/adr/0141-cases-the-reading-excerpt.md` |
| D-RD-2-14 | The address of a removed reading answers with its identity and removal only; that context is built by its own function. | `web/routes/cases.py`, `web/routes/reading_desk.py`, `web/templates/_partials/reading_desk_library_rows.html`, `web/templates/_partials/reading_desk_reading_removed.html`; docs: `docs/adr/0141-cases-the-reading-excerpt.md` |
| D-RD-2-15 | Assigning by hand is one panel with two action groups — to an investment, or to a manager name — and Unassign for a reading that is assigned; owner and member only. "Assign" on a proposal in a result block answers in the proposal's place. | `web/templates/_partials/reading_desk_assign.html`, `web/templates/_partials/reading_desk_assigned.html`, `web/templates/_partials/reading_desk_proposal.html` |
| D-RD-2-16 | Removing a reading: the confirmation is inline and verbatim, asks for a reason, and offers the danger button, then the quiet way out; owner and member only. | `web/templates/_partials/reading_desk_remove.html` |
| D-RD-2-18 | The Retention pane: the owner sets an age, previews what a run would remove, confirms, and sees the runs so far. The tab, the pane and both routes exist for the owner only. | `web/templates/_partials/reading_desk_retention.html` |
| D-RD-2-19 | "Documents read" on the investment page appears only for an investment with live readings. Each row shows fixed key findings by document type, in a fixed order; a type that is not named shows none. | `web/routes/investments.py`, `web/templates/investments/_readings_section.html`, `web/templates/investments/detail.html` |
| D-RD-2-22 | A reading has an address, `/assistants/readings/<number>`; a case's link back to a reading targets it. | `web/routes/cases.py`; docs: `docs/adr/0141-cases-the-reading-excerpt.md` |
| D-RD-2-35 | The two inline styles of the "Documents read" section are the mockup's. | `web/templates/investments/_readings_section.html` |
| D-RD-2-36 | A plain number's thousands are grouped for display, on the reading and wherever its projection is used; the stored value stays as it is. Amends D-RD-2-12. | `web/routes/investments.py`, `web/routes/reading_desk.py`, `web/templates/_partials/reading_desk_findings_table.html`; tests: `tests/web/test_reading_desk_routes.py`, `tests/web/test_scraper_section.py`; docs: `docs/adr/0141-cases-the-reading-excerpt.md` |
| D-RD-2-41 | Keep lives on a live reading's page, for owner and member: a fifth column with the two Keep gestures of a finding that can be kept. A result block of a run offers no Keep. | `web/templates/_partials/reading_desk_findings_table.html`; tests: `tests/web/test_scraper_section.py`; docs: `docs/adr/0141-cases-the-reading-excerpt.md` |
| D-RD-3-1 | A tombstone is never shown to Shirley: a removed reading is out of the list and the search, and `get_reading` answers it with the same line as an unknown number. | `services/tools/reading_tools.py`; tests: `tests/assistants/test_reading_tools.py` |
| D-RD-3-3 | A search hit shows up to three matching lines of a reading's search text. | `services/tools/reading_tools.py` |
| D-RD-3-4 | The `source` of the reading tools' envelope is fixed text with the prefix `reading-desk:`, never a reading's. | `services/tools/reading_tools.py` |
| D-RD-3-5 | The reading tools break the registry's delimiter — `<` before `external_content`, in any case — wherever it appears in a string taken from a reading. The registry's wrapper uses the same pattern. | `services/tool_registry.py`, `services/tools/reading_tools.py` |
| D-RD-3-9 | A `List` value prints its entries beneath the label line, one indented line per stored line. | `services/tools/reading_tools.py` |
| D-RD-3-15 | A `reading_excerpt` in a case renders its passage "as read" with its provenance, from the payload alone: no Open, and `R-nnnn` is the link to the reading. Cited as the start of the range D-RD-3-15…17. | tests: `tests/web/test_cases_area.py` |
| D-RD-3-18 | A `document` figure kept from a reading shows `R-nnnn, p. n` in its chip; another source hides it, and the stored `source_ref` stays. Cited as the start of the range D-RD-3-18…20. | tests: `tests/web/test_cases_area.py` |
| D-RD-3-20 | Cited as the end of both ranges above, for how a case renders what was kept from a reading. | tests: `tests/web/test_cases_area.py` |
| D-RD-3-22 | In the file text and in `get_case` a `reading_excerpt` reads its passage on the kept line and, one indent deeper, "as read" with the page, the file name and `R-nnnn` — never its type or document date. The line bound never cuts that provenance line. | tests: `tests/assistants/test_case_tools.py`, `tests/services/cases/test_file_text.py` |
| D-RD-3-23 | Keep on a live reading's page addresses an item by its index in the stored list; the gestures and their answer slots carry that index. Without a target, Keep answers the picker. | tests: `tests/web/test_reading_desk_routes.py` |
| D-RD-3-25 | The Reading Desk's Keep picker offers its places and cases, and the no-case state. | tests: `tests/web/test_reading_desk_routes.py` |
| D-RD-3-27 | What is kept is built on the server from the stored reading alone, addressed by the item's index; nothing else a form posts is used. A posted closed or foreign case answers 409; a stale brief answers the picker. | `services/reading_desk/keep.py`; tests: `tests/web/test_reading_desk_routes.py` |
| D-RD-3-28 | The picker's choice keeps there and becomes the brief: the kept line answers `HX-Trigger` `pf:case-kept`, and `pf:brief-changed` when a posted target became the brief. | `web/routes/reading_desk.py`; tests: `tests/web/test_reading_desk_routes.py` |
| D-RD-3-29 | No deduplication: the same quote kept twice writes twice, and Undo of the second leaves the first. | tests: `tests/web/test_reading_desk_routes.py` |
| D-RD-3-30 | A kept finding carries the stored value with its unit, never the grouped display string. Its label is the finding's label, or its key when the label is blank. | `services/reading_desk/keep.py`; tests: `tests/services/reading_desk/test_reading_desk_keep.py`, `tests/web/test_reading_desk_routes.py` |
| D-RD-3-32 | A one-shot call made with `max_retries=0` raises a server error after one request, without retries. | tests: `tests/characterization/test_ai_service_core.py` |
