# ADR-0143: Platform Database Role — the Web Process No Longer Connects as a Superuser

- **Status:** Accepted (2026-12-07)
- **Date:** 2026-12-07
- **Deciders:** PortfoliFLOW project owner
- **Implements roadmap item:** #025 (Hosted deployment), the database-role half
- **Amends:** ADR-0040 §2 (the sentence that makes the CLI the only code path permitted to use `DATABASE_URL_SUPERUSER`, and the sentence that application code always connects as `portfoliflow_app`), ADR-0063 §4, ADR-0064 §1, ADR-0112 §5 and ADR-0117 §3 (wherever they call the web process's RLS-bypassing engine "Postgres-superuser-bound": the sanctioned paths and their table surfaces stand, the role behind the engine changes).
- **Completes:** ADR-0064 §1, which announced that the regression guard is "extended to cover this third sanctioned path" (the super-admin surface). The guard never was.
- **Honours:** ADR-0035 (tenant isolation by RLS), ADR-0078 (`tenant_context` drops to `APP_DB_ROLE` — relied on, and given one precondition), ADR-0124 §1.2 (`portfoliflow_app` has neither `SUPERUSER` nor `BYPASSRLS` — unchanged), ADR-0142 and the start-up schema check of roadmap #099 (untouched), ADR-0008 (English-only codebase).
- **Tags:** security, multi-tenant, database, hosting, least-privilege, bait-vait

---

## Context

The web process holds two database engines (`web/main.py`). `app.state.engine` connects as `portfoliflow_app` and carries every tenant-scoped request under RLS. `app.state.audit_engine` connects through `DATABASE_URL_SUPERUSER` — as the Postgres superuser — and carries the operations that run before, or across, any tenant context.

Verified against the tree after roadmap #099 (release line `2026.11.1`, migration head `b038`):

1. **The privileged engine has six consumers inside the web process, not one.** ADR-0036 introduced it for `login_audit` writes. ADR-0063 §4 added the pre-tenant session resolve and the subdomain lookup, ADR-0064 §1 the super-admin surface, ADR-0112 §5 the cross-tenant Telegram token scan, ADR-0117 §3 the built-in tick scheduler. Each step was sanctioned on its own; none of them revisited the role.
2. **ADR-0040 §2 is no longer true.** It says the CLI is the only code path permitted to use `DATABASE_URL_SUPERUSER` and that application code must always connect as `portfoliflow_app`. `web/settings.py` reads the variable, the lifespan builds an engine on it, and the bot receives the URL from the lifespan. `cli/_db.py` and `.env.example` still state the old rule.
3. **The regression guard pins five of the six consumers.** `tests/regression/test_audit_engine_only_writes_login_audit.py` says in its own docstring that it does not cover the super-admin surface; `web/main.py` lists five consumers. The super-admin surface is the widest of the six — the only one that writes `tenants`, `users` and `sessions` — and it is the one nothing pins.
4. **None of the six consumers needs a superuser.** Every statement they issue is DML on tables `portfoliflow_app` already holds privileges on, or an advisory lock. What they need beyond the application role is exactly one thing: to read and write rows without a tenant context, which RLS forbids.
5. **`tenant_context` on the privileged engine depends on a role switch.** The tick scheduler and the super-admin seed step open `tenant_context` on that engine; ADR-0078 makes it drop to `APP_DB_ROLE` with `set_config('role', …, true)`. A superuser may switch to any role. A role that is not a superuser may switch only to a role it is a member of.
6. **Configuration is read from one file.** `core/config.py` loads `<checkout>/.env` into the process environment at import; `web/settings.py`, `cli/_db.py` and `db/migrations/env.py` read the same file. A superuser URL written there for Alembic is in the web process's environment as well, whatever its service unit declares.

Release `2026.12.0` prepares a hosted instance that serves several tenants, and testers who are not the owner, from one process reachable from the internet. On that instance a defect in the web process — an injection, a deserialisation fault, a compromised dependency — would today hold a connection that can alter the schema, drop RLS policies, create roles and read server-side files.

Audit relevance: least privilege and segregation of duties for a technical account (BAIT/VAIT access control; ISO 25010 Security — confidentiality, integrity, accountability).

## Decision

1. **A third database role, `portfoliflow_platform`.** `LOGIN`, `BYPASSRLS`; explicitly `NOSUPERUSER`, `NOCREATEDB`, `NOCREATEROLE`, `NOREPLICATION`. It is a member of `portfoliflow_app` with the inherit and the set option, owns no object and receives no grant of its own: it can do what the application role can do, plus address rows across tenants. Membership is what lets `tenant_context` switch to `APP_DB_ROLE` (ADR-0078), and it is what gives the role `SELECT` on `alembic_version`.
2. **A new variable, `DATABASE_URL_PLATFORM`, carries it.** The web process builds its privileged engine from this variable. When it is unset the process falls back to `DATABASE_URL_SUPERUSER`, so an installation made by the guided installer (ADR-0124) or an existing checkout behaves as before. The lifespan logs once which of the two variables the engine was built from — the name, never the URL. The engine keeps its name, `app.state.audit_engine`.
3. **Every in-process consumer uses that one resolved URL.** The six sanctioned paths are:

   | # | Path | Privileged surface | Sanctioned by |
   |---|---|---|---|
   | 1 | `services/auth/local_password.py` | `login_audit`: the lockout count and the attempt row | ADR-0036 |
   | 2 | `web/auth.py::get_optional_session` | `sessions`: the pre-tenant token resolve, read-only | ADR-0063 §4 |
   | 3 | `services/tenant_resolution/resolver.py` | `tenants`: the subdomain lookup, read-only | ADR-0063 §1 |
   | 4 | `bot/token_discovery.py` | `scoped_settings`: the cross-tenant token scan, read-only, on an engine of its own built from the injected URL | ADR-0112 §5 |
   | 5 | `web/tick_scheduler.py` → `services/scheduler/tick_runner.py` | the due reads on `irene_schedule` and `market_data_schedule`; every tenant-scoped statement runs inside `tenant_context` | ADR-0117 §3 |
   | 6 | `web/routes/super_admin.py` → `services/super_admin/operations.py` | `tenants`, `users`, `sessions`, `super_admin_audit`, a read of `login_audit`; the seed step runs inside `tenant_context` | ADR-0064 §1 |

   The bot's token scan and the binding of the deprecated environment token follow the same resolved URL; without it no Telegram bot starts (D-HS-1-1).
4. **The superuser keeps what needs a superuser.** Alembic and the `portfoliflow` CLI — `bootstrap`, the `create-*` commands, the vault commands, `status`, `reset-dev`, `inspect-tenant`, `seed-watchpoints` and the two external tick commands — stay on `DATABASE_URL_SUPERUSER`. `cli/_db.py` remains the only reader of that variable outside the settings fallback of clause 2.
5. **How the role reaches a database.** `db/init/01-create-app-role.sh` creates it on a fresh volume when `PLATFORM_DB_PASSWORD` is set, and only then: the role has no default password, unlike `portfoliflow_app`. For a database that already exists, one idempotent CLI command creates the role or brings its attributes, membership and password to the state of clause 1. The password is read from standard input or the environment, never from the command line.
6. **On a hosted instance the web process is given no superuser credential.** `DATABASE_URL_PLATFORM` is set. The `.env` beside the code carries neither `DATABASE_URL_SUPERUSER` nor the Postgres bootstrap password. Those live in a second file readable by root only, exported for the duration of a migration or CLI run, which the operator starts with `sudo`. The deployment guide of roadmap #025 states the procedure.
7. **The guard covers all six paths, and the database proves the rest.** The regression guard gains the super-admin surface as path 6 and loses nothing. A second guard asserts that no module under `web/`, `bot/` or `services/` reads `DATABASE_URL_SUPERUSER` other than the one fallback. Tests run against a real `portfoliflow_platform` connection and prove: a tenant-scoped read inside `tenant_context` sees one tenant's rows only; the super-admin operations and the seed step still write; the schema check still reports `ok`.

## Rationale

- **The role is cut to the need.** Finding 4: the six consumers need RLS bypass and nothing else. `BYPASSRLS` is the attribute Postgres offers for exactly that.
- **The reduction is real, and bounded.** A connection as `portfoliflow_platform` cannot change the schema, drop or alter an RLS policy, disable a trigger, create or alter a role, load an extension, or read and write files on the database server. It can still read and write every tenant's rows. What this ADR removes is the path from a defect in the web process to the database's structure and its host; confidentiality between tenants inside the web process rests, as before, on `tenant_context` and on the enumeration the guard pins.
- **RLS still binds after the switch.** A role attribute belongs to the role in effect. After `tenant_context` has switched to `APP_DB_ROLE`, the transaction runs without `BYPASSRLS` — the same mechanism ADR-0078 relies on to strip the superuser's bypass. The ADR does not take this on trust: clause 7 demands the proof.
- **Membership instead of separate grants.** The migrations carry no `GRANT`; every table reaches the application role through default privileges. A role that inherits from `portfoliflow_app` needs no migration of its own and cannot drift from it when a table is added.
- **A fallback instead of a rename.** Local installations have no exposure that justifies a breaking change to their `.env`, and the installer's contract (ADR-0124) stays untouched in this release. The log line of clause 2 makes the fallback visible where it must not happen.
- **No default password.** A login role with `BYPASSRLS` and a password printed in a tracked file would be a standing risk on every installation that never asked for the role.

## Alternatives Considered

- **Narrow grants: membership with the set option only, plus table-level grants for the six surfaces.** The database would then enforce what the guard asserts by parsing. Rejected for this release: the grants cannot live in migrations (the role does not exist on every installation), so they would be applied by the CLI command and re-applied after every upgrade that adds a privileged read — a second upgrade step whose omission fails only on the hosted instance. Recorded as the natural successor once the role exists everywhere.
- **`SECURITY DEFINER` functions for each cross-tenant read, and no second role.** Rejected: six paths become a function API owned by a privileged role, the super-admin writes do not fit the shape, and the first migration-managed privileged objects would enter the schema.
- **One role per path.** Rejected: six engines and six credentials in a single-worker process buy little over one enumerated engine with a structural guard (the argument of ADR-0117 §3).
- **Rename the variable and drop the fallback.** Rejected: breaks every existing `.env` and the installer for no gain on a loopback-only installation.
- **Do nothing.** Rejected: a superuser connection inside an internet-facing, multi-tenant process.

## Consequences

### Positive

- On the hosted instance no superuser credential exists in the web process — not in its engine, its environment or its configuration file.
- The widest privileged surface, the super-admin routes, is pinned by the guard for the first time.
- The records agree with the code again: ADR-0040 §2's rule is restated as what it can honestly be.

### Negative / accepted

- `portfoliflow_platform` reads and writes all tenants' rows. A defect in one of the six paths still crosses tenants.
- Installations without `DATABASE_URL_PLATFORM` keep a superuser connection in the web process. Accepted for local use; visible in the log.
- A third role and a second configuration file on the hosted instance: one more password to keep, and an upgrade procedure that names which file a command reads.
- `tenant_context` on the privileged engine now has a precondition — membership in `APP_DB_ROLE` with the set option. A role created by hand without it fails loudly on the first tick, not silently.

### Neutral / follow-ups

- The external tick commands stay on the superuser URL. The hosted instance uses the built-in scheduler; moving the commands to the platform URL would free the timer units of the superuser credential too.
- The guided installer could create the role by default; the fallback could then be retired. That is a successor to ADR-0124.
- Narrow grants (first alternative) once the role exists on every installation.
- The name `audit_engine` describes one of six uses. Renaming it is hygiene, not decided here.

## Implementation Notes (pointers for the build prompt; not prompts)

- `db/init/01-create-app-role.sh`, `compose.test.yml` and `.github/workflows/full-suite.yml` (the test database and CI need the role); a new command under `cli/`.
- `web/settings.py` (the variable and the fallback), `web/main.py` (the engine, the log line, the URL handed to `start_bot`, the module docstring's enumeration).
- `tests/regression/test_audit_engine_only_writes_login_audit.py` (path 6); `tests/repositories/test_tenant_context_rls_enforcement.py` (the same assertions under the platform role); `tests/_db_fixtures.py` (a platform-engine fixture).
- Stale statements to correct: `.env.example` ("Never used by application code"), `cli/_db.py` (module docstring), `db/README.md` ("Two roles are used").

## Compliance & Audit Relevance

- **ISO 25010 quality attributes affected:** Security (confidentiality, integrity, accountability).
- **Regulatory references:** BAIT/VAIT — least privilege for technical accounts; separation of the operating account from the administrative account.
- **Audit evidence:** the role's attributes in `pg_roles` and its membership in `pg_auth_members`; the regression guard and the tests named in clause 7; the start-up log line naming the variable; the deployment guide's two-file procedure.

## References

- Related ADRs: ADR-0035, ADR-0036, ADR-0040, ADR-0063, ADR-0064, ADR-0078, ADR-0112, ADR-0117, ADR-0124, ADR-0142.
- PostgreSQL 16 documentation: role attributes (`BYPASSRLS`), role membership (`GRANT … WITH INHERIT, SET`), `SET ROLE`, row security policies.
- Roadmap #025; decisions D-HS-2-1 … of the hosting-readiness track, strand HS-2.

---

## Revision History

| Date       | Author                     | Change                    |
|------------|----------------------------|---------------------------|
| 2026-12-07 | PortfoliFLOW project owner | Initial draft             |
| 2026-12-07 | PortfoliFLOW project owner | Accepted; index row added |
