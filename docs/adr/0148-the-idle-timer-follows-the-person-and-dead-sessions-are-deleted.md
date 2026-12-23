# ADR-0148: The Idle Timer Follows the Person, and Dead Sessions Are Deleted

- **Status:** Accepted (2026-12-23)
- **Date:** 2026-12-23
- **Deciders:** PortfoliFLOW project owner
- **Implements roadmap item:** none — register items QW-3 and QW-8 of the clean-up and quality round before release `2026.12.0`.
- **Amends:** ADR-0065 §1a and §3 (the throttled touch moves from `require_authenticated_session` and nine loaders to `require_session`, the dependency of every request a person makes), as an annex amendment. ADR-0065 stays Accepted and unedited; this ADR records the revision (ADR-0134 §3 precedence). It also builds the clean-up of expired sessions that ADR-0036's migration announced and no strand delivered.
- **Honours:** ADR-0036 §1 (idle timeout 8 hours, absolute timeout 24 hours — both unchanged), ADR-0120, ADR-0125 §5 and ADR-0126 Decision 4 (a poll must not keep alive a session nobody uses), ADR-0143 clause 3 (no new use of the privileged engine), ADR-0078 (every write of this ADR runs as the application role under row-level security), ADR-0008 (English-only codebase).
- **Tags:** security, sessions, authentication, hosting, multi-tenant, maintainability

---

## Context

Verified against the tree image of 2026-12-23:

1. **The idle timer is reset by some surfaces only.** `web/auth.py::require_session` resolves the session and writes nothing. The reset (`SessionRepository.touch_throttled`) runs in `require_authenticated_session`, which only the role dependencies use, and in the loaders of nine route modules: the Area page, overview, charts, statistics, portfolio analysis, portfolio review, limits, benchmarks and the Planning Desk. 209 route parameters in 23 route modules depend on plain `require_session` — among them 36 in Cases, 26 in the chat, 22 each in Transactions and Investments and 20 in the Watch Desk.
2. **So a person can be signed out while working.** Whoever works for eight hours inside one of those Areas without loading an Area page reaches the idle timeout. The next autosave or chat turn is then answered with the redirect to `/login`.
3. **Three requests are deliberately silent.** The polls `GET /api/market-data/refresh/poll`, `GET /api/overview/refresh/poll` and `GET /api/watch-desk/briefing/poll` are sent by a page every 15 seconds. They depend on `require_session` because it does not touch (ADR-0120, ADR-0125 §5, ADR-0126 Decision 4).
4. **No session row is ever deleted on expiry.** The read paths ignore a row that is past its idle or absolute bound. Migration `b003` created `ix_sessions_expires_at` "for the cleanup sweep that Phase-3 introduces"; no sweep was built. Rows are deleted at sign-out, when a user's sessions are revoked and with their user.
5. **Rows come into being in one place.** `web/routes/login.py` is the only caller of `SessionRepository.create_session`.

## Decision

### 1. Every request a person makes resets the idle timer

`require_session` performs the throttled touch. It is the dependency of every route a person calls, so the reset no longer depends on the Area. The timeouts stay as they are: 8 hours idle, 24 hours absolute (ADR-0036 §1). The throttle stays at 60 seconds (ADR-0065 §1a).

The touch keeps the shape ADR-0065 §1a gave it: a short `tenant_context` of its own that opens, updates, commits and closes before the handler starts. One thing is added in front of it. The session just resolved carries its `last_seen_at`; while that is younger than the throttle window, no context is opened. A request inside the window costs nothing beyond the resolve.

`require_authenticated_session` remains as the name the role dependencies are wired to. It returns what `require_session` resolved and adds nothing.

### 2. A request a page sends by itself does not

The three polls depend on the new `require_session_without_touch`: the resolve and the redirect of the former `require_session`, with no write. A tab left open on a waiting poll does not keep its session alive, and a session that idles out during a poll is sent to `/login` as before.

A route added later that a page calls on a timer takes this dependency. `tests/web/test_session_lifetime.py` names the three polls and fails when one of them moves to the touching dependency.

### 3. A sign-in deletes the tenant's dead sessions

A session row is dead when its absolute bound has passed or it has not been seen for the idle timeout — the two conditions under which it is already treated as absent. `SessionRepository.delete_expired` deletes such rows. The login route calls it in the transaction that creates the new session: inside `tenant_context`, as the application role, confined to the tenant by row-level security.

