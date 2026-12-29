# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (c) 2025-2026 Sönke Pinkernelle

"""Add the record of agents: ``agent_jobs`` and ``agent_job_steps``.

Revision ID: b040_add_agent_jobs
Revises: b039_hash_session_tokens
Create Date: 2026-12-29 12:00:00 UTC

The persistence layer of ADR-0152 §11 ("The record"). Two tables under
row-level security, with the denormalised ``tenant_id`` of the case tables
(ADR-0035 §3, the b031 / b037 idiom):

1. ``agent_jobs`` — one row per job: the case (``case_id``), the package
   (``proposal_id``, one job per package), the requester, the ask, the
   state, the reason it waits or ended, the plan, the limits it started
   with, the usage and whether any of it is an estimate, the times it was
   requested, started and ended, and who stopped it and when.
2. ``agent_job_steps`` — one row per stage and step of a job, in order
   (``position``, unique per job): its kind, title and instruction, the
   tools called with their arguments (``tool_calls``), the note, the model,
   the usage, the times it started and ended, and how it ended
   (``outcome``). A row is written when the step starts and completed when
   it ends. No column holds a raw tool result.

Each table gets the standard ``apply_tenant_rls`` policy. ``agent_jobs``
carries ``ix_agent_jobs_case_id`` (the b037 idiom) and
``ix_agent_jobs_tenant_state`` for the counts and the queue;
``agent_job_steps`` is reached through its unique ``(job_id, position)``.

No audit triggers are installed (the b031 / b037 idiom, the owner's ruling
of 2026-12-29): the two tables are the record of a job, and the case's own
record carries the lines that say a job was requested, landed or ended. An
audit image would copy the ask, the plan and the notes — text that names
holdings — into ``audit_log``.

No SQL enums and no vocabulary CHECKs are used for ``state``, ``reason``,
``kind`` or ``outcome`` — the canonical values are enforced in the
repository, matching the codebase's TEXT-for-status convention. The foreign
keys are RESTRICT throughout: a job is never removed by removing what it
points at.

``b035`` stays reserved for ``engagements`` (ADR-0129); this revision
follows b039.

Fully reversible: ``downgrade`` drops ``agent_job_steps``, then
``agent_jobs``. Postgres drops each table's RLS policy, row-security state,
indexes and constraints together with the table (the b031 / b037 idiom).
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "b040_add_agent_jobs"
down_revision: str | None = "b039_hash_session_tokens"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _uuid() -> postgresql.UUID:
    return postgresql.UUID(as_uuid=True)


def _head_columns() -> list[sa.Column]:
    """``id`` and ``tenant_id`` — the head of both tables."""
    return [
        sa.Column(
            "id",
            _uuid(),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        # Denormalised from the parent cases row for row-local RLS (ADR-0035 §3).
        sa.Column(
            "tenant_id",
            _uuid(),
            sa.ForeignKey("tenants.id", ondelete="RESTRICT"),
            nullable=False,
        ),
    ]


def _reference(name: str, target: str, *, nullable: bool) -> sa.Column:
    return sa.Column(
        name,
        _uuid(),
        sa.ForeignKey(target, ondelete="RESTRICT"),
        nullable=nullable,
    )


def _moment(name: str, *, nullable: bool) -> sa.Column:
    return sa.Column(name, sa.DateTime(timezone=True), nullable=nullable)


def _usage_columns() -> list[sa.Column]:
    """``usage`` and ``usage_estimated`` — what was consumed, and whether it is a guess."""
    return [
        sa.Column(
            "usage",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column(
            "usage_estimated",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
    ]


def _created_at() -> sa.Column:
    return sa.Column(
        "created_at",
        sa.DateTime(timezone=True),
        nullable=False,
        server_default=sa.text("NOW()"),
    )


def upgrade() -> None:
    # ---- agent_jobs ---------------------------------------------------------
    op.create_table(
        "agent_jobs",
        *_head_columns(),
        _reference("case_id", "cases.id", nullable=False),
        # The requested package of the start transaction (ADR-0152 §7.3, §9).
        _reference("proposal_id", "case_proposals.id", nullable=False),
        _reference("requested_by", "users.id", nullable=False),
        sa.Column("ask", sa.Text(), nullable=False),
        # queued / running / landed / stopped / failed / interrupted — vocabulary
        # in the repository.
        sa.Column("state", sa.Text(), nullable=False),
        # Why it waits, or why it ended.
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column("plan", postgresql.JSONB(), nullable=True),
        sa.Column("limits", postgresql.JSONB(), nullable=False),
        *_usage_columns(),
        _moment("requested_at", nullable=False),
        _moment("started_at", nullable=True),
        _moment("ended_at", nullable=True),
        _reference("stopped_by", "users.id", nullable=True),
        _moment("stopped_at", nullable=True),
        _created_at(),
        sa.UniqueConstraint("proposal_id", name="uq_agent_jobs_proposal_id"),
    )
    op.create_index("ix_agent_jobs_case_id", "agent_jobs", ["case_id"])
    op.create_index("ix_agent_jobs_tenant_state", "agent_jobs", ["tenant_id", "state"])
    op.execute("SELECT apply_tenant_rls('agent_jobs');")

    # ---- agent_job_steps ----------------------------------------------------
    op.create_table(
        "agent_job_steps",
        *_head_columns(),
        _reference("job_id", "agent_jobs.id", nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        # plan / press / work / compose — vocabulary in the repository.
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("title", sa.Text(), nullable=True),
        sa.Column("instruction", sa.Text(), nullable=True),
        # The tools called with their arguments; never a tool's result.
        sa.Column(
            "tool_calls",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("model", sa.Text(), nullable=True),
        *_usage_columns(),
        _moment("started_at", nullable=False),
        _moment("ended_at", nullable=True),
        # How it ended — vocabulary in the repository.
        sa.Column("outcome", sa.Text(), nullable=True),
        _created_at(),
        sa.UniqueConstraint("job_id", "position", name="uq_agent_job_steps_job_position"),
    )
    op.execute("SELECT apply_tenant_rls('agent_job_steps');")


def downgrade() -> None:
    op.drop_table("agent_job_steps")
    op.drop_table("agent_jobs")
