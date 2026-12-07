#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (c) 2025-2026 Sönke Pinkernelle
#
# portfoliflow-restore.sh — restore a decrypted dump into a NEW database.
#
#   portfoliflow-restore.sh <dump-file> <target-database>
#
# The dump is a decrypted pg_dump custom-format file (decrypt first:
# `age -d -i <key-file> -o <dump-file> <file>.dump.age`). The target database
# must not exist: this script never writes into an existing database, so it
# cannot damage the live one. Making a restored database the live one is a
# deliberate, separate step — see docs/deploy/hosted-deployment.md,
# "Backup and restore".
#
# A dump holds no roles. Its grants and row-security policies name
# portfoliflow_app, so the script creates portfoliflow_app and
# portfoliflow_platform as NOLOGIN stubs when the cluster lacks them, and
# says so. On the server both exist already.
#
# Configuration (environment):
#   PF_RESTORE_ENGINE     container engine               (podman)
#   PF_RESTORE_CONTAINER  Postgres container name        (portfoliflow-postgres)
#   PF_RESTORE_DB_USER    superuser inside the container (postgres)
#
# Exit codes: 0 success; 1 a step failed; 2 configuration or usage error.

set -euo pipefail

ENGINE="${PF_RESTORE_ENGINE:-podman}"
CONTAINER="${PF_RESTORE_CONTAINER:-portfoliflow-postgres}"
DB_USER="${PF_RESTORE_DB_USER:-postgres}"

log() { printf 'portfoliflow-restore: %s\n' "$*"; }
fail() { printf 'portfoliflow-restore: ERROR: %s\n' "$*" >&2; exit 1; }
usage_error() { printf 'portfoliflow-restore: ERROR: %s\n' "$*" >&2; exit 2; }

[[ $# -eq 2 ]] || usage_error "usage: portfoliflow-restore.sh <dump-file> <target-database>"
DUMP="$1"
TARGET="$2"

name_re='^[a-z_][a-z0-9_]*$'
[[ "$TARGET" =~ $name_re ]] || usage_error "the target database is not a plain identifier: $TARGET"
[[ "$DB_USER" =~ $name_re ]] || usage_error "PF_RESTORE_DB_USER is not a plain identifier: $DB_USER"
[[ -r "$DUMP" && -s "$DUMP" ]] || usage_error "dump file is missing, unreadable or empty: $DUMP"
command -v "$ENGINE" >/dev/null 2>&1 || usage_error "container engine not found: $ENGINE"

sql() {
    # sql <database> <statement> — prints one value; a failing statement fails.
    "$ENGINE" exec "$CONTAINER" psql -X -A -t -q -v ON_ERROR_STOP=1 \
        -U "$DB_USER" -d "$1" -c "SET client_min_messages = warning" -c "$2"
}

exists="$(sql postgres "SELECT count(*) FROM pg_database WHERE datname = '$TARGET'")" \
    || fail "could not reach Postgres in container $CONTAINER"
[[ "$exists" == "0" ]] \
    || usage_error "database $TARGET already exists; this script only restores into a new one"

for role in portfoliflow_app portfoliflow_platform; do
    present="$(sql postgres "SELECT count(*) FROM pg_roles WHERE rolname = '$role'")" \
        || fail "could not look up role $role"
    if [[ "$present" == "0" ]]; then
        sql postgres "CREATE ROLE $role NOLOGIN" >/dev/null || fail "could not create the stub role $role"
        log "created role $role as a NOLOGIN stub (the dump's grants and policies name it)"
    fi
done

log "restoring $DUMP into new database $TARGET"
sql postgres "CREATE DATABASE $TARGET" >/dev/null || fail "could not create $TARGET"
if ! "$ENGINE" exec -i "$CONTAINER" pg_restore -U "$DB_USER" -d "$TARGET" --exit-on-error <"$DUMP"; then
    sql postgres "DROP DATABASE IF EXISTS $TARGET" >/dev/null 2>&1 || true
    fail "pg_restore failed; $TARGET was dropped again"
fi

tables="$(sql "$TARGET" "SELECT count(*) FROM information_schema.tables WHERE table_schema = 'public' AND table_type = 'BASE TABLE'")" \
    || fail "could not count tables in $TARGET"
revision="$(sql "$TARGET" "SELECT coalesce((SELECT (xpath('/row/v/text()', query_to_xml('SELECT version_num AS v FROM alembic_version LIMIT 1', false, true, '')))[1]::text WHERE to_regclass('public.alembic_version') IS NOT NULL), 'none')")" \
    || fail "could not read the Alembic revision of $TARGET"

log "ok: $TARGET holds $tables tables at Alembic revision $revision"
log "drop it again with: $ENGINE exec $CONTAINER psql -U $DB_USER -d postgres -c 'DROP DATABASE $TARGET'"
