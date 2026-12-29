# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (c) 2025-2026 Sönke Pinkernelle

"""Agents: Shirley working on a job in the background (ADR-0152).

A job is one ask a person handed to Shirley, on one case, with one proposal
package as its result. The record of a job lives in
:mod:`core.repositories.agent_job_repository`; this package holds what
decides and drives a job.

So far it holds the rules, and nothing that runs:

* :mod:`services.agents.limits` names the limits of a person and of one job
  (ADR-0152 §3.3, §4.4, §5.1). The limits of the machine and of a tenant
  are settings (``AGENT_CONCURRENCY_LIMIT``, ``AGENT_JOBS_PER_TENANT`` in
  ``web/settings.py``).
* :mod:`services.agents.admission` answers from counts alone whether a
  start runs, waits and why, or is refused, and which queued job takes a
  freed place (ADR-0152 §4.4).
* :mod:`services.agents.wording` holds the fixed texts of the refusal and
  of the three reasons.
* :mod:`services.agents.switch` holds the rule of the tenant's switch
  (ADR-0152 §12).

Nothing is re-exported here: a caller imports from the module it needs, so
pure code never loads more than it asked for.
"""
