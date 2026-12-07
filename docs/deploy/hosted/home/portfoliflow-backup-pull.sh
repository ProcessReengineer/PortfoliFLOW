#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (c) 2025-2026 Sönke Pinkernelle
#
# portfoliflow-backup-pull.sh — fetch the encrypted dumps from the server.
#
# Runs on the machine that keeps the off-site copies (and the age private
# key), from portfoliflow-backup-pull.timer. It pulls over SSH through an
# account that can do nothing but read the backup directory (rrsync -ro on
# the server, see docs/deploy/hosted-deployment.md), then checks that the
# newest dump is recent. The server deletes old dumps on its own schedule;
# this script never deletes on the server and keeps its own, longer history.
#
# It alerts through ntfy when the pull fails or the newest dump is older
# than PF_PULL_MAX_AGE_HOURS — a backup that silently stopped is the failure
# this check exists for. A good run says nothing.
#
# Configuration (environment, e.g. from home.env through the unit):
#   PF_PULL_SOURCE         rsync source, e.g. pfbackup@server.example.com:   (required)
#                          (with rrsync the remote path is relative to the
#                          directory the key is locked to; "host:" is its root)
#   PF_PULL_DEST           local directory for the dumps      (~/backups/portfoliflow)
#   PF_PULL_SSH            the ssh command rsync uses         (ssh -o BatchMode=yes)
#   PF_PULL_MAX_AGE_HOURS  alert when the newest dump is older (36)
#   PF_PULL_KEEP           dumps to keep locally              (60)
#   PF_NTFY_URL            the ntfy topic URL                 (required)
#   PF_NTFY_TOKEN          ntfy access token                  (optional)
#
# Exit codes: 0 pulled and fresh; 1 the pull failed or the newest dump is
# stale (an alert was attempted); 2 configuration error.

set -euo pipefail
umask 077

SOURCE="${PF_PULL_SOURCE:-}"
DEST="${PF_PULL_DEST:-$HOME/backups/portfoliflow}"
SSH_CMD="${PF_PULL_SSH:-ssh -o BatchMode=yes}"
MAX_AGE_HOURS="${PF_PULL_MAX_AGE_HOURS:-36}"
KEEP="${PF_PULL_KEEP:-60}"
NTFY_URL="${PF_NTFY_URL:-}"
NTFY_TOKEN="${PF_NTFY_TOKEN:-}"

usage_error() { printf 'portfoliflow-backup-pull: ERROR: %s\n' "$*" >&2; exit 2; }

[[ -n "$SOURCE" ]] || usage_error "PF_PULL_SOURCE is not set"
[[ -n "$NTFY_URL" ]] || usage_error "PF_NTFY_URL is not set"
[[ "$MAX_AGE_HOURS" =~ ^[1-9][0-9]*$ ]] || usage_error "PF_PULL_MAX_AGE_HOURS must be a whole number of at least 1"
[[ "$KEEP" =~ ^[1-9][0-9]*$ ]] || usage_error "PF_PULL_KEEP must be a whole number of at least 1"
[[ "$DEST" == /?* ]] || usage_error "PF_PULL_DEST must be an absolute path: $DEST"
command -v rsync >/dev/null 2>&1 || usage_error "rsync is not installed"
command -v curl >/dev/null 2>&1 || usage_error "curl is not installed"

mkdir -p "$DEST"

alert() {
    # alert <message> — best effort; the exit code of the run tells the rest.
    local -a auth=()
    [[ -n "$NTFY_TOKEN" ]] && auth=(-H "Authorization: Bearer $NTFY_TOKEN")
    printf 'portfoliflow-backup-pull: ALERT: %s\n' "$1" >&2
    curl -fsS --max-time 20 -o /dev/null \
        -H "Title: PortfoliFLOW backup" -H "Priority: high" -H "Tags: warning" "${auth[@]}" \
        -d "$1" "$NTFY_URL" || printf 'portfoliflow-backup-pull: the alert could not be sent\n' >&2
}

# --- pull: encrypted dumps only, nothing hidden, nothing deleted ------------------

if ! rsync -rt -e "$SSH_CMD" \
    --include 'portfoliflow-*.dump.age' --exclude '*' \
    "$SOURCE" "$DEST/"; then
    alert "The backup pull from $SOURCE failed."
    exit 1
fi

# --- freshness: the names carry a UTC timestamp -----------------------------------

mapfile -t dumps < <(find "$DEST" -maxdepth 1 -type f -name 'portfoliflow-*.dump.age' -printf '%f\n' | sort)
if (( ${#dumps[@]} == 0 )); then
    alert "The backup pull from $SOURCE succeeded but there is no dump at all."
    exit 1
fi

newest="${dumps[-1]}"
stamp="${newest#portfoliflow-}"
stamp="${stamp%.dump.age}"
if [[ ! "$stamp" =~ ^([0-9]{4})([0-9]{2})([0-9]{2})T([0-9]{2})([0-9]{2})([0-9]{2})Z$ ]]; then
    alert "The newest dump has a name without a timestamp: $newest"
    exit 1
fi
taken="$(date -u -d "${BASH_REMATCH[1]}-${BASH_REMATCH[2]}-${BASH_REMATCH[3]} ${BASH_REMATCH[4]}:${BASH_REMATCH[5]}:${BASH_REMATCH[6]}" +%s)"
age_hours=$(( ( $(date -u +%s) - taken ) / 3600 ))
if (( age_hours >= MAX_AGE_HOURS )); then
    alert "The newest dump ($newest) is $age_hours hours old; the limit is $MAX_AGE_HOURS."
    exit 1
fi

# --- local retention ---------------------------------------------------------------

removed=0
excess=$(( ${#dumps[@]} - KEEP ))
if (( excess > 0 )); then
    for old in "${dumps[@]:0:excess}"; do
        find "$DEST" -maxdepth 1 -type f -name "$old" -delete
        removed=$((removed + 1))
    done
fi

printf 'portfoliflow-backup-pull: ok: newest %s (%s h old), %s dump(s) kept, %s removed\n' \
    "$newest" "$age_hours" "$(( ${#dumps[@]} - removed ))" "$removed"
