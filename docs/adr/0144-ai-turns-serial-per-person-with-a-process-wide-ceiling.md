# ADR-0144: AI Turns — Serial per Person, a Process-Wide Ceiling, and Turn State That Lives with the Turn

- **Status:** Accepted (2026-12-18)
- **Date:** 2026-12-18
- **Deciders:** PortfoliFLOW project owner
- **Implements roadmap item:** #071 (Per-user / per-tenant AI turn lock)
- **Supersedes:** ADR-0031 (the module-level turn lock as interim concurrency control).
- **Discharges:** the migration trigger of ADR-0047 ("a multi-worker deployment, or any future concurrent-turn design, requires this context to become `contextvars`-based"), for the concurrent-turn half.
- **Amends:** ADR-0047 *Rationale* and *Consequences* (the sentences that justify module-level state by the `_TURN_LOCK` invariant) and ADR-0137 §6 (the turn lock as the call's posture; what `waiting_for_turn` reports), as an annex amendment. Both stay Accepted and unedited; this ADR records the revision (ADR-0134 §3 precedence).
- **Honours:** ADR-0022 (trust classes and per-turn gating — the rule is unchanged, only where its state lives), ADR-0048 (the data-handle cache keeps its per-turn lifetime), ADR-0050 (histories and pending turns stay in process memory), ADR-0010 (one process-wide `AIServiceCore`), ADR-0142 (every call carries its resolution), ADR-0008 (English-only codebase).
- **Tags:** ai-service, concurrency, multi-tenant, security, tools, hosting, voice, bait-vait

---

## Context

One lock serialises every Shirley turn of the process. `services/ai_service_core.py` holds a module-level `threading.Lock`, `_TURN_LOCK`; `AIServiceCore.stream_response` acquires it with `await asyncio.to_thread(_TURN_LOCK.acquire)` and holds it until the turn ends. ADR-0031 introduced it as an interim measure for a single operator and named its replacement as work for the multi-tenant conversion. Multi-user and multi-tenant operation have shipped; the lock has not changed. On a hosted instance one person's turn — often a minute with tools — holds every other user of every tenant.

Verified against the tree image of 2026-12-18 (tip `a66a07a`, version `2026.11.1`, ADR head `0143`):

1. **Three pieces of per-turn state are process-wide and rely on the lock.** The tool registry is one instance per process and carries the turn's gating state as instance attributes (`_locked_classes`, `_allowed_tools`, set in `begin_turn`, cleared in `end_turn`). `services/tools/_tool_context.py` holds the tool-execution context in a module variable (`_context`) and the data-handle cache in another (`_data_cache`). The lock cannot be narrowed while they stay where they are: two concurrent turns would read each other's tenant, data handles and gating state.
2. **Three call sites drive a turn:** the typed web turn and the voice call's `ask_shirley` job in `web/routes/chat.py`, and the Telegram handler in `bot/telegram_bot.py`. The web turns are tasks on the uvicorn loop; the bot runs on its own daemon-thread loop. That is why the lock is a `threading.Lock`.
3. **A turn's generator is not always closed by its consumer.** The typed web turn returns from its own generator when it has forwarded `stream_finished`, and when the client disconnects; the bot breaks out on an `error` event. In each case the core's generator is finalised later, by the event loop's finaliser, in another task. Only the call job closes it deterministically (`aclosing`). Whatever a turn sets up, its teardown may therefore run in a different execution context than its setup.
4. **Waiting for the lock parks a thread, and tools need the same threads.** Each waiting turn blocks one worker of the loop's default executor inside `acquire()`. The tree sets no executor of its own, so the pool is Python's default — the number of CPUs plus four, at most 32. Every tool call is dispatched through `asyncio.to_thread` into the same pool. With as many waiting turns as workers, the turn that holds the lock cannot start its next tool call, never finishes, and never releases the lock. On two CPUs that is the seventh simultaneous turn. The condition is reproducible; it has not been observed in operation because a single operator does not produce it.
5. **The lock's key cannot be read from the tool context.** `ToolExecutionContext` is `None` when `DATABASE_URL` is unset, and a Telegram turn admitted through the deprecated whitelist (roadmap #100) has a tenant but no user.
6. **Only the voice panel tells a person that a turn is waiting.** A call job is `waiting_for_turn` from its creation until the turn's first event, and the panel says "Shirley is busy with another request" after about eight seconds of that (ADR-0137 §6). The first event is the model's first output, so a slow first token reads as "busy" too. A typed web turn and a Telegram turn show nothing of their own while they wait.

Audit relevance: tenant isolation of the AI tool path and the integrity of the ADR-0022 gating state under concurrency (BAIT/VAIT access control; ISO 25010 Security — confidentiality, integrity; Reliability — availability under concurrent use).

## Decision

### 1. Turns are serial per person and concurrent across people

1. **Every turn runs under a key that names the person driving it.** For a turn with an authenticated user the key is `(tenant_id, user_id)` — the session's user on the web, the paired user in a Telegram chat. A Telegram turn admitted through the whitelist has no user and keys on `(tenant_id, chat_id)`, the same pair that keys its history.
2. **Turns with the same key run one after the other, in arrival order.** One person's typed turn, voice-call job and Telegram turn never overlap. Turns with different keys do not wait for each other.
3. **The consumer passes the key.** `stream_response` takes it as a keyword argument; the core does not derive it from the tool context. A turn that passes no key runs under one shared key, so keyless turns serialise with each other exactly as every turn did under ADR-0031. A regression guard over the runtime call sites asserts that each of them passes a key.

### 2. A process-wide ceiling on running turns

1. **At most *N* turns run at the same time in the process.** A turn first waits for its key, then for a free slot, so a person's second turn never holds a slot while it waits behind their first. Slots are granted in arrival order.
2. ***N* is an environment setting**, `AI_TURN_CONCURRENCY_LIMIT`, an integer between 1 and 16, bounds-checked at start-up as `TICK_SCHEDULER_INTERVAL_SECONDS` is. The default at filing is 4. The walk on the hosted instance (W-HS-3) confirms or corrects it; a corrected default is a code and changelog change, not a revision of this record. A limit of 1 restores process-wide serial turns and is the operator's fallback.
3. **The ceiling counts `stream_response` turns only.** Irene's beat and briefing (`run_synthesis`), the one-shot extractions of the Reading Desk and web research, and the call's speakable rewrite execute no tools and are not counted.

### 3. Waiting holds no thread and can be cancelled

The per-key order and the ceiling are one component, the *turn gate*. It works across event loops, keeps its bookkeeping under a lock that is never held across an `await`, and wakes a waiting turn on that turn's own loop. A waiting turn occupies no executor thread. A turn that is cancelled or closed while it waits leaves the queue; if it had already been admitted, its place passes to the next. The gate drops a key's entry when no turn holds or awaits it.

### 4. A waiting turn says so

When a turn cannot start at once, the core yields a `turn_waiting` event that carries the reason — `own_turn` (behind the same person's turn) or `capacity` (behind the ceiling) — at most once per reason. A turn that starts at once yields no such event, so the event sequence of an unobstructed turn is unchanged.

- **Typed web turn:** the SSE stream gains one event for it, and the chat shows a status line in the pending answer until the first content arrives.
- **Voice call:** the job records the reason and reports it beside its state. The job stays `waiting_for_turn` until the turn's first event other than `turn_waiting`. The panel's busy line is shown only when a reason is present, with wording per reason; a slow first token no longer reads as "busy".
- **Telegram:** unchanged — its placeholder message already covers a slow start.

### 5. Per-turn state lives with the turn

1. **One turn-state object per turn** carries the gating state (locked classes and the tool allowlist), the tool-execution context and the data-handle cache. The core creates it when the turn is admitted and keeps it as a local of the turn; it ends with the turn and needs no teardown.
2. **The tools reach it through one context variable, bound only for the duration of a tool dispatch,** inside the worker thread that runs the tool. The core never sets it across a `yield`. Tools of one turn run one after the other, so one thread touches a turn's state at a time.
3. **No module-level variable and no registry attribute carries per-turn state.** `_context` and `_data_cache` leave `services/tools/_tool_context.py` as module state; `_locked_classes` and `_allowed_tools` leave the registry instance. The accessors the tools call (`get_tool_context`, `resolve_tenant_id`, `store_tool_data`, `get_tool_data`) keep their names and read the bound state, so no tool signature changes.
4. **The registry stays a process singleton.** Registrations are process-wide and do not change after start-up; only the gating state leaves it.
5. **The fresh-thread path of `run_async_in_fresh_loop` copies the caller's context.** It is the one path on which a tool's workflow would otherwise not see the bound state.
6. **Synchronous callers bind a state for a block** through one scope helper; the test suites use it. Whether `ToolRegistry.begin_turn` / `end_turn` and `set_tool_context` / `clear_tool_context` survive as wrappers over that scope is an implementation choice. The core calls none of them.

### 6. Outside a turn the registry fails closed for writes

With no turn state bound, `execute_tool` runs `READ_INTERNAL` and `READ_EXTERNAL_UNTRUSTED` tools and refuses `WRITE_INTERNAL` and `EXTERNAL_EFFECT` tools with a refusal string; the tool function is not invoked. There is no tool context and no data cache outside a turn: a context read returns `None`, `resolve_tenant_id` raises as before, and a handle lookup misses.

### 7. Every consumer closes its turn

The typed web turn and the Telegram handler drive `stream_response` inside `contextlib.aclosing`, as the call job does, so a turn's place in the gate is released when its consumer stops, not when the generator is collected. The design of §5 does not depend on this — it holds for an unclosed generator too — but a person's next turn should not wait on the garbage collector.

### 8. The records

1. **ADR-0031 is superseded.** `_TURN_LOCK` is removed. What it protected is now isolated per turn (§5); what it ordered is ordered per person (§1).
2. **ADR-0047's trigger is discharged for concurrent turns.** The context is carried by a context variable; the justification "at most one turn populates this state at a time" no longer applies and is no longer needed.
3. **ADR-0137 §6 reads as follows from this ADR on:** a call's job never waits behind another person's turn. It can wait behind the same person's own turn in flight and behind the ceiling, and reports which (§4). The 75-second job timeout, the spoken fallback and the job's cancel flag are unchanged.

### 9. Proof

The suite carries, and the fast tier runs:

- **Isolation at the tool boundary:** two turns of two tenants interleaved so that each is inside a tool while the other runs. Neither resolves the other's tenant, sees the other's data handle, or inherits the other's locked classes or allowlist.
- **Order:** two turns with one key do not overlap; two turns with different keys do; a keyless pair does not.
- **The ceiling:** with a limit of *n*, turn *n + 1* waits, yields `turn_waiting` with `capacity`, and starts when a slot frees.
- **No starvation:** more waiting turns than executor workers do not keep the running turn's tool call from starting.
- **Abandonment:** a consumer that drops its turn's generator, and one that cancels a waiting turn, leave no state bound and no place held.
- **The bridge:** a tool workflow on the fresh-thread path sees the bound state.
- **Structure:** no module-level per-turn state in `_tool_context.py`, no gating attributes on the registry, and every runtime call site of `stream_response` passes a key.

### 10. Not decided here

- Multi-worker operation, and any external store for histories, pending turns or call jobs. The gate, like the stores of ADR-0050, is one process's memory.
- When a user message enters a history. The gate orders turns; it does not change ADR-0050.
- Background jobs (roadmap #089). This ADR removes their blocker; a job will run as a turn under its owner's key.
- The voice call's conversation style, and its cancellation model.
- A per-tenant quota or priority among waiting turns. The ceiling is first come, first served.

## Rationale

- **Serial per person is the rule a user can be told.** "Shirley answers you one request at a time, and nobody else's request holds you up." It also keeps one person's histories consistent without a second mechanism: a session's typed turn and its call job share one history.
- **State that belongs to a turn should end with the turn.** A local object needs no cleanup, so there is nothing to leak when a consumer abandons a turn — the case finding 3 shows is the ordinary one on the web.
- **Binding per dispatch is the only binding that is always torn down where it was set.** A context variable set in an async generator is set in the consumer's context; it outlives the generator there, and a reset from the finaliser's task fails. A tool dispatch already runs in a copied context of its own, where set and reset are a matched pair.
- **The ceiling exists because turns are not free.** Each tool call builds its own database engine (ADR-0047, amended), and several analytics tools are CPU-bound in the one worker. A small ceiling bounds both; its value is an operating fact, so it is measured.
- **Thread-free waiting removes a failure the narrower lock would otherwise keep.** With a per-person lock alone, turns above the ceiling would park executor threads exactly as turns behind `_TURN_LOCK` do today.
- **Fail closed where it costs nothing.** No runtime caller executes a tool outside a turn. Refusing writes there turns a future caller's omission — a background job that forgets to open a turn — into a refusal instead of an ungated write.

## Alternatives Considered

- **Pass the turn state through `execute_tool` into every tool.** Rejected: it changes the signature of every registered tool and every tool test, for the same isolation the context variable gives.
- **Set the context variable at the start of the turn and reset it at the end.** Rejected: finding 3. The value leaks into the consumer's context and the reset fails when the generator is finalised elsewhere.
- **`threading.local` for the per-turn state** (ADR-0031's candidate). Rejected: a turn's tools run on different worker threads, and a worker serves different turns.
- **One registry instance per turn.** Rejected: registrations are process-wide and bound at import time by the tool modules.
- **Key the lock on the session.** Rejected: it would let one person run a web turn, a second device's web turn and a Telegram turn at once, and "one request at a time per person" is the simpler rule. The whitelist turn is the one case with no person to key on.
- **Key the lock on the tenant.** Rejected: colleagues in one tenant would still wait for each other — the first thing two testers in one tenant notice.
- **Keep waiting on a thread and enlarge the executor.** Rejected: it moves the deadlock threshold instead of removing it, and a parked wait cannot be cancelled.
- **Poll for the lock without blocking.** Rejected: no arrival order, and a person's second and third message could start out of order.
- **An `asyncio.Lock` per key.** Rejected: an `asyncio` lock belongs to one event loop; the bot and the web turns run on two.
- **No ceiling.** Rejected: the number of simultaneous tool engines and CPU-bound analytics would then be the number of simultaneous users.
- **The ceiling as a constant.** Rejected: the right value depends on the machine, and an operator needs the fallback of 1 without a release.
- **Do nothing.** Rejected: the hosted instance exists to run multi-user and multi-tenant tests.

## Consequences

### Positive

- People in different tenants, and colleagues in one tenant, no longer wait for each other.
- Per-turn state cannot cross turns, with a test a reviewer can read as the proof.
- The deadlock of finding 4 is gone, and a waiting turn can be cancelled.
- A voice call no longer waits behind another person, and its busy line is accurate.
- Roadmap #089 is unblocked.

### Negative / accepted

- Concurrent turns multiply database connections and CPU load up to the ceiling. Accepted, bounded by the setting.
- The gate is a new component with its own concurrency to get right; it replaces one line. Accepted for arrival order, cancellation and thread-free waiting.
- A write tool called outside a turn is refused where it ran before. No runtime caller does this; tests that do open a turn.
- Several accepted ADRs and docstrings describe a process-wide lock. The ADRs stay unedited; docstrings, `docs/architecture.md` and the deployment notes are corrected by the build.

### Neutral / follow-ups

- The default of the ceiling is confirmed or corrected by walk W-HS-3.
- `run_synthesis`'s docstring gives "the beat runs in a separate process" as the reason it takes no lock; the built-in scheduler of ADR-0117 runs it in-process. The build corrects the sentence — the beat executes no tools and is not a turn.
- The per-loop engine cache ADR-0047 names as a possible optimisation becomes more attractive with concurrent turns. Not built here.
- `docs/roadmap.md` and `CHANGELOG.md` record the change with the strand's last prompt.

## Implementation Notes (pointers for the build prompts; not prompts)

- `services/ai_service_core.py` — the module docstring's "Concurrency" section, `_TURN_LOCK`, `stream_response` (key argument, admission, `turn_waiting`), `_stream_response_locked` (turn state, the tool dispatch), `run_synthesis`'s docstring.
- `services/tool_registry.py` — the gating state leaves the instance; `execute_tool` reads the bound state and applies §6.
- `services/tools/_tool_context.py` — module state removed; accessors read the bound state; the docstring sections "Why module-level state is acceptable here" and "The turn-scoped data cache".
- `services/tools/_async_bridge.py` — the fresh-thread path copies the context.
- New: one module for the turn state and its context variable, one for the turn gate; both standard-library only apart from `ToolClass`. The names are the build prompt's.
- `web/settings.py` — `AI_TURN_CONCURRENCY_LIMIT` with its bounds; `web/main.py` configures the gate at start-up and its comment on the single-worker assumption.
- `web/routes/chat.py` — the key from the session, `aclosing` around the typed turn, the SSE event, the call job's reason; `services/voice_call/jobs.py`; `web/static/js/call_panel.js` and the chat's script for the status line.
- `bot/telegram_bot.py` — the key, `aclosing`, and the docstring passages that say "process-wide".
- Tests that name the lock or the state: `tests/characterization/test_ai_service_core.py` (among them `test_C_17a_lock_serialises_concurrent_turns`, which stays valid for keyless turns), `tests/assistants/test_run_synthesis.py`, `test_stream_tool_names.py`, `test_tool_registry.py`, `test_tool_context.py`, `tests/web/test_chat_call.py`, `tests/services/voice_call/`. The build prompts re-derive the list by search.
- The build is split so that the state moves first, under the unchanged process-wide lock, and the lock narrows second.

## Compliance & Audit Relevance

- **ISO 25010 quality attributes affected:** Security (confidentiality between tenants in the tool path; integrity of the ADR-0022 gating state), Reliability (availability under concurrent use; the removed deadlock), Performance efficiency (time behaviour for concurrent users).
- **Regulatory references:** BAIT/VAIT access control and tenant separation; BAIT AT 7.2 for the structural control surface around the LLM execution path, as ADR-0031 recorded it.
- **Audit evidence:** the tests of §9; a tree-wide search for `_TURN_LOCK`, for module-level `_context` / `_data_cache` and for `_locked_classes` / `_allowed_tools` as registry attributes returning no hit outside history; the start-up validation of the setting.

## References

- ADR-0010, ADR-0022, ADR-0031, ADR-0038, ADR-0047, ADR-0048, ADR-0050, ADR-0112 §5, ADR-0117, ADR-0134 §3, ADR-0137 §3–§6, ADR-0142.
- Roadmap #071, #077, #089, #100; kickoff KO-HS-3 (hosting readiness, strand 3), decisions D-HS-3-1 to D-HS-3-11.

---

## Revision History

| Date       | Author             | Change                                         |
|------------|--------------------|------------------------------------------------|
| 2026-12-18 | HS-3 (strand chat) | Draft for the owner's release, status Proposed |
| 2026-12-18 | PortfoliFLOW project owner | Accepted; tip pinned to `a66a07a`; file renamed to kebab-case; ADR-0031 marked superseded; index row added |
