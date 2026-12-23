# UX Strand A-6 (Watch Desk) — Decision Register

- **Status:** reconstructed from the citations in the tree on 2026-12-23
  (clean-up and quality round, DOC-25). Not a record written at the time.
- **What it holds:** the decisions and record questions of UX strand A-6 —
  the Watch Desk rebuilt on the mockup M-WD-1 v2 (roadmap #070, shipped on
  #069) — that templates, style sheets, tests and `docs/ux/ui-standards.md`
  cite by ID. A row says what the citation says, and where.
- **What it does not hold:** the alternatives that were rejected, and what
  the strand numbered but nothing in the tree cites. The strand's own lists
  and the mockup were kept outside the repository.
- **Governed by:** ADR-0133 (the Watch Desk's briefing and watch-point
  scope), ADR-0116 (the watchpoint registry and signal families) and
  `docs/ux/ui-standards.md`. Where a row and one of them differ, the row is
  wrong.
- **Sections:** §1 `D-UX-A6-n`, the strand's decisions on structure; §2
  `D-A6-n`, the decisions of its prompts, most of them on what a template
  shows when its context does not carry what the mockup shows; §3
  `Q-UX-S-A6-n`, the record questions.
- **Convention:** one row per ID. "Cited in" names modules, not lines, as
  they stood on the date above.
  `tests/regression/test_decision_ids_have_a_register_row.py` fails when the
  tree cites an ID that has no row here.

---

## 1. `D-UX-A6-n` — decisions on structure

What the Section is called, how its lists are built, and the seams the
strand's prompts and tests share.

| ID | What was decided | Cited in |
|---|---|---|
| D-UX-A6-1 | The check clock's next-check span is a partial of its own, so that "Check now" can refresh it out of band: the enqueue moves `next_due_at` to now, and the clock must not keep showing the earlier time. | `web/templates/_partials/watch_desk_briefing_next_beat.html`; tests: `tests/web/test_watch_desk.py` |
| D-UX-A6-2 | The Section is titled "Watch points"; its slug stays `calibration`. | `web/templates/_partials/watch_desk_calibration.html` |
| D-UX-A6-3 | The watch list is one `pf-table`: every family is a group row and, beneath it, a slot row that holds the family's sub-rows in a nested `pf-table`. | `web/templates/_partials/watch_desk_monitor.html` |
| D-UX-A6-4 | The cadence hangs on the clock: the check schedule is rendered inside the Watch points clock's popover, and a save or a refusal re-renders the form inside the open popover. | `web/templates/_partials/watch_desk_cadence_panel.html`, `web/templates/_partials/watch_desk_calibration.html`; tests: `tests/web/test_watch_desk.py` |
| D-UX-A6-5 | The A-6 test seam: the Watch Desk partials name their elements by one attribute family, `data-pf-wd`, with companion attributes for state, count, kind, name and subject; the tests address elements through it (`tests/web/conftest.py`). | tests: `tests/web/conftest.py` |
| D-UX-A6-7 | The Watch Desk's component families in `pf_components.css` are transcribed from the mockup M-WD-1 v2 onto `--ui-*` tokens. | `web/static/css/components/pf_components.css` |
| D-UX-A6-8 | A refused save on the Watch points view answers 422 with the re-rendered form and its reason — the cadence popover, the calibration editor, a preset and a switch. | `web/templates/_partials/areas/_watch_desk_body.html` |

## 2. `D-A6-n` — decisions of the prompts

Numbered in one sequence across the strand's prompts (Briefing, Watch list,
Watch points, Journal). Where a row names a `Q-UX-S-A6-n`, the decision is
the local answer to that record question.

