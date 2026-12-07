#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (c) 2025-2026 Sönke Pinkernelle
#
# portfoliflow-backup.sh — one encrypted database dump of a hosted instance.
#
# Runs as root on the server, from portfoliflow-backup.timer. In order:
#
#   1. pg_dump (custom format) through the Postgres container;
#   2. a restore check: the dump is restored into a scratch database in the
#      same cluster and compared with the source (number of tables, Alembic
#      revision); the scratch database is dropped again;
#   3. only then: encryption with age to the recipients file (public keys
#      only — the server cannot decrypt its own backups);
#   4. retention: the newest PF_BACKUP_KEEP encrypted dumps stay, older ones
#      are deleted.
#
# A dump that does not restore is never encrypted, never published and never
# counted by the retention: the run fails and the previous dumps stay.
# The plain dump exists only in the work directory (root-only) and is
# removed when the script ends, however it ends.
#
# What a dump does NOT contain: the database roles and their passwords
# (cluster-level), the root-only environment file, and the credential-vault
# master key. See docs/deploy/hosted-deployment.md, "Backup and restore".
#
# Configuration (environment; the defaults fit the guide):
#   PF_BACKUP_ENGINE            container engine               (podman)
#   PF_BACKUP_CONTAINER         Postgres container name        (portfoliflow-postgres)
#   PF_BACKUP_DATABASE          database to dump               (portfoliflow)
#   PF_BACKUP_DB_USER           superuser inside the container (postgres)
#   PF_BACKUP_SCRATCH_DATABASE  restore-check database         (portfoliflow_restore_check)
#   PF_BACKUP_DIR               published encrypted dumps      (/var/backups/portfoliflow)
#   PF_BACKUP_WORK_DIR          root-only work directory       (/var/lib/portfoliflow-backup)
#   PF_BACKUP_RECIPIENTS        age recipients file            (/etc/portfoliflow/backup-recipients.txt)
#   PF_BACKUP_KEEP              encrypted dumps to keep        (14)
#
# Exit codes: 0 success; 1 a step failed; 2 configuration or usage error.

set -euo pipefail
umask 077

ENGINE="${PF_BACKUP_ENGINE:-podman}"
CONTAINER="${PF_BACKUP_CONTAINER:-portfoliflow-postgres}"
DB_NAME="${PF_BACKUP_DATABASE:-portfoliflow}"
DB_USER="${PF_BACKUP_DB_USER:-postgres}"
SCRATCH_DB="${PF_BACKUP_SCRATCH_DATABASE:-portfoliflow_restore_check}"
BACKUP_DIR="${PF_BACKUP_DIR:-/var/backups/portfoliflow}"
WORK_DIR="${PF_BACKUP_WORK_DIR:-/var/lib/portfoliflow-backup}"
RECIPIENTS="${PF_BACKUP_RECIPIENTS:-/etc/portfoliflow/backup-recipients.txt}"
KEEP="${PF_BACKUP_KEEP:-14}"

log() { printf 'portfoliflow-backup: %s\n' "$*"; }
fail() { printf 'portfoliflow-backup: ERROR: %s\n' "$*" >&2; exit 1; }
usage_error() { printf 'portfoliflow-backup: ERROR: %s\n' "$*" >&2; exit 2; }

# --- configuration checks ----------------------------------------------------

name_re='^[a-z_][a-z0-9_]*$'
[[ "$DB_NAME" =~ $name_re ]] || usage_error "PF_BACKUP_DATABASE is not a plain identifier: $DB_NAME"
[[ "$SCRATCH_DB" =~ $name_re ]] || usage_error "PF_BACKUP_SCRATCH_DATABASE is not a plain identifier: $SCRATCH_DB"
[[ "$DB_USER" =~ $name_re ]] || usage_error "PF_BACKUP_DB_USER is not a plain identifier: $DB_USER"
[[ "$SCRATCH_DB" != "$DB_NAME" ]] || usage_error "the scratch database must not be the database that is dumped"
[[ "$KEEP" =~ ^[1-9][0-9]*$ ]] || usage_error "PF_BACKUP_KEEP must be a whole number of at least 1: $KEEP"
[[ "$BACKUP_DIR" == /?* ]] || usage_error "PF_BACKUP_DIR must be an absolute path: $BACKUP_DIR"
[[ "$WORK_DIR" == /?* ]] || usage_error "PF_BACKUP_WORK_DIR must be an absolute path: $WORK_DIR"
command -v "$ENGINE" >/dev/null 2>&1 || usage_error "container engine not found: $ENGINE"
command -v age >/dev/null 2>&1 || usage_error "age is not installed"
[[ -r "$RECIPIENTS" ]] || usage_error "age recipients file is not readable: $RECIPIENTS"
[[ -d "$BACKUP_DIR" ]] || usage_error "backup directory does not exist: $BACKUP_DIR"

mkdir -p "$WORK_DIR"
chmod 700 "$WORK_DIR"

# One run at a time.
exec 9>"$WORK_DIR/lock"
flock -n 9 || fail "another backup run holds the lock"

