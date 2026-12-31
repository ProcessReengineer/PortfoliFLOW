# Hosted deployment

How to run PortfoliFLOW as a hosted instance: one server, several tenants,
each on its own host name, behind TLS. The guide was written for the
reference instance — Ubuntu 26.04 LTS, podman 5, Caddy 2.11, one small
virtual server — and every file it installs is in
[`docs/deploy/hosted/`](hosted/). Replace `example.com` with the instance's
domain throughout.

The local installer (`scripts/install.sh`, ADR-0124) does not cover this
case and is not used here.

## 1. What you build

```
browser ── TLS ──> Caddy (:443) ──> portfoliflow-web (127.0.0.1:8000, user portfoliflow)
                                        │
                                        ├─ DATABASE_URL           portfoliflow_app       (row-level security applies)
                                        └─ DATABASE_URL_PLATFORM  portfoliflow_platform  (cross-tenant paths, ADR-0143)
                                                 │
                                    PostgreSQL 16 in a podman container (127.0.0.1:5432)
```

The rules the layout follows:

- **The web process is not a database superuser and cannot become one.**
  Its environment file holds two URLs, for `portfoliflow_app` and
  `portfoliflow_platform`. The superuser credential is in a second file that
  only root can read.
- **The web process cannot change its own code.** The installation under
  `/opt/portfoliflow` belongs to root. The process runs as the system
  account `portfoliflow`, reads the code, and writes only to
  `/var/lib/portfoliflow` and a private `/tmp`.
- **Alembic and the CLI run through one wrapper**, `sudo portfoliflow-admin`,
  which is the only reader of the superuser credential besides the database
  container.
- **Nothing but Caddy listens on a public address.** The web process and
  Postgres bind to `127.0.0.1`.
- **One web process, one worker.** Multi-worker operation is not supported.
  Start no second web process on the same database either: at its start it
  would take the first one's running agents for left-overs and end them.

| Path | Owner, mode | What |
|---|---|---|
| `/opt/portfoliflow` | root | the checkout at a release tag, and its `.venv` |
| `/opt/portfoliflow/.env` | root:portfoliflow, 0640 | the web process's settings; no superuser credential |
| `/etc/portfoliflow/admin.env` | root, 0600 | database passwords and `DATABASE_URL_SUPERUSER` |
| `/etc/portfoliflow/backup-recipients.txt` | root, 0644 | the age **public** key backups are encrypted to |
| `/var/lib/portfoliflow` | portfoliflow, 0750 | the account's home and `DATA_DIR` |
| `/var/backups/portfoliflow` | root:pfbackup, 2750 | encrypted dumps, fourteen at most |
| `/var/log/caddy/portfoliflow-access.log` | caddy | the access log fail2ban reads |

## 2. Prerequisites

- Ubuntu 26.04 LTS with an account that may use `sudo`.
- Caddy 2.11 already serving the server's other sites.
- A DNS record that points every tenant host name at the server (a wildcard
  record `*.example.com` is the simplest). Caddy obtains one certificate per
  host name over HTTP-01, so ports 80 and 443 must be reachable.
- A second machine (the "home machine") that pulls the backups, holds the
  age private key and runs the monitor.
- At least 4 GiB of memory. Add a swap file if the server has none:

  ```bash
  sudo fallocate -l 2G /swapfile && sudo chmod 600 /swapfile
  sudo mkswap /swapfile && sudo swapon /swapfile
  echo '/swapfile none swap sw 0 0' | sudo tee -a /etc/fstab
  ```

Packages:

```bash
sudo apt update
sudo apt install podman python3-venv git age fail2ban rsync jq
```

**Python.** The instance uses the system Python (3.14 on Ubuntu 26.04).
Continuous integration runs the fast test tier on Python 3.14 on every push,
and that tier runs *without a database*. The full suite meets 3.14 only when
it is dispatched by hand with that version (`full-suite.yml`); without such a
run the database driver on 3.14 is proven by the first walk on the server,
not by CI. If the system Python turns out not to work,
the fallback is a Python 3.13 managed by `uv`, installed where the service
account can read it:

```bash
sudo env UV_PYTHON_INSTALL_DIR=/opt/uv-python uv venv --python 3.13 /opt/portfoliflow/.venv
sudo uv pip install --python /opt/portfoliflow/.venv/bin/python -e /opt/portfoliflow
```

