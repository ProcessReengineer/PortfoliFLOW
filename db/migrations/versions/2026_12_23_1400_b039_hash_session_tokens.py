# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (c) 2025-2026 Sönke Pinkernelle

"""Store the hash of the session token instead of the token.

Revision ID: b039_hash_session_tokens
Revises: b038_add_document_readings
Create Date: 2026-12-23 14:00:00 UTC

ADR-0150. ``sessions.session_token`` held the value the cookie carries, so
a read of the table or of an unencrypted dump yielded live sessions. From
this revision on the column holds the SHA-256 of the token
(``services.auth.session.hash_session_token``) and says so in its name:

1. Every existing session is removed (ADR-0150 §3). ``TRUNCATE`` and not
   ``DELETE``: the table is under ``FORCE ROW LEVEL SECURITY``, and a
   ``DELETE`` by a role that row security applies to would remove nothing
   and report success. No table references ``sessions``. Everybody signs in
   once more; a session lives 24 hours at most.
2. ``session_token`` becomes ``session_token_hash`` and
   ``uq_sessions_session_token`` becomes ``uq_sessions_session_token_hash``
   (ADR-0150 §2). The column stays ``TEXT NOT NULL`` and the unique
   constraint keeps serving the lookup. A statement that still names the
   old column fails instead of finding nothing.

No row is converted. Hashing the stored tokens in place would have kept
every session alive, and with it any token that had been read before.

``b035`` stays reserved for ``engagements`` (ADR-0129); this revision
follows b038.

Fully reversible: ``downgrade`` removes every session again — a hash cannot
be turned back into its token, and the older code would look the hashes up
as tokens — and restores both names.
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "b039_hash_session_tokens"
down_revision: str | None = "b038_add_document_readings"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("TRUNCATE TABLE sessions")
    op.alter_column("sessions", "session_token", new_column_name="session_token_hash")
    op.execute(
        "ALTER TABLE sessions "
        "RENAME CONSTRAINT uq_sessions_session_token TO uq_sessions_session_token_hash"
    )


def downgrade() -> None:
    op.execute("TRUNCATE TABLE sessions")
    op.execute(
        "ALTER TABLE sessions "
        "RENAME CONSTRAINT uq_sessions_session_token_hash TO uq_sessions_session_token"
    )
    op.alter_column("sessions", "session_token_hash", new_column_name="session_token")