The owner decided on 2026-12-23 which rows are deleted. The place is this ADR's: the first proposal was the tick; the sign-in was chosen while the prompt was written, for the reasons under Alternatives.

### 4. Not decided here

- The `touch_throttled` calls in the nine loaders. They are redundant since §1 and harmless: inside the throttle window the statement matches no row. Removing them is a follow-up.
- Storing a hash of the session token instead of the token (register item OPS-3), and sign-in throttling in the application (OPS-4).

## Rationale

- The timer is meant to measure whether a person is there. A reset that depends on which Area the person works in measures something else, and it fails in exactly the Areas with the longest working sessions.
- One place instead of ten: a route added tomorrow resets the timer without anyone remembering to.
- Rows are created at sign-in only. A delete at sign-in therefore bounds the table by construction: a tenant whose table could grow is a tenant that signs in.

## Alternatives Considered

- **Switch each interactive route to `require_authenticated_session`.** About 200 edits, and the next new route starts on the wrong dependency again. Rejected.
- **Touch inside `get_optional_session`.** That resolve runs on the privileged engine before a tenant is known; a write there would be a new privileged write, against ADR-0143 clause 3. Rejected.
- **Let the polls reset the timer too.** An open tab would then never idle out; only the absolute bound would end its session. Rejected by the owner, and against ADR-0120.
- **Delete dead sessions in the tick.** The tick's privileged surface is read-only due reads on the schedule tables (ADR-0117 §3, ADR-0143 clause 3). A sweep there needs either a privileged cross-tenant delete or a tenant enumeration plus one transaction per tenant and tick, a fourth runner entry point in both tick hosts and a wider regression guard. It would delete sooner on a dormant tenant and nothing else. Rejected for the sign-in, which needs none of it.

## Consequences

### Positive

- Nobody is signed out while working, in any Area.
- A request inside the throttle window opens no transaction at all, on the role-gated routes as well — fewer statements than before.
- The `sessions` table no longer grows without bound, and the privileged surface is unchanged.

### Negative / accepted

- `require_session` now writes, at most once a minute per session. Code that needs a session without the write has to say so by depending on `require_session_without_touch`.
- The first comparison uses the web host's clock against a timestamp the database wrote. A web host whose clock runs behind the database by more than the throttle window resets the timer later by that difference; the database's own comparison still decides every write. Accepted: both run on one machine in every supported installation.
- A tenant nobody signs in to keeps its dead rows until the next sign-in. Their number cannot grow in that time.
- The delete shares the sign-in's transaction. If it fails, the sign-in fails with it. Accepted: it is one statement on the tenant's own rows, and a silent failure would bring the growth back unnoticed.

### Neutral / follow-ups

- The nine loaders' own touches can go (§4).
- `ix_sessions_expires_at` stays.

## Implementation Notes

- `web/auth.py`: `require_session_without_touch` (the former body of `require_session`), `require_session` (the touch, with the comparison in front), `require_authenticated_session` (returns the session).
- `web/routes/market_data.py`, `web/routes/overview.py`, `web/routes/watch_desk.py`: the three polls depend on `require_session_without_touch`.
- `services/auth/session.py`: `SessionRepository.delete_expired`. `web/routes/login.py`: called before `create_session`, in the same `tenant_context`.
- Tests: `tests/web/test_session_lifetime.py` (new — the reset, the throttle window, the silent poll, the idled-out session, the delete at sign-in, the three polls' dependency), `tests/auth/test_session_repository.py` (which rows `delete_expired` removes, and that another tenant's rows stay).

## Compliance & Audit Relevance

- **ISO 25010:** Security (Authenticity, Accountability — session lifetime follows use, and dead sessions do not accumulate), Reliability (Availability — no sign-out during work), Maintainability (Modifiability — one place resets the timer).
- **Regulatory references:** none specific. The session bounds an auditor is shown (ADR-0036 §1) are unchanged; what changes is that the idle bound now measures the person's activity on every surface.
- **Audit evidence:** this ADR; the tests named above.

## References

- ADR-0036 (§1), ADR-0065 (§1a, §3), ADR-0078, ADR-0117 (§3), ADR-0120, ADR-0125 (§5), ADR-0126 (Decision 4), ADR-0134 (§3), ADR-0143 (clause 3).

---

## Revision History

| Date       | Author                     | Change                                                     |
|------------|----------------------------|------------------------------------------------------------|
| 2026-12-23 | PortfoliFLOW project owner | Initial draft; accepted the same day; index row added      |
