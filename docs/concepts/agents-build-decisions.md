# Agents — Build Decision Register

- **Status:** written with the build. Strand AG-1 filed its rows with its
  closing prompt, P-AG-1c, on 2026-12-29; each later strand of the track adds
  its own with its last prompt.
- **What it holds:** the decisions the strand chats of the Agents track
  (roadmap #089, strands AG-1 to AG-4) settled while building ADR-0152, as
  `D-AG-<strand>-<n>`. These are the small points a decision of record leaves
  to its build: names, shapes, bounds, where a rule lives.
- **What it does not hold:** the decision of record itself, the alternatives
  it rejected, or the decisions of the surface mockup (`D-AG-M-n`), which have
  no citation in the tree yet.
- **Governed by:** ADR-0152 (Agents — background jobs in steps, a budget per
  person, landing in a case as a proposal package). Where a row and the ADR
  differ, the ADR holds and the row is wrong.
- **Strands:** 1 — the record, the turn key, the limits, admission and the
  tenant's switch; 2 — the loop; 3 — the surface; 4 — start and landing.
- **Convention:** one row per ID. "Where" names modules, not lines. A new
  decision of this family gets a row when its first citation lands.
  `tests/regression/test_decision_ids_have_a_register_row.py` fails when the
  tree cites an ID that has no row here.

---

## 1. `D-AG-1-<n>` — the record and the rules

Rows 1 to 11 were settled with P-AG-1a (the record), 12 to 18 with P-AG-1b
(the key and the settings), 19 to 22 with P-AG-1c (admission and the switch).

| ID | What was decided | Where |
|---|---|---|
| D-AG-1-1 | Neither job table carries an audit trigger (the owner, 2026-12-29): the tables are the record of a job, and an audit image would copy the ask, the plan and the notes into `audit_log`. The round-trip guard pins the absence of any trigger. | `db/migrations/versions/2026_12_29_1200_b040_add_agent_jobs.py`; tests: `tests/regression/test_b040_agent_jobs_roundtrip.py` |
| D-AG-1-2 | `agent_jobs.proposal_id` is NOT NULL and unique: one job per package, and the package exists from the start transaction on. | `core/models/agent_job.py`, the b040 migration |
| D-AG-1-3 | One column, `reason`, says why a job waits and why it ended. The waiting reasons are `person`, `tenant` and `machine`, and when several apply the first in that order is reported; an ending reason is the runner's text. | `core/repositories/agent_job_repository.py`, `services/agents/admission.py`; tests: `tests/services/agents/test_admission.py` |
| D-AG-1-4 | `usage_estimated` is a column on both tables, and a step's `outcome` has the vocabulary `ended`, `round_limit`, `failed`, `stopped`, `interrupted` — the two things the surface needs beyond a plain reading of ADR-0152 §11. | `core/repositories/agent_job_repository.py` |
| D-AG-1-5 | A job is created `queued`, and every job runs through `start`. An accepted start therefore never bypasses the queue. | `core/repositories/agent_job_repository.py`, `services/agents/admission.py` |
| D-AG-1-6 | A job that is stopped, fails or is interrupted closes its open step in the same write, with the job's end as the step's outcome. A job cannot land over an open step, and it has at most one. | `core/repositories/agent_job_repository.py`; tests: `tests/repositories/test_agent_job_repository.py` |
| D-AG-1-7 | A recorded tool call is `{"name", "arguments"}` and nothing else; any other key is refused, so no tool result can reach the record. | `core/repositories/agent_job_repository.py` |
| D-AG-1-8 | One repository class serves both tables. Its four exceptions — `AgentJobInvalid`, `AgentJobStateInvalid`, `AgentJobEnded`, `AgentJobNotFound` — derive from the project's hierarchy. | `core/repositories/agent_job_repository.py`, `core/exceptions.py` |
| D-AG-1-9 | Arrival order is `requested_at`, then `created_at`, then `id`. | `core/repositories/agent_job_repository.py` |
| D-AG-1-10 | The repository checks that the package belongs to the case; it does not judge the case's state. Whether a case can take a job is the start's question. | `core/repositories/agent_job_repository.py` |
| D-AG-1-11 | ADR-0152 was in the tree before the strand's first prompt; that prompt filed its index row and the roadmap's `ADR:` line. | `docs/adr/README.md`, `docs/roadmap.md` |
| D-AG-1-12 | `TurnKey.job_id` is optional and refused only without `user_id`: a whitelist chat has no user and so no jobs. The key stays a frozen dataclass, so a key with a job equals no key without one, and no rule about the tenant is added. | `services/turn_gate.py`; tests: `tests/assistants/test_turn_gate_job_key.py` |
| D-AG-1-13 | Unset, the field `agent_concurrency_limit` stays `None` and the number is read through `resolved_agent_concurrency_limit()`, so it follows a changed ceiling. A set value outside 0 to the ceiling minus one stops the start. | `web/settings.py`; tests: `tests/web/test_agent_settings.py` |
| D-AG-1-14 | `AGENT_JOBS_PER_TENANT` is at least 1, has no upper bound and is not checked against the machine's limit: a value above that limit never binds, and at a ceiling of 2 the defaults must still start. | `web/settings.py`; tests: `tests/web/test_agent_settings.py` |
| D-AG-1-15 | The default of `AGENT_JOBS_PER_TENANT` is a constant in `web/settings.py`. `services/agents/limits.py` holds the limits of a person and of one job and nothing else. | `web/settings.py`, `services/agents/limits.py`; tests: `tests/services/agents/test_limits.py` |
| D-AG-1-16 | A step's round cap is the turn's: a test reads `_MAX_TOOL_ITERATIONS` from the source of the AI core and pins `MAX_TOOL_ROUNDS_PER_STEP` to it. The five minutes of grace in ADR-0152 §5.2 get their constant with the check that uses them. | `services/agents/limits.py`; tests: `tests/services/agents/test_limits.py` |
| D-AG-1-17 | Start-up logs the agent limit and the tenant limit directly after the turn ceiling; at 0 the line adds that agents are switched off on this machine. | `web/main.py`; tests: `tests/web/test_tick_scheduler_lifespan.py` |
| D-AG-1-18 | The hosted example environment leaves `AGENT_CONCURRENCY_LIMIT` commented, so it follows the ceiling, and sets `AGENT_JOBS_PER_TENANT`. | `docs/deploy/hosted/env.example`, `docs/deploy/hosted-deployment.md` |
| D-AG-1-19 | Admission answers two questions from numbers alone: one start from four counts (`admit`: run, queued with its reason, refused), and the queue from the jobs that wait and the jobs that run (`plan_queue`, `next_to_start`). A job held by its person's or its tenant's limit does not hold up a later job of someone else. The machine's count is the runner's own tally, never a read across tenants. | `services/agents/admission.py`; tests: `tests/services/agents/test_admission.py` |
| D-AG-1-20 | With the machine's limit at 0, admission accepts a start and queues it for the machine; it does not refuse. Whether a start is offered at all while agents are off on the machine is the surface's question (Q-MC-1 of the mockup's report). | `services/agents/admission.py`; tests: `tests/services/agents/test_admission.py` |
| D-AG-1-21 | The switch's rule — on unless the value is `false` — has one home, and the Admin card shows the switch by it: no row, a disabled row and an empty value all read as on. Until something reads the switch the card's pill says dormant, as the provider channel's does; it turns live with the strand that hides the start gestures. | `services/agents/switch.py`, `web/routes/provider_credentials.py`; tests: `tests/services/agents/test_switch.py`, `tests/web/test_provider_credentials.py` |
| D-AG-1-22 | The refusal and the three reasons are the sentences of the approved mockup (M-AG-1 r1). A number in them is read from the limit it states and written as a word up to twelve; a limit of one reads in the singular. | `services/agents/wording.py`; tests: `tests/services/agents/test_wording.py` |