Everything else in this guide is the same for both.

## 3. Accounts and directories

```bash
sudo useradd --system --create-home --home-dir /var/lib/portfoliflow \
     --shell /usr/sbin/nologin portfoliflow
sudo chmod 0750 /var/lib/portfoliflow
sudo install -d -m 0755 /etc/portfoliflow
```

## 4. The code

```bash
sudo git clone https://github.com/ProcessReengineer/PortfoliFLOW /opt/portfoliflow
sudo git -C /opt/portfoliflow checkout <release-tag>        # e.g. 2026.12.0
sudo python3 -m venv /opt/portfoliflow/.venv
sudo /opt/portfoliflow/.venv/bin/pip install --upgrade pip
sudo /opt/portfoliflow/.venv/bin/pip install -e /opt/portfoliflow
sudo /opt/portfoliflow/.venv/bin/python -m compileall -q \
     /opt/portfoliflow/core /opt/portfoliflow/services /opt/portfoliflow/modules \
     /opt/portfoliflow/web /opt/portfoliflow/bot /opt/portfoliflow/cli
```

`compileall` matters because the web process cannot write bytecode into a
directory that belongs to root; without it every start compiles in memory.

Record what was installed — dependency versions are not pinned, so this
list is the only record of what the instance runs:

```bash
python3 --version
sudo /opt/portfoliflow/.venv/bin/pip freeze | sudo tee /etc/portfoliflow/pip-freeze-$(date +%F).txt >/dev/null
```

Install the helpers. They are copied out of the checkout so that what root
runs from a timer is a fixed file; repeat this block after every upgrade:

```bash
cd /opt/portfoliflow/docs/deploy/hosted
sudo install -m 0755 portfoliflow-admin      /usr/local/sbin/portfoliflow-admin
sudo install -m 0755 portfoliflow-backup.sh  /usr/local/sbin/portfoliflow-backup
sudo install -m 0755 portfoliflow-restore.sh /usr/local/sbin/portfoliflow-restore
```

## 5. The two environment files

Generate three passwords. Use hex: it needs no quoting in any of the places
a password ends up (podman, systemd, a URL).

```bash
openssl rand -hex 24      # three times: POSTGRES_PASSWORD, APP_DB_PASSWORD, PLATFORM_DB_PASSWORD
```

**The root-only file** — read by the database container and by
`portfoliflow-admin`, and by nothing else:

```bash
sudo install -m 0600 -o root -g root \
     /opt/portfoliflow/docs/deploy/hosted/admin.env.example /etc/portfoliflow/admin.env
sudoedit /etc/portfoliflow/admin.env
```

**The file beside the code** — read by the web process:

```bash
sudo install -m 0640 -o root -g portfoliflow \
     /opt/portfoliflow/docs/deploy/hosted/env.example /opt/portfoliflow/.env
sudoedit /opt/portfoliflow/.env
```

Fill in the two passwords inside the URLs, `BUILD_SHA`
(`git -C /opt/portfoliflow rev-parse --short HEAD`), `SUPER_ADMIN_EMAIL`,
and the vault key:

```bash
sudo /opt/portfoliflow/.venv/bin/portfoliflow vault-generate-key
```

> **Keep three things off the server**, on the home machine: a copy of
> `/etc/portfoliflow/admin.env`, the vault key
> (`CREDENTIAL_VAULT_MASTER_KEY`), and the age private key of section 10. A
> database dump contains none of them, and without the vault key the
> credentials the tenants stored cannot be decrypted
> ([`credential-vault.md`](credential-vault.md)).

Check that the file beside the code holds no superuser credential — this
must print nothing:

```bash
sudo grep -E 'DATABASE_URL_SUPERUSER|POSTGRES_PASSWORD' /opt/portfoliflow/.env
```

## 6. Postgres

Postgres runs as a podman container under systemd (a Quadlet unit), with the
image, the configuration file and the init script that `compose.yml` uses on
a laptop.

```bash
sudo podman pull docker.io/library/postgres:16
sudo install -m 0644 /opt/portfoliflow/docs/deploy/hosted/portfoliflow-postgres.container \
     /etc/containers/systemd/
sudo systemctl daemon-reload
sudo systemctl start portfoliflow-postgres.service
systemctl status portfoliflow-postgres.service --no-pager
```

