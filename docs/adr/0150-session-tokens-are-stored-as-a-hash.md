# ADR-0150: Session Tokens Are Stored as a Hash

- **Status:** Accepted (2026-12-23)
- **Date:** 2026-12-23
- **Deciders:** PortfoliFLOW project owner
- **Implements roadmap item:** none — register item OPS-3 of the clean-up and quality round before release `2026.12.0`.
- **Amends:** ADR-0036 §1 as it was built (migration `b003` stored the session token itself, and the module docstring of `services/auth/session.py` stated that as a position), and ADR-0063 §4, whose pre-tenant resolve names the column `session_token` — as an annex amendment. Both stay Accepted and unedited; this ADR records the revision (ADR-0134 §3 precedence).
- **Honours:** ADR-0036 §1 (server-side sessions, a 256-bit random token, idle timeout 8 hours, absolute timeout 24 hours — all unchanged), ADR-0063 §4 and ADR-0143 clause 3 (the pre-tenant resolve stays one read of `sessions` on the privileged engine; no new use of that engine), ADR-0148 (the reset of the idle timer and the delete at sign-in are unchanged), ADR-0034 §5 (the migration ships a working `downgrade()`), ADR-0008 (English-only codebase).
- **Tags:** security, sessions, authentication, hosting, persistence

---

## Context

Verified against the tree image of 2026-12-23:

1. **The table holds what the cookie carries.** `SessionRepository.create_session` draws `secrets.token_urlsafe(32)` and inserts it into `sessions.session_token`. `SessionRepository.get_by_token` and the pre-tenant resolve in `web/auth.py::get_optional_session` select by it.
2. **So whoever can read the table holds every live session**, for up to 24 hours per row: a database role with read access, a dump, a restored backup. The hosted backups are encrypted; a dump made by hand need not be.
3. **The plaintext was a stated position, and it had no decision behind it.** The module docstring said the token is "stored in plaintext (rotation, not hashing, is the protection)" and cited ADR-0036 §1. ADR-0036 decides server-side sessions and the two timeouts and says nothing about how the token is stored. The position existed in the code only.
4. **The CSRF token is a different case.** `sessions.csrf_token` is compared with what a request sends; no row is looked up by it, and it is useless without the session cookie.
5. **Nobody outside the test owners signs in yet.** The first tenants are expected at the end of January 2027 at the earliest.

## Decision

### 1. The table holds the SHA-256 of the token

The cookie carries the token as before: 256 random bits from `secrets.token_urlsafe(32)`. The row carries the SHA-256 of the token's UTF-8 bytes as 64 lowercase hex digits. `services.auth.session.hash_session_token` is the one place that computes it; the repository and the pre-tenant resolve both call it. The token is not sent to the database.

There is no salt and no slow hash. A salt defends guessable inputs against precomputed tables, and a slow hash makes guessing expensive. A token of 256 random bits cannot be guessed, and the lookup needs a value that is the same on every request.

### 2. The column says what it holds

`session_token` becomes `session_token_hash`, and `uq_sessions_session_token` becomes `uq_sessions_session_token_hash` (migration `b039`). A statement that still names the old column fails. Under an unchanged name it would have compared a token with a hash and found nothing: a sign-in that loops back to the login page, with no error anywhere.

### 3. Existing sessions end with the migration

`b039` empties the table before it renames the column. Everybody signs in once more. The rows are not hashed in place: that would keep alive every session whose token may already have been read, which is the case this change is for.

### 4. `SessionDTO.session_token` stays

The DTO still carries the token. `create_session` returns the one it drew, so that the login route can set the cookie; a resolve returns the one the request presented. It is never read from the row.

### 5. Not decided here

- "Changing one's own password" (a roadmap idea from #025), which the register coupled with this item. It is a feature; it stays on the roadmap and is due before the first tenants sign in (owner, 2026-12-23).
- Sign-in throttling in the application (register item OPS-4).
- `csrf_token` stays as it is (Context 4).

## Rationale

- A server that holds a bearer secret should hold what verifies it, not the secret. Passwords have been stored that way since ADR-0036; the session token is the same kind of value with a shorter life.
- The cost is one SHA-256 of a 43-character string per request.
- Ending every session now costs the test owners one sign-in. After the first tenants it would cost every user one.

## Alternatives Considered

- **Hash the rows in place** (`encode(sha256(convert_to(session_token, 'UTF8')), 'hex')`). Nobody would have to sign in again. It keeps every existing session alive, including one whose token was read before. Rejected by the owner.
- **Keep the column name.** Eight test modules name the column, so fewer edits. Rejected for the reason in §2.
- **A keyed hash (HMAC) with a server secret.** One more secret to store, rotate and back up, and nothing gained: the SHA-256 of 256 random bits can be neither inverted nor guessed. Rejected.
- **Leave the tokens and rely on encrypted backups.** That was the state. It protects one of the copies. Rejected.

## Consequences

### Positive

- A read of `sessions`, of a dump or of a restored backup yields no usable session.
- How the token is stored is decided in an ADR. Until now a docstring stated it and cited an ADR that does not say it.

### Negative / accepted

- Upgrading to the release that carries `b039` signs everybody out once.
- A session row can no longer be found from a cookie value by eye; whoever needs that computes `hash_session_token` first. Tests that hand-craft a session row insert the hash.
- Downgrading `b039` ends every session again: a hash cannot be turned back into its token.

### Neutral / follow-ups

- The timeouts, the cookie's attributes, the CSRF mechanism and `ix_sessions_expires_at` are unchanged.
- The query printed in ADR-0063 §4 names the old column. Its shape is unchanged: one read by a unique value.

## Implementation Notes

- `services/auth/session.py`: `hash_session_token`; `create_session` inserts the hash and returns the token it drew; `get_by_token` selects by the hash.
- `web/auth.py::get_optional_session`: `WHERE session_token_hash = :token_hash`, bound to the hash of the cookie's value.
- `db/migrations/versions/2026_12_23_1400_b039_hash_session_tokens.py`: `TRUNCATE`, then the rename of column and constraint; `downgrade` truncates and renames back. `TRUNCATE` and not `DELETE`, because `sessions` is under `FORCE ROW LEVEL SECURITY`: a `DELETE` by a role that row security applies to removes nothing and reports success.
- Tests: `tests/auth/test_session_repository.py` (the row holds the hash, and the hash is not accepted as a token), `tests/regression/test_b039_session_token_hash_roundtrip.py` (the names and the emptied table, in both directions), and the test modules that read or write the column.

## Compliance & Audit Relevance

- **ISO 25010:** Security (Confidentiality, Authenticity — a copy of the session store is not a set of credentials).
- **Regulatory references:** DSGVO Art. 32 (security of processing), as ADR-0036 records it for password storage.
- **Audit evidence:** this ADR; migration `b039`; the tests named above.

## References

- ADR-0034 (§5), ADR-0036 (§1), ADR-0063 (§4), ADR-0134 (§3), ADR-0143 (clause 3), ADR-0148.

---

## Revision History

| Date       | Author                     | Change                                                     |
|------------|----------------------------|------------------------------------------------------------|
| 2026-12-23 | PortfoliFLOW project owner | Initial draft; accepted the same day; index row added      |
