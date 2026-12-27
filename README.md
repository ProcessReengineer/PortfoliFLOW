# PortfoliFLOW

AI-native platform for institutional portfolio management — built for allocators such as pension funds, family offices, endowments, asset managers and fund-of-funds boutiques. Private-markets and fund-of-funds structures are first-class; the platform is not limited to them.

**What it does, how it looks and who it is for is explained on the homepage: [portfoliflow.com](https://portfoliflow.com).** This README covers only what you need to get a local instance running.

---

## Requirements

- **Python 3.11 or newer**
- **Podman or Docker**, plus a **Compose provider** — runs the PostgreSQL 16 container; no host-side Postgres install needed. Podman ships no Compose implementation of its own, so install `podman-compose` or the Docker Compose plugin alongside it. On **macOS** Podman additionally runs inside a virtual machine: run `podman machine init && podman machine start` once before the first `compose up`
- **Linux or macOS** as the reference platforms (Windows works via WSL2; the helper scripts are Bash)
- A **virtual environment** (strongly recommended)

---

## Installation

There are three ways in. They are the same procedure at three levels of detail; pick the one that matches how much you want to see.

### Option A — one line

```bash
bash -c "$(curl -fsSL https://portfoliflow.com/install.sh)"
```

The installer checks the prerequisites, clones the current release into `./PortfoliFLOW`, creates a virtual environment, writes a `.env` with freshly generated secrets, starts the PostgreSQL container, applies the schema, creates the first tenant and owner (you are asked for an e-mail and a password), and ends with a verified status report and the URL to open. Arguments go after `--`:

```bash
bash -c "$(curl -fsSL https://portfoliflow.com/install.sh)" -- --dir ~/portfoliflow --no-ai
```

Useful flags: `--dir <path>` (where to install), `--engine podman|docker` (force one), `--db-port <n>` (when 5432 is taken), `--no-ai` (skip the AI questions), `--non-interactive` (for scripts; takes the owner credentials from `PORTFOLIFLOW_OWNER_EMAIL` and `PORTFOLIFLOW_OWNER_PASSWORD`). The installer never uses `sudo`, never installs system packages and never writes outside the target directory; if something is missing it prints the exact install command for your package manager and stops. Afterwards, `scripts/install.sh --doctor` re-checks an installation without changing it — attach its output to any support issue.

### Option B — download, inspect, verify, run

Same script, same result, but you read it first and check it against the release:

```bash
curl -fsSLO https://portfoliflow.com/install.sh
shasum -a 256 install.sh          # compare with install.sh.sha256 on the Releases page
less install.sh
bash install.sh
```

`install.sh` is one self-contained file; what it does in which order is its header comment. Every release publishes `install.sh.sha256` as an asset on the [Releases page](https://github.com/ProcessReengineer/PortfoliFLOW/releases).

### Option C — by hand

Every block below is paste-able as a whole; run them from a shell in the order shown.

#### 1. Get the code

The `stable` branch always points at the most recent release:

```bash
git clone --branch stable --depth 1 https://github.com/ProcessReengineer/PortfoliFLOW.git
cd PortfoliFLOW
```

Because `stable` is a branch, updating an existing checkout is `git pull` in place, followed — with the virtual environment active and the server stopped — by `pip install -e .` and `alembic -c db/alembic.ini upgrade head`; the release's entry in [`CHANGELOG.md`](CHANGELOG.md) says whether anything else is due. Source archives for every release are on the [Releases page](https://github.com/ProcessReengineer/PortfoliFLOW/releases) if you prefer not to clone.

`main` is the development branch: it moves between releases and is not guaranteed to be in a working state. Clone it only if you intend to follow development.

#### 2. Install PortfoliFLOW

```bash
python -m venv .venv
source .venv/bin/activate            # Windows (WSL2 recommended): .venv\Scripts\activate
pip install --upgrade pip
pip install -e .
```

This installs everything the platform needs at runtime — FastAPI/Uvicorn, SQLAlchemy + asyncpg, Alembic, pandas/SciPy, Plotly, the `portfoliflow` operator CLI and the `portfoliflow-web` server. Add `".[dev]"` for the test and lint tooling, `".[bot]"` for the optional Telegram bot.

PortfoliFLOW runs from this source checkout; there is no wheel or PyPI package. The editable install keeps the code in place, and the runtime files beside it — `config/` and the system prompts in `prompts/` — are read from the checkout.

#### 3. Configure

```bash
cp .env.example .env
```

Open `.env` and set at least:

| Key | What to put there |
|---|---|
| `POSTGRES_PASSWORD` | A password for the Postgres superuser (consumed by the container) |
| `DATABASE_URL_SUPERUSER` | The same password inside the URL (used by migrations, bootstrap and the CLI; the web process uses it only while `DATABASE_URL_PLATFORM` is unset — see `.env.example`) |
| `APP_DB_PASSWORD` and `DATABASE_URL` | Leave both as shipped for a local install, or set a password in `APP_DB_PASSWORD` and put the same one into `DATABASE_URL` — the container creates the app role with it on first start |
| `POSTGRES_PORT` | Only if 5432 is taken on your machine; then change the port in both `DATABASE_URL*` too |
| `OWNER_EMAIL` | Login e-mail of the first tenant owner |
| `CREDENTIAL_VAULT_MASTER_KEY` | Recommended — generate one with `portfoliflow vault-generate-key`; without it, provider keys cannot be stored in the Admin UI (only via `.env`) |

Everything else has working defaults. AI-related keys are covered under [Enabling the AI functions](#enabling-the-ai-functions) below. (Options A and B do all of this for you and generate the three secrets.)

#### 4. Set up PostgreSQL and initialise the database

**One command** (starts the container, waits for it, applies all migrations, creates the first tenant and owner user):

```bash
./scripts/db-init.sh
```

You are prompted once for the owner password. Non-interactive: `./scripts/db-init.sh --password "…"`, or `--password-stdin` to pipe it in. The script uses Podman when it is installed and Docker otherwise; Docker users can force the choice with `./scripts/db-init.sh --engine docker`.

**Or step by step** — the same sequence, engine-neutral:

```bash
podman compose up -d                                   # or: docker compose up -d
until podman exec portfoliflow-postgres pg_isready -U postgres >/dev/null 2>&1; do sleep 1; done
alembic -c db/alembic.ini upgrade head
read -rsp "Owner password: " OWNER_PASSWORD && echo
echo -n "$OWNER_PASSWORD" | portfoliflow bootstrap --password-stdin
```

The container binds to `127.0.0.1:5432` only (or `POSTGRES_PORT`), keeps its data in the named volume `portfoliflow_postgres_data`, and on **first start** creates the unprivileged `portfoliflow_app` role the application connects with. `upgrade head` brings any database — fresh or existing — to the current schema.

### Run

```bash
portfoliflow-web                     # or, without activating the venv: .venv/bin/portfoliflow-web
```

Tenants are resolved by subdomain, so open the primary tenant at

```
http://minathena-capital.localhost:8000
```

Most browsers resolve `*.localhost` to loopback on their own; if yours does not, add `127.0.0.1 minathena-capital.localhost admin.localhost` to `/etc/hosts`, or set `LOCAL_DEV_TENANT_SUBDOMAIN=minathena-capital` in `.env` and use `http://localhost:8000`. Sign in with the owner e-mail and the password you gave during installation.

Verify the install without a browser:

```bash
portfoliflow status              # schema head, tenant/user state, AI configuration
scripts/install.sh --doctor      # prerequisites + the same status, changes nothing
```

`status` reports the AI section as not configured until a key is set; that is informational, not an error.

### Resetting

```bash
portfoliflow reset-dev --confirm         # truncate all domain tables, re-bootstrap; schema and volume kept
podman compose down -v && ./scripts/db-init.sh   # full from-scratch reset (drops the volume)
```

The role-creation init script runs only on the container's first start, so a truly clean slate needs the volume dropped, not just the container stopped. An installation made with the installer can be re-configured with `scripts/install.sh --force` after the volume has been dropped; it backs up the old `.env` first.

---

## Enabling the AI functions

Shirley (the chat assistant), Irene (the Watch Desk monitoring engine) and the Reading Desk all speak the OpenAI-compatible chat-completions API. To use them you need **one** of the following:

- **An API key from [OpenRouter](https://openrouter.ai)** — the default. Gives you access to models from Anthropic, OpenAI, Google, Mistral and others behind one key.
- **An API key from any other OpenAI-compatible provider** — point `OPENROUTER_BASE_URL` at that provider's endpoint.
- **A local model** — run Ollama, LM Studio, vLLM or a similar OpenAI-compatible server and point `OPENROUTER_BASE_URL` at it (e.g. `http://localhost:11434/v1`); the key can then be any non-empty string. No data leaves your machine.

Set the application-wide default in `.env`:

```env
OPENROUTER_BASE_URL=https://openrouter.ai/api/v1
OPENROUTER_API_KEY=sk-or-...
SHIRLEY_MODEL=                                # empty: the built-in default — or any model id your endpoint serves
```

With OpenRouter the key is enough. An empty `SHIRLEY_MODEL` means the built-in default, the alias `~anthropic/claude-sonnet-latest`, which OpenRouter resolves to the newest Claude Sonnet (ADR-0145); the model behind it changes without a release, so name a model if you want a fixed one. The alias exists on OpenRouter's default endpoint only: with another provider, a local server or a regional OpenRouter endpoint such as `https://eu.openrouter.ai/api/v1`, set `SHIRLEY_MODEL` to a model that endpoint serves.

`SHIRLEY_MODEL` is the default for every AI function; `IRENE_MODEL`, `SCRAPER_MODEL` and `RESEARCH_MODEL` override it for Irene, the Reading Desk and Shirley's web research tool, and each falls back to `SHIRLEY_MODEL` when left empty (see `.env.example`).

Then restart. Alternatively — and preferably in a multi-user setup — store keys per tenant or per user under **Admin → Providers & Credentials** in the running application; those apply on the next chat turn without a restart and are encrypted at rest (this is what `CREDENTIAL_VAULT_MASTER_KEY` is for). Without any key the server starts normally; only the AI surfaces answer with a pointer back to configuration.

Two notes: the Reading Desk needs a PDF-capable model (Anthropic models are the shipped default); voice input/output for Shirley needs its own speech provider — ElevenLabs, OpenAI, or any OpenAI-wire server such as a local engine — because OpenRouter does not proxy audio.

---

## Optional components

- **Telegram bot** — `pip install -e ".[bot]"`, set `TELEGRAM_BOT_ENABLED=true`, then store each tenant's BotFather token under Admin → Providers & Credentials. See `docs/deploy/telegram-multi-bot.md`.
- **Live market data** — Yahoo works out of the box; an optional OpenFIGI key raises the identifier-resolution rate limit. Bloomberg Desktop API is fixture-validated and gated behind a local Terminal.
- **Scheduled ticks** — Irene's heartbeat and market-data refresh run inside the web process by default; systemd units for driving them externally are in `docs/deploy/`.

---

## Documentation

- **`docs/operator-handbook.md`** — tenant and user provisioning, credential vault custody, reaching tenants locally, troubleshooting.
- **`docs/deploy/hosted-deployment.md`** — running an instance for other people on a server: Postgres, the web unit, Caddy, backups, monitoring, upgrades, adding a tenant.
- **`docs/architecture.md`** — layering, the Section model, data flow, domain schema.
- **`docs/glossary.md`** — the canonical project terms.
- **`docs/testing.md`** — how the test suite is organised and run.
- **`AGENTS.md`** — the rules for coding agents working on this repository.
- **`docs/adr/`** — Architecture Decision Records, with a thematic index in `docs/adr/README.md`.
- **`docs/roadmap.md`** — the steering document.
- **`CONTRIBUTING.md`** — how to contribute; a signed CLA is required before the first merge.
- **`SECURITY.md`** — how to report a vulnerability.
- **`CHANGELOG.md`** — what changed in each release.

Running the tests: see `docs/testing.md`.

## Version history

See [`CHANGELOG.md`](CHANGELOG.md).

---

## License & Trademarks

PortfoliFLOW is free software, licensed under the **GNU Affero General Public License, version 3** (AGPL-3.0-only) — see [`LICENSE`](LICENSE). If you run a modified version as a network service, the AGPLv3 requires you to offer its users the corresponding source (§13); a hosted instance does this via the "Source code" link in the application footer.

A **commercial license** — relieving the AGPLv3 obligations for partner integrations and proprietary deployments — is available; contact ProcessReengineer@happycomputercollective.org or see [portfoliflow.com](https://portfoliflow.com).

**PortfoliFLOW™** and **Happy Computer Collective™** are trademarks of Sönke Pinkernelle. Trademark rights are not granted by the code license — see [`TRADEMARKS.md`](TRADEMARKS.md).
