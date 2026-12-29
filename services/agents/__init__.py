# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (c) 2025-2026 Sönke Pinkernelle

"""Agents: Shirley working on a job in the background (ADR-0152).

A job is one ask a person handed to Shirley, on one case, with one proposal
package as its result. The record of a job lives in
:mod:`core.repositories.agent_job_repository`; this package holds what
decides and drives a job.

So far it holds the numbers: :mod:`services.agents.limits` names the limits
of a person and of one job (ADR-0152 §3.3, §4.4, §5.1). The limits of the
machine and of a tenant are settings (``AGENT_CONCURRENCY_LIMIT``,
``AGENT_JOBS_PER_TENANT`` in ``web/settings.py``).
"""