| ID | What was decided | Cited in |
|---|---|---|
| D-A6-24 | The clock's ring is a state ring, not a progress ring: the arc while checks run on a cadence and one has run, the dot alone before the first check, the track alone while checks are disabled or no cadence is set. | `web/templates/_partials/watch_desk_briefing.html` |
| D-A6-25 | The clock's date is the route's; the template never derives it. | `web/templates/_partials/watch_desk_briefing.html` |
| D-A6-26 | The cadence is shown as the raw schedule key spelt as words (`every_6h` reads "every 6h"). | `web/templates/_partials/watch_desk_briefing_next_beat.html` |
| D-A6-27 | The head's primary, "Check now", renders unconditionally: the head is drawn before the lazy body knows whether a schedule exists. Without one the POST answers with the no-schedule note. | `web/templates/_partials/watch_desk_briefing_primary.html`; tests: `tests/web/test_watch_desk.py` |
| D-A6-28 | Under the latest briefing the sources line is read from the row's persisted inputs (`pf-sources`), with the tokens and press items in a `pf-more` beneath. | `web/templates/_partials/watch_desk_briefing_latest.html` |
| D-A6-29 | The briefing's stamp omits the mockup's "· N off": the scope rows are not in the context. | `web/templates/_partials/watch_desk_briefing_latest.html` |
| D-A6-31 | The Findings title carries the open count and its bands, derived at request time; the band dot is read off the band's own text. | `web/templates/_partials/watch_desk_briefing.html` |
| D-A6-32 | A finding card's band row states the press tag, not a raised time: the template cannot zone `created_at`, and the Journal carries the stamp. | `web/templates/_partials/watch_desk_card.html` |
| D-A6-33 | "Open case" on a finding is a quiet secondary beside the peer decision set, drawn by one partial for both placements. | `web/templates/_partials/watch_desk_opencase_form.html` |
| D-A6-41 | The watch list renders every family's slot with the page and closes it with `hidden`: there is no per-family fragment route, and every row stays in the document. The chevron toggles the slot in place. | `web/static/css/components/watch_desk.css`, `web/templates/_partials/watch_desk_monitor.html` |
| D-A6-43 | A quota row carries no display name, so its label is derived from the key. | `web/templates/_partials/watch_desk_watch_row.html` |
| D-A6-44 | The sensitivity cell shows "customised" or nothing: the monitor row does not know the preset, and claiming "Standard" would be an invention. | `web/templates/_partials/watch_desk_watch_row.html` |
| D-A6-45 | Mute has no menu item of its own: the drawer that Adjust opens is the one place it is written, and it carries the breach-locked rule. | `web/templates/_partials/watch_desk_watch_row.html` |
| D-A6-46 | A family this tenant watches nothing of is one group row without a chevron and without a slot, named with its add affordance: an empty group would be noise, a silently missing one would hide the capability. | `web/templates/_partials/watch_desk_monitor_signals.html` |
| D-A6-48 | In the sensitivity editor Keep empties the form's own parent — the slot cell on the monitor and on the Watch points list alike. | `web/templates/_partials/watch_desk_sensitivity_editor.html` |
| D-A6-49 | A triggered signal meter is toned through its `data-pf-wd-state` in the scoped sheet, never through the shared quota modifier class: the signal fragment may not carry "breach" in its markup (ADR-0116 §4). | `web/static/css/components/watch_desk.css`, `web/templates/_partials/watch_desk_monitor_signal_row.html`, `web/templates/_partials/watch_desk_monitor_signals.html` |
| D-A6-50 | In the watchpoint form Keep empties the form's own parent as well: the editor slot cell, or `#dc-watchpoint-new` for a new watchpoint. | `web/templates/_partials/watch_desk_sensitivity_editor.html`, `web/templates/_partials/watch_desk_watchpoint_form.html` |
| D-A6-60 | The Watch points clock states the schedule half only, because its context carries no last-check stamp: the arc while checks run on a cadence, the dot alone while a cadence is set but checks are disabled, the track alone before a cadence is set. | `web/templates/_partials/watch_desk_calibration.html` |
| D-A6-61 | The check-schedule popover has no primary: Save is a default button. | `web/templates/_partials/watch_desk_cadence_panel.html` |
| D-A6-62 | "Off since … · name" is not rendered on a family row, for want of the scope revision in the context. | `web/templates/_partials/watch_desk_family_rows.html` |
| D-A6-63 | A family row's sub line is the mockup's sentence stripped of every figure and set name the context does not carry. | `web/templates/_partials/watch_desk_family_rows.html` |
| D-A6-64 | A family's switch posts on change and carries no `name`: the wanted state travels in `hx-vals`, so the checkbox state never reaches the route as a stray field. | `web/templates/_partials/watch_desk_family_rows.html` |
| D-A6-65 | The preset is a `pf-seg` — radios and labels — that posts on change. "Custom" is a state shown beside it, never a radio, because the route refuses it as a choice. | `web/templates/_partials/watch_desk_family_rows.html`; tests: `tests/web/test_watch_desk.py` |
| D-A6-66 | A member sees the same state read-only: a disabled switch and the preset as text, with no request anywhere in the rows. | `web/templates/_partials/watch_desk_family_rows.html` |
| D-A6-68 | The calibration editor's outcome bar is the form's `pf-actionbar`: the SAA save-bar pattern — an explicit save with a dirty state — without its `position: fixed` class. | `web/templates/_partials/watch_desk_calibration_editor.html` |
| D-A6-70 | "Retire…" opens the confirmation in a hidden slot row beneath the watchpoint, with no native confirm; its Retire writes a retiring version. | `web/templates/_partials/watch_desk_watchpoint_list.html` |
| D-A6-72 | HTMX is allowed to swap a 422 for exactly the Watch points view, so that a refusal's reason reaches the operator. The Briefing's resolve 422 keeps HTMX's default. | `web/templates/_partials/areas/_watch_desk_body.html` |
| D-A6-76 | The popover's Close is scoped to its own clock: the Briefing's head carries a clock-change link too, and it comes first in the document. | `web/templates/_partials/watch_desk_cadence_panel.html` |
| D-A6-87 | In the Journal a written briefing sits in a slot row that is closed on load. | `web/templates/_partials/watch_desk_journal_days.html` |
| D-A6-108 | The written briefing keeps a reading measure of 78ch and scrolls inside its wrapper past three quarters of the viewport, on the Briefing view and in the Journal slot. | `web/static/css/components/watch_desk.css` |

