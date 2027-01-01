# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (c) 2025-2026 Sönke Pinkernelle

"""Agents: Shirley working on a job in the background (ADR-0152).

A job is one ask a person handed to Shirley, on one case, with one proposal
package as its result. The record of a job lives in
:mod:`core.repositories.agent_job_repository`; this package holds what
decides and drives a job.

So far it holds the rules, the texts of a job's calls, the start of a job,
the four stages of one job, the queue that says which job runs now, the stop
and the start-up walk. The web process holds the queue; no route and no
gesture starts a job yet:

* :mod:`services.agents.limits` names the limits of a person and of one job
  (ADR-0152 §3.3, §4.4, §5.1). The limits of the machine and of a tenant
  are settings (``AGENT_CONCURRENCY_LIMIT``, ``AGENT_JOBS_PER_TENANT`` in
  ``web/settings.py``).
* :mod:`services.agents.admission` answers from counts alone whether a
  start runs, waits and why, or is refused, and which queued job takes a
  freed place (ADR-0152 §4.4).
* :mod:`services.agents.wording` holds the fixed texts: the refusals of a
  start, why a job waits and why it ended.
* :mod:`services.agents.switch` holds the rule of the tenant's switch
  (ADR-0152 §12).
* :mod:`services.agents.plan` builds the plan call and reads its answer
  into a plan within the limits (ADR-0152 §2.1).
* :mod:`services.agents.work` holds what an agent is told beyond the Soul
  and what a work step is handed (ADR-0152 §2.3);
  :mod:`services.agents.allowlist` derives the tools a work step is offered
  (ADR-0152 §6.2).
* :mod:`services.agents.compose` builds the call that turns the notes into
  a proposal package (ADR-0152 §2.4).
* :mod:`services.agents.context` holds the bounds and the fences the three
  calls share.
* :mod:`services.agents.start` refuses a start with its text or files the
  job, queued (ADR-0152 §7.3); :mod:`services.agents.job_limits` is the set
  of limits a job is filed with (ADR-0152 §5.1). The start asks the
  database through a port, and :mod:`services.agents.store` is the adapter
  over the repositories — the one module of the package that imports them
  itself.
* :mod:`services.agents.job` works a running job through plan, press, the
  work steps and compose to its landing (ADR-0152 §2, §9), through ports
  the same adapter module fills; :mod:`services.agents.press` is the note a
  press query leaves (ADR-0152 §2.2).
* :mod:`services.agents.runner` holds the tally of the jobs that run on the
  machine and the queue of those that wait: a job starts when a place is
  free, in arrival order, and a waiting job's reason is kept true
  (ADR-0152 §4.4, §8.6). It is also what stops a job;
  :mod:`services.agents.stop` says who may and what came of it
  (ADR-0152 §8.1).
* :mod:`services.agents.surface` turns a job's record into the words the
  Agents Section lists it with (ADR-0152 §10.1): the stage, the place in the
  queue, where a job ended. The adapter module reads what a list needs.
* :mod:`services.agents.restart` walks the tenants once at start-up: a job a
  restart left as running ends as interrupted, a queued one waits again
  (ADR-0152 §8.5). ``web/agent_runner.py`` calls it and holds the runner.

Nothing is re-exported here: a caller imports from the module it needs, so
pure code never loads more than it asked for.
"""
