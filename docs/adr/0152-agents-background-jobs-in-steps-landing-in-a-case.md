# ADR-0152: Agents — Background Jobs in Steps, a Budget per Person, Landing in a Case as a Proposal Package

- **Status:** Accepted (2026-12-28)
- **Date:** 2026-12-28
- **Deciders:** PortfoliFLOW project owner
- **Implements roadmap item:** #089 (Agents: background Shirley jobs landing in a case)
- **Amends:** ADR-0144 §1.1 and §10 (what a turn's key names; the sentence "a job will run as a turn under its owner's key"), ADR-0138 §7 (one more system line, `job_ended`) and §8 (a package that an agent hands in may rest on outside content), ADR-0112 §3 (one new declaration, `agents`), ADR-0143 finding 1 (one more consumer of the privileged engine in the web process), as an annex amendment. These ADRs stay Accepted and unedited; this ADR records the revision (ADR-0134 §3 precedence).
- **Honours:** ADR-0022 (trust classes and per-turn gating), ADR-0023 (the Fetcher discipline), ADR-0050 (chat histories stay in process memory; a job has no part in them), ADR-0112 §4b and ADR-0142 (every call carries its own resolution, never stashed), ADR-0138 §8 (nothing reaches the working file until an item is accepted), ADR-0146 (the model that answered is recorded), ADR-0010 (one process-wide `AIServiceCore`), ADR-0008 (English-only codebase).
- **Tags:** ai-service, shirley, agents, cases, concurrency, multi-tenant, security, confidentiality, tools, bait-vait

---

## Context

A multi-step ask — "prepare the general meeting of fund X" — runs longer than a chat turn. Today the person's next turn waits behind it, a turn ends after ten tool rounds, and the result lives only in the chat history, which is process memory. The owner decided on 2026-12-28 that Shirley takes such a task over as an **agent**: she works through it in the background and hands in a result.

Carried in (owner, 2026-12-28; roadmap #089 and the rulings of the ADR chat):

- The result lands in a case as a proposal package, accepted item by item. An agent proposes; it never writes into the working file.
- A person can have about four turns at work at the same time. A limit per tenant stands beside it, and the machine has a ceiling an operator can set — it matters most in the test phase; with paying tenants the machine grows.
- Agents are visible and under control: which one works on what, since when and at which step, a look at what it has done so far, and a stop. A changed ask is a stop and a new start.
- A job is a sequence of steps, not one long turn.
- **A tenant's holdings are treated as a secret.** No job may be a path on which a portfolio leaves the instance.

Verified against the tree image of 2026-12-28 (version `2026.12.0`, ADR head `0151`, migration head `b039`):

1. **The turn gate orders turns per person and caps the process.** `services/turn_gate.py` queues a turn under a `TurnKey` of tenant and user; turns of one key run one after the other, and at most `AI_TURN_CONCURRENCY_LIMIT` turns run in the process (1 to 16, default 4, never measured with several people at work). The slot queue is first in, first out. ADR-0144 §10 expected a job to "run as a turn under its owner's key" — under that sentence a job and its owner's live conversation would wait for each other.
2. **The ceiling counts `stream_response` turns only.** The one-shots through `run_synthesis` execute no tools and are not counted (ADR-0144 §2.3).
3. **A turn ends after ten tool rounds** (`_MAX_TOOL_ITERATIONS` in `services/ai_service_core.py`) with a fixed sentence in its answer.
4. **The seed of a job exists twice.** The voice call's `ask_shirley` job is a record in process memory (`services/voice_call/jobs.py`) driven by a task of the web process, with a cancel flag the runner reads at every event. The landing place exists in full: `case_proposals`, the writers of the `job_requested` and `job_landed` lines (`services/cases/system_lines.py`), and the forced tool `propose_for_file` with its parser (`services/cases/proposals.py`: seven kinds, at most twelve items). The only emitter so far is the dock's *Summarise into the file*.
5. **The registry holds 19 tools:** 14 `READ_INTERNAL`, four `READ_EXTERNAL_UNTRUSTED` (`web_research`, `list_readings`, `get_reading`, `search_readings`), one `WRITE_INTERNAL` (`case_add`), and none of class `EXTERNAL_EFFECT`. `stream_response` takes an allowlist, `tool_names`, and `execute_tool` refuses every other name (ADR-0137 §3.1).
6. **What `web_research` sends out.** The query goes into one model call, the feed filter, on the tenant's research endpoint (ADR-0132), and into the application log. The requests to the web go to the allowlisted feeds and to article addresses taken from those feeds, each checked against the allowlist after redirects (`services/web_research/service.py`). No address carries text a model chose.
7. **A generated document keeps a link only where it points inside.** On acceptance an `href` into the case or a linked investment is kept; any other is dropped and the source stays a label (D-CS-B-98).
8. **No code reads what a call consumed.** Neither the streaming path nor the one-shots read the usage a response reports.
9. **A turn's resolution hangs on tenant and user, not on a session.** `_resolve_llm_through` in `web/routes/chat.py` needs the request only for the default base URL.
10. **One web process.** The gate, the chat histories and the call jobs are its memory; the built-in scheduler (ADR-0117) runs inside it. A restart — every upgrade is one — loses what is in memory.

Audit relevance: an AI component that works unattended on a tenant's data and spends on the tenant's key (BAIT/VAIT: access control, tenant separation, outsourcing and data flows; ISO 25010: Security — confidentiality, accountability; Reliability — recoverability).

## Decision

### 1. What an agent is

1. **An agent is Shirley working on a job.** A job has one ask in the person's words, belongs to the person who started it, and belongs to one case. There is no second persona and no second Soul: `prompts/Soul_Shirley.md` stays byte-identical, and what an agent is told beyond it is prompt text in code, as the proposal call's is.
2. **An agent proposes.** Its one result is a proposal package on its case (ADR-0138 §8). It writes nothing into a working file, books nothing, sends nothing.
3. **A person starts a job; the program never does.** No schedule, no finding of Irene's and no event starts one.

### 2. A job runs in steps

A job passes four stages. Each is recorded as it starts and as it ends (§11).

1. **Plan.** One call through `run_synthesis` with its tool forced and no registry tool offered. It reads the ask and the case's working file as text, and answers with at most **six work steps** — a title and an instruction each — and at most **three press queries**. The plan is stored before anything else happens.
2. **Press.** The runner itself runs each planned query through the web research service and stores what comes back as the note of that step. No model chooses a query at this stage.
3. **Work steps.** Each is one `stream_response` turn through the turn gate with a conversation of its own: the ask, the plan, the step's instruction and the notes of the steps before it, bounded. Its answer is the step's note. The ten-round cap of a turn applies to each step; a step that reaches it ends with what it has.
4. **Compose.** One call through `run_synthesis` with `propose_for_file` forced. It reads the working file and the notes and answers with the package, which the existing parser normalises and the existing repository lands.

The person sees the plan's step count from the start: "step 3 of 6", not a time.

### 3. Turn rules — ADR-0144 amended

1. **A key names a person or one of that person's jobs.** `TurnKey` gains the job. A job's work steps run under the job's key; they wait for no live turn and no live turn waits for them. ADR-0144 §1.2 holds as written: turns of one key run one after the other.
2. **A person's live turns stay serial.** The typed turn, the voice call and Telegram share one key as today; two live conversations at once would share one history.
3. **A person has at most three jobs running.** With the live conversation that makes four turns at work for one person.
4. ADR-0144 §10, third item, reads from this ADR on: *a job runs its work steps as turns under a key of its own, never under its owner's.*

### 4. Limits on the machine and per tenant

1. **The machine's ceiling stays `AI_TURN_CONCURRENCY_LIMIT`.** It counts live turns and work steps alike.
2. **`AGENT_CONCURRENCY_LIMIT`** is the number of jobs that may run on the machine at the same time. It is an environment setting between 0 and the ceiling minus one, checked at start-up; unset, it is the ceiling minus one. At least one place is therefore never taken by an agent. A value of 0 switches agents off on the machine.
3. **`AGENT_JOBS_PER_TENANT`** is the number of jobs that may run for one tenant at the same time; default 3, checked at start-up.
4. **A job that may not run yet is queued**, in arrival order, and says why: the person's three, the tenant's limit or the machine's. A person holds at most six unfinished jobs; the seventh start is refused with a fixed text.
5. **A job gives its place in the gate back after every step.** A live turn that finds the ceiling reached waits for one step to end, not for a job.
6. The defaults are operating facts. A changed default is a code and changelog change, not a revision of this record.

### 5. The limits of one job, and what it consumed

1. **Hard limits, fixed when the job starts and stored with it:** six work steps, three press queries, ten tool rounds per step, twenty minutes from start to compose, and a token budget of 800,000 tokens over all model calls of the job. The values are defaults in one module; §4.6 applies.
2. **A job that reaches a limit hands in what it has.** Before each step the runner checks the time and the budget; when either is used up it skips the remaining steps and composes. The package then says at which step the job ended and why. Five minutes after the time limit a job that still runs is ended as failed.
3. **Usage is read and recorded.** The core asks the endpoint for the usage of each call and the runner adds it up per step and per job. A call that reports none is counted by an estimate from its text, and the record marks the figure as estimated. The press stage's own model calls are not counted; the three queries bound them.
4. **The surface shows tokens.** An amount of money is shown only if the build finds the endpoint's reported cost reliable; otherwise it is a follow-up.
5. **The model is the requester's Shirley model**, resolved per call and never stashed (ADR-0112 §4b), and recorded per step (ADR-0146).

### 6. Outside content, and the confidentiality of the holdings

A job reads the tenant's book and it reads content from outside — press, and the readings of third-party documents. Two things are protected separately: the working file from content nobody selected, and the book from leaving.

1. **The channels on which data of a job leaves the instance are these, and no other:**
   - the model calls, to the endpoint the tenant's own credential resolves to;
   - the requests of the press stage, to the allowlisted feeds and to article addresses out of those feeds — none carries text a model chose (finding 6).
2. **An agent's tools are read tools.** The allowlist of a work step holds the `READ_INTERNAL` tools except the two chart tools, and the three reading tools. It never holds `case_add`, never `web_research`, and never a tool of class `WRITE_INTERNAL` or `EXTERNAL_EFFECT`.
3. **What an agent asks the web is settled before it has read anything from outside.** The queries are part of the plan, and the plan call reads only the ask and the working file. The runner runs them as written. This holds whatever a future research backend does with a query.
4. **A tool that hands text chosen by a model to a third party is not an agent's tool.** A search service or a data vendor's query interface (the idea on file for Preqin and Bloomberg) comes onto an agent's allowlist only by a decision of record of its own.
5. **Outside content reaches the package, and the person is told.** The compose call reads notes that rest on press and readings; "Fetcher-free by construction" stays true for the dock's two gestures and is not true for an agent's package. The review block of such a package says that an agent prepared it and names what it read: internal data, readings, press. The barrier is ADR-0138 §8 unchanged — nothing is in the working file until the person accepts the item.
6. **What an agent wrote is shown as text.** Step notes and the plan render as plain text: no markup is interpreted, no address becomes a link, nothing is loaded. A generated document's sources follow D-CS-B-98 (finding 7): press is cited by label.
7. ADR-0022's lock applies inside each work step as in any turn. It has nothing to lock there, because no write tool is on the list.

### 7. Starting a job

1. **A job needs a case, open or waiting.** From a conversation without one the way is *Make this a case* first.
2. **Two gestures start a job:** on the case page, and in the dock under the banner of a case brief, beside *Summarise into the file*. Each takes the ask as text. Owners and members may start; an auditor may not.
3. **The start is one transaction:** the job row, the requested package on `case_proposals`, and the `job_requested` line, which quotes the ask and lifts a waiting case by the existing rule (D-CS-B-127).
4. **A tenant can switch agents off** (§12). While they are off, no gesture renders.

### 8. Stop, failure, restart

1. **Stop.** The requester and the tenant's owners can stop a job at any stage. The runner reads the request at every event of a step and closes the turn. The step record stays; no package item is produced.
2. **A changed ask is a stop and a new start.** A job's ask is never edited.
3. **A job ends without a package** when it is stopped, when a stage fails, when the process restarts under it, when its requester is no longer an active member of the tenant, or when its case was closed. The requested package is then closed without items.
4. **`job_ended` is a new system line** (annex to ADR-0138 §7): written when a job ends without a package, with the reason — `stopped`, `failed` or `interrupted` — as fixed template text. A closed case gets no line; nothing is written to a closed case, and the job's own record says what happened.
5. **Restart.** At start-up the runner walks the tenants and, inside each tenant's context, ends every job recorded as running as `interrupted` and puts the queued ones back in the queue. There is no automatic resume in v1; *Run again* starts a new job with the same ask. The tenant enumeration is one more consumer of the privileged engine in the web process (ADR-0143); the job tables are read and written only inside a tenant's context.
6. **The runner lives in the web process**, as tasks on its loop. A separate worker would stand outside the turn gate.

### 9. Landing

The package lands through the existing contract — `CaseProposalRepository.land`, then `job_landed` with the item count — with no change to `case_proposals`. The job row carries the package's id; that link is how the review block knows a package came from an agent (§6.5). A reference job's result is a generated document with its sources, plus figures and open points as their own items.

### 10. The surface

1. **A Section *Agents* under Assistants**, slug `agents`, beside Shirley and the Reading Desk. It lists the tenant's jobs: who asked, the ask, the case, since when, the state, and the step — "step 3 of 6", or the place in the queue and the reason.
2. **A look inside** opens the job's record: the plan, each step with its title, the tools it called and its note, the usage so far. No raw tool result is shown.
3. **Stop** sits on the row and in the record, for those who may (§8.1). **Run again** sits on an ended job.
4. **The case shows its jobs** in the review block's place: a running job as one line with its step and a stop, a landed one as its package.
5. **A job is visible to whoever can read its case.**

### 11. The record

Two tables under row-level security, with the denormalised `tenant_id` of the case tables (migration `b040`):

- `agent_jobs` — the case, the package, the requester, the ask, the state (`queued` · `running` · `landed` · `stopped` · `failed` · `interrupted`), the reason it waits or ended, the plan, the limits it started with, the usage, and the times it was requested, started and ended; who stopped it and when.
- `agent_job_steps` — one row per stage and step, in order: its kind (`plan` · `press` · `work` · `compose`), title and instruction, the tools called with their arguments, the note, the model, the usage, the times it started and ended, and how it ended.

A step row is written when the step starts and completed when it ends; an ended job's rows are not changed. The record keeps no raw tool result. How long job records are kept is not decided here.

### 12. The tenant's switch — annex to ADR-0112 §3

One declaration, `agents`, with one config field, `enabled`, tenant scope, no environment fallback. **Agents are on unless the tenant's value, stripped and lower-cased, is `"false"`.** The switch sits on the Admin card beside the other AI switches and only an owner sets it.

### 13. Starting by word — the last slice

The typed conversation and the voice call can start a job through one tool, `start_agent`, taking the case's number and the ask. It is of class `WRITE_INTERNAL`, so ADR-0022 locks it after an untrusted read in the turn; it starts a job on the named case only; and the dock shows the start as a line with **Stop**, as `case_add` shows its writes with Undo. This slice is built last and may leave the January release without a successor to this ADR.

### 14. Proof

The suite carries, and the fast tier runs:

- **The allowlist:** a work step is offered exactly the tools of §6.2; a regression guard fails when a tool of class `WRITE_INTERNAL` or `EXTERNAL_EFFECT`, or `web_research`, is on it.
- **The channels:** with a query that carries a marker, no request the press stage sends contains the marker; the plan call is offered no registry tool.
- **The order:** a job's work steps do not overlap; a job's step and its owner's live turn do; a person's fourth job is queued with the person's reason, a tenant's job past its limit with the tenant's, and one past the machine's with the machine's.
- **The limits:** a job past its step, time or token limit composes with what it has and says so; a job past the grace period fails.
- **Stop and restart:** a stopped job leaves its step record, a closed package and a `job_ended` line; a start-up with a running row ends it as `interrupted` and requeues a queued one.
- **The landing:** nothing is in the working file after a job landed; the review block names the agent and what it read.
- **The record:** step notes and the plan render as text — a note carrying markup and an address shows both as characters.

### 15. Not decided here, and not built

- No scheduled or recurring job; no job started by Irene, by a finding or by the program.
- No chart in a job's result; no task templates — the ask is free text.
- No start from Telegram.
- No automatic resume after a restart.
- No research that follows up on what was read (§6.3).
- No approval step between plan and run. The plan is shown, not confirmed.
- Multi-worker operation, and a runner outside the web process.
- Retention of job records; an amount of money per job (§5.4).
- A model setting of its own for agents.

## Rationale

- **Steps instead of one long turn.** A step is a place to stop, to count, to record and to give the slot back. One long turn would hold a place on the machine for the whole job, grow its context with every tool result, and leave nothing behind when the process restarts. The plan also gives the person the one honest measure of progress there is.
- **A key per job keeps the rule a user can be told.** "Shirley answers you one request at a time, and up to three agents work for you beside it." The gate changes by one field.
- **Limits on jobs, not a second class of ticket in the gate.** Because a job runs one step at a time, capping running jobs below the ceiling leaves a place for live turns without any priority rule, and first in, first out stays the only order.
- **The outbound channels are named, and closed by a guard.** A sentence in a prompt does not keep a book confidential; a short list of channels with a test on each does. The acceptance of items protects the working file. It does not protect against data leaving, so that is settled where data could leave: at the tools.
- **Queries before reading costs little today and holds tomorrow.** The press source is a pool of feed items, so a follow-up query would search the same pool. The rule means that no content from outside can ever shape what an agent asks outside, also when a search backend replaces the feeds.
- **A limit hands in, a stop does not.** A limit is the program's decision, and what was spent should produce something. A stop is the person's decision that the ask was wrong.
- **No resume in v1.** Resuming needs every step to be repeatable and its state to be restored. Restarts are rare and the operator picks their time; the record says honestly what happened and a new start is one gesture.
- **The landing contract is reused whole.** ADR-0138 defined `case_proposals` and the two lines "so the runner needs no Cases change"; the one addition is the line that closes a job without a package.

## Alternatives Considered

- **One long turn with a higher round cap.** Rejected: see the first rationale.
- **The job under its owner's key** (ADR-0144 §10 as filed). Rejected: the person's conversation would wait behind their own agent.
- **A separate worker process.** Rejected for v1: it stands outside the gate, which is one process's memory, and the single web process is a constraint many parts already rest on.
- **Refuse a start past the limits instead of queueing.** Rejected: with a small machine in the test phase most starts of a second tester would be refused.
- **A priority class for live turns in the gate.** Rejected: §4.2 and §4.5 give the same effect without a second order.
- **`web_research` on a work step's allowlist.** Rejected: an unattended turn that has read outside content would then choose what goes into the next query.
- **Confirming the plan before the run.** Rejected for v1: it makes every start two gestures and cannot be done from a call. The plan is visible and a stop is one click.
- **Let the agent write through `case_add`.** Rejected by the owner's rule: an agent proposes.
- **Landing an empty package on a stop** instead of `job_ended`. Rejected: "landed, 0 items" does not say that a person stopped the job.
- **A job without a case, landing in the chat.** Rejected: the chat history is process memory, and the case is the inbox ADR-0138 built.
- **Do nothing.** Rejected: roadmap #089 is the January release.

## Consequences

### Positive

- A long ask no longer blocks the person's conversation and its result survives the session.
- What an agent did is on record step by step, with its model and its usage.
- The paths on which holdings can leave a job are two, named, and each under a test.
- Token usage is read for the first time; the same reading can later serve live turns.

### Negative / accepted

- More model calls per ask than a chat turn makes, on the tenant's key. Bounded by §5 and switchable by §12.
- No follow-up research and no charts in a result. Accepted for v1.
- A restart ends running jobs. Accepted; an upgrade is announced.
- The step notes hold model prose about the book in the database. They are under RLS like the case tables; retention is open.
- One more consumer of the privileged engine, for one enumeration at start-up.

### Neutral / follow-ups

- The live conversation has the property this ADR closes for agents only in part: a typed turn can call `web_research` after it has read outside content. Finding 6 means no address carries the query today. Whether ADR-0022's lock should extend to tools of §6.4's kind is a question for the day such a tool is proposed.
- `WebResearchService` logs each query at INFO, and a planned query names a holding. Whether queries belong in the log is an item for the improvement register.
- The default ceiling of four has not been measured with several people and agents at work. The first walk on the hosted instance confirms or corrects it and the two new settings.
- The glossary gains **Agent** and **Job** with the build (ADR-0134 §2), set apart from `AGENTS.md`, which instructs coding agents.
- `docs/roadmap.md` and `CHANGELOG.md` record the change with the track's last prompt.

## Implementation Notes (pointers for the build kickoff; not prompts)

- **AG-1 — record and rules.** Migration `b040` and the two repositories; `TurnKey` with the job and the guard over the call sites; the two settings in `web/settings.py` with their start-up checks; the queue and its three reasons; the `agents` declaration.
- **AG-2 — the loop.** A package `services/agents/`: the plan tool and its parser, the runner with the four stages, the allowlist of §6.2 and its guard, limits, usage reading in `services/ai_service_core.py`, stop, the start-up walk in the web lifespan, `job_ended` in `services/cases/system_lines.py`. The system prompt of a work step reuses the typed turn's assembly; how that is reached without a request is the build's choice.
- **AG-3 — the surface.** The Section, the record view, the case's line for a running job, the review block's origin line; a mockup in the DC-UX-D style before the build.
- **AG-4 — start and landing.** The two gestures and their route, landing and its notices, *Run again*; then `start_agent` (§13) as the last prompt.
- The build verifies before it writes: what the endpoint reports as usage on a streamed call and on a one-shot; how `CaseProposalRepository.land` and the review block treat a package without items; that the review block shows no source address before acceptance.
- The reference case and acceptance walk: "Prepare the general meeting of fund X" on a case with a linked investment, readings of its quarterly reports and press in the feeds.

## Compliance & Audit Relevance

- **ISO 25010 quality attributes affected:** Security (confidentiality of the book; accountability of unattended AI work; integrity of the working file), Reliability (recoverability after a restart; availability of live turns beside agents), Performance efficiency (resource use under the ceiling).
- **Regulatory references:** BAIT/VAIT access control and tenant separation; the data flows to third parties, which §6.1 lists exhaustively for this component.
- **Audit evidence:** the tests of §14; the job and step records; the `job_requested`, `job_landed` and `job_ended` lines on the case; the start-up validation of the settings.

## References

- ADR-0008, ADR-0010, ADR-0022, ADR-0023, ADR-0050, ADR-0112 §3 and §4b, ADR-0117, ADR-0132, ADR-0134 §2–§3, ADR-0137 §3, ADR-0138 §7–§10, ADR-0142, ADR-0143, ADR-0144, ADR-0146.
- Roadmap #089, #071, #078; handover HO-RM-1 (2026-12-28); decisions D-CS-B-98, D-CS-B-122, D-CS-B-123, D-CS-B-127, D-HS-3-12.

---

## Revision History

| Date       | Author                    | Change                                          |
|------------|---------------------------|-------------------------------------------------|
| 2026-12-28 | Agents ADR chat           | Draft for the owner's release, status Proposed  |
| 2026-12-28 | PortfoliFLOW project owner | Accepted as drafted                             |