# A killed run may have left a plain dump behind; nothing in the work
# directory is worth keeping.
find "$WORK_DIR" -mindepth 1 -maxdepth 1 -type d -name 'run.*' -exec rm -r {} +
RUN_DIR="$(mktemp -d "$WORK_DIR/run.XXXXXX")"
DUMP="$RUN_DIR/dump"
SCRATCH_CREATED=0

sql() {
    # sql <database> <statement> — prints one value; a failing statement fails.
    "$ENGINE" exec "$CONTAINER" psql -X -A -t -q -v ON_ERROR_STOP=1 \
        -U "$DB_USER" -d "$1" -c "SET client_min_messages = warning" -c "$2"
}

cleanup() {
    local status=$?
    find "$WORK_DIR" -mindepth 1 -maxdepth 1 -type d -name 'run.*' -exec rm -r {} + 2>/dev/null || true
    if [[ "$SCRATCH_CREATED" -eq 1 ]]; then
        sql postgres "DROP DATABASE IF EXISTS $SCRATCH_DB" >/dev/null 2>&1 || true
    fi
    find "$BACKUP_DIR" -maxdepth 1 -type f -name '.incoming-*' -delete 2>/dev/null || true
    exit "$status"
}
trap cleanup EXIT

TABLE_COUNT_SQL="SELECT count(*) FROM information_schema.tables WHERE table_schema = 'public' AND table_type = 'BASE TABLE'"
# The Alembic revision, or 'none' when the table does not exist. query_to_xml
# keeps the statement valid on a database without the table.
REVISION_SQL="SELECT coalesce((SELECT (xpath('/row/v/text()', query_to_xml('SELECT version_num AS v FROM alembic_version LIMIT 1', false, true, '')))[1]::text WHERE to_regclass('public.alembic_version') IS NOT NULL), 'none')"

# --- 1. dump -------------------------------------------------------------------

log "dumping $DB_NAME from container $CONTAINER"
"$ENGINE" exec "$CONTAINER" pg_dump -U "$DB_USER" -d "$DB_NAME" --format=custom >"$DUMP" \
    || fail "pg_dump failed"
[[ -s "$DUMP" ]] || fail "pg_dump produced an empty file"

# --- 2. restore check, before anything is encrypted ------------------------------

log "restore check into $SCRATCH_DB"
sql postgres "DROP DATABASE IF EXISTS $SCRATCH_DB" >/dev/null || fail "could not drop a stale $SCRATCH_DB"
sql postgres "CREATE DATABASE $SCRATCH_DB" >/dev/null || fail "could not create $SCRATCH_DB"
SCRATCH_CREATED=1
"$ENGINE" exec -i "$CONTAINER" pg_restore -U "$DB_USER" -d "$SCRATCH_DB" --exit-on-error <"$DUMP" \
    || fail "the dump does not restore — nothing was encrypted or published"

source_tables="$(sql "$DB_NAME" "$TABLE_COUNT_SQL")" || fail "could not count tables in $DB_NAME"
scratch_tables="$(sql "$SCRATCH_DB" "$TABLE_COUNT_SQL")" || fail "could not count tables in $SCRATCH_DB"
source_revision="$(sql "$DB_NAME" "$REVISION_SQL")" || fail "could not read the revision of $DB_NAME"
scratch_revision="$(sql "$SCRATCH_DB" "$REVISION_SQL")" || fail "could not read the revision of $SCRATCH_DB"

[[ "$scratch_tables" =~ ^[0-9]+$ && "$scratch_tables" -gt 0 ]] \
    || fail "the restored database has no tables"
[[ "$scratch_tables" == "$source_tables" ]] \
    || fail "table count differs: source $source_tables, restored $scratch_tables"
[[ "$scratch_revision" == "$source_revision" ]] \
    || fail "Alembic revision differs: source $source_revision, restored $scratch_revision"

sql postgres "DROP DATABASE IF EXISTS $SCRATCH_DB" >/dev/null || fail "could not drop $SCRATCH_DB"
SCRATCH_CREATED=0

# --- 3. encrypt and publish ------------------------------------------------------

stamp="$(date -u +%Y%m%dT%H%M%SZ)"
final_name="portfoliflow-$stamp.dump.age"
incoming="$BACKUP_DIR/.incoming-$final_name"
age -R "$RECIPIENTS" -o "$incoming" "$DUMP" || fail "age encryption failed"
[[ -s "$incoming" ]] || fail "age produced an empty file"
chmod 640 "$incoming"
mv "$incoming" "$BACKUP_DIR/$final_name"
size="$(stat -c %s "$BACKUP_DIR/$final_name")"

# --- 4. retention ----------------------------------------------------------------

# The names carry a UTC timestamp, so a plain sort is chronological.
mapfile -t dumps < <(find "$BACKUP_DIR" -maxdepth 1 -type f -name 'portfoliflow-*.dump.age' -printf '%f\n' | sort)
removed=0
excess=$(( ${#dumps[@]} - KEEP ))
if (( excess > 0 )); then
    for old in "${dumps[@]:0:excess}"; do
        find "$BACKUP_DIR" -maxdepth 1 -type f -name "$old" -delete
        removed=$((removed + 1))
    done
fi

log "ok: $final_name ($size bytes, $scratch_tables tables, revision $scratch_revision); removed $removed old dump(s), keeping at most $KEEP"