`systemctl start` returns when the container reports healthy. Quadlet
generates the service from the `.container` file at every `daemon-reload`;
it cannot be "enabled" — its `[Install]` section is what starts it at boot.
If the service is not found, look at what the generator says:

```bash
/usr/lib/systemd/system-generators/podman-system-generator --dryrun
```

On the first start the init script creates the application role and —
because `PLATFORM_DB_PASSWORD` is set — the platform role. Check the three
roles:

```bash
sudo podman exec portfoliflow-postgres psql -U postgres -d portfoliflow -c \
  "SELECT rolname, rolsuper, rolbypassrls FROM pg_roles WHERE rolname IN ('postgres','portfoliflow_app','portfoliflow_platform') ORDER BY 1"
```

Expected: `portfoliflow_app` with neither attribute, `portfoliflow_platform`
with `rolbypassrls` only, `postgres` with both.

A database that already exists gets the platform role from the CLI instead;
the password comes from `PLATFORM_DB_PASSWORD` in the root-only file:

```bash
sudo portfoliflow-admin portfoliflow create-platform-role
```

## 7. Schema and first accounts

Everything that needs the superuser goes through `portfoliflow-admin`:

```bash
sudo portfoliflow-admin sh -c 'cd db && alembic upgrade head'
sudo portfoliflow-admin portfoliflow status
```

Bootstrap creates the system tenant (`admin`) and the primary tenant
(`minathena-capital`) with its owner. Passwords travel on standard input,
never on the command line:

```bash
read -rs OWNER_PW && printf '%s\n' "$OWNER_PW" | \
  sudo portfoliflow-admin env SUPER_ADMIN_EMAIL= portfoliflow bootstrap --email owner@example.com --password-stdin
read -rs ADMIN_PW && printf '%s\n' "$ADMIN_PW" | \
  sudo portfoliflow-admin portfoliflow create-super-admin --email "<SUPER_ADMIN_EMAIL>" --password-stdin
unset OWNER_PW ADMIN_PW
```

Bootstrap runs with `SUPER_ADMIN_EMAIL` emptied for that one command:
`.env` names the super-admin's address for `create-tenant`, and bootstrap
refuses to run when it finds the address without `SUPER_ADMIN_PASSWORD`.
The super-admin is created by the second command instead.

## 8. The web process

```bash
sudo install -m 0644 /opt/portfoliflow/docs/deploy/hosted/portfoliflow-web.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now portfoliflow-web.service
journalctl -u portfoliflow-web.service -n 30 --no-pager
curl -s http://127.0.0.1:8000/health | jq .
```

Two things to see:

- the log line `privileged engine: built from DATABASE_URL_PLATFORM`. If it
  says `DATABASE_URL_SUPERUSER (fallback …)` instead, the file beside the
  code holds a superuser URL — remove it;
- `/health` answering `"status": "ok"` and `"schema": "ok"`.

## 9. Caddy and fail2ban

Merge [`hosted/Caddyfile.example`](hosted/Caddyfile.example) into the
server's Caddyfile, with the real host names, then:

```bash
sudo caddy validate --config /etc/caddy/Caddyfile
sudo systemctl reload caddy
curl -s https://admin.example.com/health | jq .status
```

The first request to each host name takes a few seconds while Caddy obtains
its certificate.

Log in once at `https://minathena-capital.example.com`, then check that the
application saw the browser's address and not `127.0.0.1`:

```bash
sudo podman exec portfoliflow-postgres psql -U postgres -d portfoliflow -c \
  "SELECT created_at, ip_address, success FROM login_audit ORDER BY created_at DESC LIMIT 3"
```

**fail2ban** bans an address after ten failed logins in ten minutes, for one
hour:

```bash
cd /opt/portfoliflow/docs/deploy/hosted
sudo install -m 0644 fail2ban-filter.conf /etc/fail2ban/filter.d/portfoliflow-login.conf
sudo install -m 0644 fail2ban-jail.conf   /etc/fail2ban/jail.d/portfoliflow-login.conf
sudo systemctl restart fail2ban
sudo fail2ban-client status portfoliflow-login
```