## 3. `Q-UX-S-A6-n` — record questions

A record question marks a point where the shared vocabulary of
`docs/ux/ui-standards.md` does not cover what the Watch Desk needs. Each row
names the gap and the local answer, which is scoped to `.pf-watch-desk` in
`web/static/css/components/watch_desk.css` or taken in a template, and which
stands until the record admits or rejects it. A question that is answered
leaves its row with an addendum sentence saying how.

| ID | What was decided | Cited in |
|---|---|---|
| Q-UX-S-A6-1 | `pf-state` lacks the states the Watch Desk needs. They are scoped to `.pf-watch-desk` until the record admits them; Cases and the Reading Desk scope theirs the same way and name this question. | `web/static/css/components/cases.css`, `web/static/css/components/reading_desk.css`, `web/static/css/components/watch_desk.css`; docs: `docs/ux/ui-standards.md` |
| Q-UX-S-A6-3 | A real progress ring needs a figure the briefing context does not carry. Until then the ring states a state (D-A6-24). | `web/templates/_partials/watch_desk_briefing.html` |
| Q-UX-S-A6-4 | The briefing context carries no cadence label. Until then the raw schedule key is spelt as words (D-A6-26). | `web/templates/_partials/watch_desk_briefing_next_beat.html` |
| Q-UX-S-A6-5 | Cited with D-A6-28 for the sources line under a briefing: `pf-sources`, with the tokens and press items in a `pf-more` beneath. The citation does not state the question itself. | `web/templates/_partials/watch_desk_briefing_latest.html` |
| Q-UX-S-A6-6 | The mockup's standing note (`pf-note--standing`) is not a modifier of the tree. Until the record names a standing tone, the family note keeps the finding column's measure, scoped. | `web/static/css/components/reading_desk.css`, `web/static/css/components/watch_desk.css` |
| Q-UX-S-A6-7 | The scope rows are not in the briefing context, so the stamp cannot say "· N off" (D-A6-29). | `web/templates/_partials/watch_desk_briefing_latest.html` |
| Q-UX-S-A6-8 | A template cannot zone `created_at`, so a finding card shows no raised time (D-A6-32). | `web/templates/_partials/watch_desk_card.html` |
| Q-UX-S-A6-9 | The vocabulary has no vertical-stack primitive. The Briefing and the Watch points view stack their blocks with scoped rules carrying the mockup's gaps. | `web/static/css/components/watch_desk.css` |
| Q-UX-S-A6-10 | `pf-table` has no slot that is rendered with the page and toggled on the client. The watch list closes its slots with `hidden` (D-A6-41) and scopes the closed look back, because the shared `:has()` writer reads a filled slot as open. | `web/static/css/components/watch_desk.css`, `web/templates/_partials/watch_desk_monitor.html`; docs: `docs/ux/ui-standards.md` |
| Q-UX-S-A6-11 | A quota row has no display name in its context; the label is derived from the key (D-A6-43). | `web/templates/_partials/watch_desk_watch_row.html` |
| Q-UX-S-A6-12 | The monitor row does not know a subject's preset; the sensitivity cell shows "customised" or nothing (D-A6-44). | `web/templates/_partials/watch_desk_watch_row.html` |
| Q-UX-S-A6-13 | A number field that reads two notations owes an echo of the value as read. The Watch Desk's decimal field refuses inline through the section's one error idiom, without that echo. | `web/templates/_partials/watch_desk_watchpoint_form.html`; docs: `docs/ux/ui-standards.md` |
| Q-UX-S-A6-14 | The modifiers of `pf-meter` spell the quota vocabulary, which a signal may not use. A triggered signal meter is toned off its hook (D-A6-49). | `web/static/css/components/watch_desk.css` |
| Q-UX-S-A6-15 | A group's sub-rows are a `pf-table` nested in the slot cell, which the family pads to nothing; a scoped rule gives it room. | `web/static/css/components/watch_desk.css` |
| Q-UX-S-A6-16 | The Watch points context carries no last-check stamp, so its clock shows the schedule half only (D-A6-60). | `web/templates/_partials/watch_desk_calibration.html`; docs: `docs/ux/ui-standards.md` |
| Q-UX-S-A6-18 | The scope revision is not in the context, so "Off since … · name" is not rendered (D-A6-62). | `web/templates/_partials/watch_desk_family_rows.html` |
| Q-UX-S-A6-19 | Whether an Area may let HTMX swap a 422: allowed on the Watch points view only (D-A6-72); the Briefing's resolve 422 targets the whole feed and keeps the default. | `web/templates/_partials/areas/_watch_desk_body.html` |
| Q-UX-S-A6-20 | `pf-setting` has no pending state for the family whose switch-off awaits its confirmation; it is scoped. | `web/static/css/components/watch_desk.css` |
| Q-UX-S-A6-21 | `pf-note` has no actions slot. The confirmation's acts sit in the note's third column side by side, scoped. | `web/static/css/components/watch_desk.css` |
| Q-UX-S-A6-22 | `pf-check` carries the form stack's top margin, which sets it off the popover foot's centre line; scoped to zero there. The Reading Desk's note with two acts refers to this question. | `web/static/css/components/reading_desk.css`, `web/static/css/components/watch_desk.css` |
| Q-UX-S-A6-23 | `pf-more` is prose on demand, and its `p` rule outranks the zero margins of the families Advanced tuning holds; scoped. | `web/static/css/components/watch_desk.css` |
| Q-UX-S-A6-24 | `pf-popover` stacks its children, but the schedule popover's one child is the form its swap re-renders; the form lends the popover its children (`display: contents`), scoped. | `web/static/css/components/watch_desk.css` |
| Q-UX-S-A6-26 | Prose and an action in a `pf-table` slot: the record names only drawers and nested tables for a slot. The written briefing's slot gets the mockup's room, scoped. | `web/static/css/components/watch_desk.css` |
| Q-UX-S-A6-27 | `pf-filters` has no trailing-note slot and does not size a `pf-seg`. The Journal's immutability note and its Kind seg are placed by scoped rules. | `web/static/css/components/watch_desk.css` |
| Q-UX-S-A6-29 | The Journal row carries no sources dict yet, so its briefing slot cannot show the full sources line. | docs: `docs/ux/ui-standards.md` |
| Q-UX-S-A6-31 | A reading measure and a scroll container for long prose (D-A6-108). The Reading Desk's block measure refers to this question. | `web/static/css/components/watch_desk.css` |