The filter was written against the access-log line of Caddy 2.11 and tested
against lines of that shape, not against a running fail2ban. Prove it on the
server after a few deliberately wrong logins — it must report matches:

```bash
sudo fail2ban-regex /var/log/caddy/portfoliflow-access.log /etc/fail2ban/filter.d/portfoliflow-login.conf
```

Unban an address with
`sudo fail2ban-client set portfoliflow-login unbanip <address>`.

> **Two different lockouts.** fail2ban bans an *address*. Separately, the
> application locks an *e-mail address* after five failed logins within
> fifteen minutes, whoever made them. On a small test instance this is
> accepted: somebody who knows a user's e-mail address can keep that user
> locked out by failing logins on purpose. fail2ban limits how fast one
> address can do that; it does not prevent it.

## 10. Backup and restore

Every night the server dumps the database, **restores the dump into a
scratch database to prove it restores**, encrypts it with
[age](https://age-encryption.org) and keeps the newest fourteen. The server
holds only the public key and cannot read its own backups. The home machine
pulls the files over SSH through an account that can only read that one
directory.

**On the home machine**, create the key pair once. The key file stays there
and never goes to the server:

```bash
mkdir -p ~/.config/portfoliflow && chmod 700 ~/.config/portfoliflow
age-keygen -o ~/.config/portfoliflow/backup-key.txt      # prints the public key
```

**On the server**, store the public key and set up the directory, the pull
account and the timer:

```bash
echo 'age1…the public key…' | sudo tee /etc/portfoliflow/backup-recipients.txt
sudo useradd --system --create-home --home-dir /var/lib/pfbackup --shell /bin/sh pfbackup
sudo install -d -m 2750 -o root -g pfbackup /var/backups/portfoliflow
cd /opt/portfoliflow/docs/deploy/hosted
sudo install -m 0644 portfoliflow-backup.service portfoliflow-backup.timer /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now portfoliflow-backup.timer
sudo systemctl start portfoliflow-backup.service          # one run now
journalctl -u portfoliflow-backup.service -n 20 --no-pager
```

The last log line of a good run starts with `portfoliflow-backup: ok:` and
names the file, the number of tables and the Alembic revision. A dump that
does not restore is never encrypted or published; the run fails and the
earlier dumps stay.

**The pull account.** Give `pfbackup` the home machine's public SSH key,
locked to read-only rsync on the backup directory (`rrsync` ships with the
`rsync` package; check `command -v rrsync`). One line in
`/var/lib/pfbackup/.ssh/authorized_keys`, owned by `pfbackup`, mode 0600:

```
command="/usr/bin/rrsync -ro /var/backups/portfoliflow",restrict ssh-ed25519 AAAA… home-pull
```

**On the home machine**, install the pull and the monitor (section 11) from
[`hosted/home/`](hosted/home/); the unit files carry their install commands.
Then prove the whole chain once — pull, decrypt, restore into a throwaway
Postgres (run it where `portfoliflow-restore.sh` lies):

```bash
systemctl --user start portfoliflow-backup-pull.service
newest=$(ls ~/backups/portfoliflow/portfoliflow-*.dump.age | sort | tail -1)
age -d -i ~/.config/portfoliflow/backup-key.txt -o /tmp/portfoliflow.dump "$newest"
podman run -d --name pf-restore-check -e POSTGRES_PASSWORD=scratch docker.io/library/postgres:16
sleep 10
PF_RESTORE_CONTAINER=pf-restore-check ./portfoliflow-restore.sh /tmp/portfoliflow.dump restore_check
podman rm -f pf-restore-check && rm /tmp/portfoliflow.dump
```

`portfoliflow-restore.sh` only ever restores into a database that does not
exist yet, so it cannot damage a live one.

**Making a restored database the live one** (on the server, after copying a
decrypted dump there):

```bash
sudo portfoliflow-restore /root/portfoliflow.dump portfoliflow_restored
sudo systemctl stop portfoliflow-web.service
sudo podman exec portfoliflow-postgres psql -U postgres -d postgres \
  -c 'ALTER DATABASE portfoliflow RENAME TO portfoliflow_before_restore' \
  -c 'ALTER DATABASE portfoliflow_restored RENAME TO portfoliflow'
sudo systemctl start portfoliflow-web.service
```

Drop `portfoliflow_before_restore` once the restored instance has been
checked, and delete the decrypted dump.

**Rebuilding on a new server** needs the three things kept off the server
(section 5): install as above with the saved `admin.env` — the first start
re-creates the roles with the same passwords — then restore the newest dump
as shown, and put the saved vault key into `.env`.

## 11. Monitoring

`GET /health` always answers 200; whether the instance is fine is in the
body. [`hosted/home/portfoliflow-monitor.sh`](hosted/home/portfoliflow-monitor.sh)
runs on the home machine every five minutes, reads the body and alerts
through [ntfy](https://ntfy.sh) when the instance is not fine twice in a
row, and once more when it is fine again. Not fine is: `status` is not
`ok`, or the built-in tick scheduler has stopped (`tick_scheduler.alive`
is `false`), or its ticks fail (`tick_scheduler.consecutive_failures` is
above 0). `status` is the schema verdict taken at start and stays `ok`
when the database goes away later; the tick reads the database every
interval, so a database that is gone shows as failing ticks. The pull script alerts the same way
when a pull fails or the newest dump is older than 36 hours.

Settings for both are in one file, from
[`hosted/home/home.env.example`](hosted/home/home.env.example):
`~/.config/portfoliflow/home.env`, mode 0600. Subscribe to the topic in the
ntfy app on your phone. Test red and green once:

```bash
sudo systemctl stop portfoliflow-web.service       # on the server; wait for two checks
sudo systemctl start portfoliflow-web.service
```

## 12. Configuration review

Before the first user logs in, check these in `/opt/portfoliflow/.env`:

| Setting | Value on a hosted instance | Why |
|---|---|---|
| `DATABASE_URL_SUPERUSER` | **absent** | the web process must not hold it (ADR-0143) |
| `DATABASE_URL`, `DATABASE_URL_PLATFORM` | host `127.0.0.1` | the port is published on IPv4 loopback only |
| `SESSION_COOKIE_SECURE` | `true` | TLS ends at Caddy |
| `WEB_HOST`, `WEB_PORT` | `127.0.0.1`, `8000` | Caddy is the only client |
| `BUILD_SHA` | the checkout's short SHA | status bar and AGPL source link |
| `DATA_DIR` | `/var/lib/portfoliflow` | the only writable directory |
| `WEB_MAX_UPLOAD_SIZE_MB` | `50` | Caddy's body limit sits just above |
| `TICK_SCHEDULER_ENABLED` | `true` | the built-in scheduler; no external timer units |
| `AI_TURN_CONCURRENCY_LIMIT` | `4` | Shirley turns of different people that may run at once (1 to 16; `1` is serial) |
| `AGENT_CONCURRENCY_LIMIT` | unset | agents' jobs that may run at once on the machine; unset is the turn limit minus one, `0` switches agents off, a value above the turn limit minus one stops the start (ADR-0152) |
| `AGENT_JOBS_PER_TENANT` | `3` | agents' jobs that may run at once for one tenant (1 or more) |
| `CREDENTIAL_VAULT_MASTER_KEY` | set, and saved elsewhere | tenants store their own provider keys |
| `OPENROUTER_API_KEY` | empty | no application-wide key |
| `TELEGRAM_BOT_ENABLED`, `VOICE_ENABLED` | `false` | off until deliberately switched on |
| `LOCAL_DEV_TENANT_SUBDOMAIN` | unset | every request carries a tenant host name |

## 13. Upgrading

An upgrade is **stop, migrate, start** — in that order, because a web
process does not start on a database that is behind its code:

```bash
sudo systemctl start portfoliflow-backup.service           # a dump from before the upgrade
curl -s http://127.0.0.1:8000/health | jq .readings_in_flight   # 0 — or wait, see below
sudo systemctl stop portfoliflow-web.service
sudo git -C /opt/portfoliflow fetch --tags
sudo git -C /opt/portfoliflow checkout <new-release-tag>
sudo /opt/portfoliflow/.venv/bin/pip install -e /opt/portfoliflow
sudo /opt/portfoliflow/.venv/bin/python -m compileall -q \
     /opt/portfoliflow/core /opt/portfoliflow/services /opt/portfoliflow/modules \
     /opt/portfoliflow/web /opt/portfoliflow/bot /opt/portfoliflow/cli
sudoedit /opt/portfoliflow/.env                            # BUILD_SHA
sudo portfoliflow-admin sh -c 'cd db && alembic upgrade head'
sudo systemctl start portfoliflow-web.service
curl -s http://127.0.0.1:8000/health | jq .
```

Then record the installed versions again and repeat the helper block, both in
section 4, compare the unit files in `docs/deploy/hosted/` with the installed
ones, and read the release's CHANGELOG entry for anything an operator must
do.

**What a stop does to a reading in flight.** A stop lets a Reading Desk run
finish the file it is reading, starts no further file and writes the
readings of the files that were read. It waits up to 90 seconds for that, so
a stop can take about two minutes. A file that takes longer is lost, together
with the files of the same run that were already read: the log names the run
in one WARNING, and the user reads those documents again. Chat turns in
flight are cut off after 10 seconds. The monitor of section 11 alerts only
after two bad checks five minutes apart, so it normally stays quiet through
a stop. `readings_in_flight` on `/health` says whether a run is in flight
before you stop.

**What a stop does to agents at work** (ADR-0152). A stop ends every agent
that is running, and so does every upgrade. Nothing resumes it: the next start
records the job as interrupted, closes its proposal package and leaves a line
on its case; what the agent had done so far stays on record. Agents that were
waiting in the queue wait again after the start. The log says how many of
each there were: `Agents: runner started; 1 interrupted by the restart, 2 back
in the queue`. This release has no gesture that starts an agent, so both
numbers are 0.

The first upgrade to a release with this behaviour must install the web
unit again, because its stop timeout changed from 90 to 150 seconds — until
then systemd kills a long reading at 90 seconds. After the checkout, before
the start:

```bash
sudo install -m 0644 /opt/portfoliflow/docs/deploy/hosted/portfoliflow-web.service /etc/systemd/system/
sudo systemctl daemon-reload
```

**What a forgotten migration looks like.** The process logs one ERROR line
and ends with exit code 3:

```
… [ERROR   ] portfoliflow.web: Database schema is behind this release: the database is at <revision>, this release ships <head>. Stop the service, run `cd db && alembic upgrade head` from the installation directory, then start it again. portfoliflow-web does not run on a schema that is behind.
```

uvicorn adds its own `Application startup failed. Exiting.` The unit then
shows `failed` with `status=3` and stays there: `RestartPreventExitStatus=3`
keeps systemd from restarting a process that cannot start. Run the
migration and start the unit.

**Rolling back.** Check out the previous tag, run `pip install -e` and
`compileall` again, set `BUILD_SHA`, start. `pip install -e` does not
downgrade: the Python packages the newer release brought stay installed, and
the earlier `pip-freeze-<date>.txt` of section 4 names the versions that ran
before. If the newer release had
migrated the database, the older code now runs on a newer schema: it starts,
logs one WARNING and reports `"schema": "ahead"` and `"status": "degraded"`
on `/health` — and it may fail on tables that changed. The safe way back
across a migration is the dump taken before the upgrade, restored as in
section 10. The migrations ship downgrades (ADR-0034), but running one on a
hosted instance is not a supported operator procedure.

## 14. Adding a tenant

A tenant someone can sign in to and find a book in takes these steps, in
this order. Steps 2 and 5 happen outside this server's checkout: at the DNS
provider and in the server's Caddyfile.

1. **Choose the subdomain.** It becomes the host
   `<subdomain>.example.com`. Tenant subdomains share one namespace with
   every other host under the domain: the application reserves only
   `admin`, `www` and `api`, so do not choose a name that is, or may become,
   a real host (`mail`, `status`, `docs`, `app` and the like). Rules:
   `^[a-z][a-z0-9-]*$`, 3–63 characters.

2. **DNS.** With a wildcard record `*.example.com` there is nothing to do.
   Without one, add an `A` (and, if the server has IPv6, an `AAAA`) record
   for the new host and wait until it resolves:

   ```bash
   dig +short example-capital.example.com
   ```

3. **Create the tenant** with its owner. The password travels on standard
   input:

   ```bash
   read -rs TENANT_PW && printf '%s\n' "$TENANT_PW" | \
     sudo portfoliflow-admin portfoliflow create-tenant --name "Example Capital" \
          --subdomain example-capital --owner-email owner@example-capital.test --owner-password-stdin
   unset TENANT_PW
   ```

4. **Import its portfolio.** For a test account, that is the synthetic
   example portfolio the checkout ships:

   ```bash
   sudo portfoliflow-admin portfoliflow import-existing-portfolio \
        --subdomain example-capital \
        --workbook sample_data/PortfoliFLOW_example_portfolio.xlsx
   ```

   The command acts as the tenant's owner. A tenant with several owners
   needs `--owner-email`. The relative path resolves against the checkout,
   because the wrapper runs from it. The import of the full example workbook
   takes minutes. Exit codes: `2` for a refusal or a configuration problem,
   `3` for a workbook that cannot be imported (nothing of it is written),
   `1` for anything else. A second run recognises the workbook by its hash,
   imports it again and leaves the book as it was. That is also how to
   finish a run that broke off.

   To import another workbook, copy it under the data directory first and
   give its absolute path. The wrapper hides `/home` from the command
   (`ProtectHome=yes`):

   ```bash
   sudo install -m 0600 -o root -g root book.xlsx /var/lib/portfoliflow/book.xlsx
   ```

5. **Caddy.** Add `example-capital.example.com` to the host list of the
   Caddy site block, then:

   ```bash
   sudo caddy validate --config /etc/caddy/Caddyfile
   sudo systemctl reload caddy
   ```

   On the reload Caddy obtains the new host's certificate over HTTP-01
   (§2), which is why the name has to resolve first.

6. **Check the login.** Open `https://example-capital.example.com`, sign in
   as the owner, and see the imported positions.

7. **Hand the account over.** Pass the first password on a second channel,
   together with the first-steps text in the operator handbook (§3a). The
   owner stores the tenant's own OpenRouter key under Admin → Providers &
   Credentials; the instance has no shared key.

**Ending a test account.** Deactivate the tenant on the super-admin surface
(`admin.example.com`); its users can no longer sign in. Remove its host
from the Caddy site block and reload Caddy. The tenant's data stays in the
database and in the backups: there is no operation that deletes a tenant's
data.

## 15. Things to know

- **Database statement logging.** `create-platform-role` passes the role's
  password as a statement parameter. With Postgres's default settings
  parameters are not logged. If you ever set `log_statement = all` (or log
  parameters in another way), that password appears in the Postgres log —
  rotate it afterwards by running the command again with a new password.
- **Admin commands run as root**, inside a transient systemd unit with a
  read-only file system. They run as root and not as the web process's
  account so that the superuser credential is never in the environment of a
  process that account could inspect.
- **Not covered here:** automatic deployment, an application container, a
  Content-Security-Policy (the application sets none; Caddy adds the basic
  security headers only), on-demand TLS or a wildcard certificate, and
  server hardening beyond what is described (firewall, SSH, unattended
  upgrades).

## 16. Files

| File in `docs/deploy/hosted/` | Installed as |
|---|---|
| `portfoliflow-postgres.container` | `/etc/containers/systemd/` |
| `portfoliflow-web.service` | `/etc/systemd/system/` |
| `admin.env.example` | `/etc/portfoliflow/admin.env` (0600 root) |
| `env.example` | `/opt/portfoliflow/.env` (0640 root:portfoliflow) |
| `portfoliflow-admin` | `/usr/local/sbin/portfoliflow-admin` |
| `portfoliflow-backup.sh`, `.service`, `.timer` | `/usr/local/sbin/portfoliflow-backup`, `/etc/systemd/system/` |
| `portfoliflow-restore.sh` | `/usr/local/sbin/portfoliflow-restore` |
| `Caddyfile.example` | merged into the server's Caddyfile |
| `fail2ban-filter.conf`, `fail2ban-jail.conf` | `/etc/fail2ban/filter.d/portfoliflow-login.conf`, `/etc/fail2ban/jail.d/portfoliflow-login.conf` |
| `home/portfoliflow-monitor.sh`, `.service`, `.timer` | home machine, user units |
| `home/portfoliflow-backup-pull.sh`, `.service`, `.timer` | home machine, user units |
| `home/home.env.example` | `~/.config/portfoliflow/home.env` on the home machine |
