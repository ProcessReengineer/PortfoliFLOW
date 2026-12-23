#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (c) 2025-2026 Sönke Pinkernelle
#
# portfoliflow-monitor.sh — watch a hosted instance's /health from elsewhere.
#
# Runs on a machine that is NOT the server (the one that pulls the backups),
# from portfoliflow-monitor.timer. It reads the BODY of GET /health: the
# endpoint always answers 200, so the HTTP status says nothing; the instance
# is fine only when the body's "status" is "ok" and the built-in tick
# scheduler, where one runs, is alive and its last tick did not fail.
# "status" is the schema verdict taken at start and costs no query, so it
# stays "ok" when the database goes away later; the tick reads the database
# every interval and fails then.
#
# It alerts through ntfy on a change, not on every run:
#   * red   — after PF_MONITOR_FAILURES consecutive bad checks (default 2, so
#             one lost packet at home does not page anybody);
#   * green — once, when a check is good again after a red alert.
# The state between runs lives in one small file.
#
# Configuration (environment, e.g. from home.env through the unit):
#   PF_MONITOR_URL        the health URL, e.g. https://admin.example.com/health   (required)
#   PF_NTFY_URL           the ntfy topic URL, e.g. https://ntfy.sh/<topic>        (required)
#   PF_NTFY_TOKEN         ntfy access token, when the topic is protected          (optional)
#   PF_MONITOR_FAILURES   consecutive bad checks before the red alert             (2)
#   PF_MONITOR_TIMEOUT    seconds one check may take                              (20)
#   PF_MONITOR_STATE_DIR  where the state file lives   (~/.local/state/portfoliflow-monitor)
#
# Exit codes: 0 the check ran (whatever it found) and any alert was sent;
# 1 an alert could not be sent; 2 configuration error.

set -euo pipefail

URL="${PF_MONITOR_URL:-}"
NTFY_URL="${PF_NTFY_URL:-}"
NTFY_TOKEN="${PF_NTFY_TOKEN:-}"
THRESHOLD="${PF_MONITOR_FAILURES:-2}"
TIMEOUT="${PF_MONITOR_TIMEOUT:-20}"
STATE_DIR="${PF_MONITOR_STATE_DIR:-${XDG_STATE_HOME:-$HOME/.local/state}/portfoliflow-monitor}"

usage_error() { printf 'portfoliflow-monitor: ERROR: %s\n' "$*" >&2; exit 2; }

[[ -n "$URL" ]] || usage_error "PF_MONITOR_URL is not set"
[[ -n "$NTFY_URL" ]] || usage_error "PF_NTFY_URL is not set"
[[ "$THRESHOLD" =~ ^[1-9][0-9]*$ ]] || usage_error "PF_MONITOR_FAILURES must be a whole number of at least 1"
[[ "$TIMEOUT" =~ ^[1-9][0-9]*$ ]] || usage_error "PF_MONITOR_TIMEOUT must be a whole number of at least 1"
command -v curl >/dev/null 2>&1 || usage_error "curl is not installed"
command -v jq >/dev/null 2>&1 || usage_error "jq is not installed"

mkdir -p "$STATE_DIR"
STATE_FILE="$STATE_DIR/state"

notify() {
    # notify <title> <priority> <tags> <message>
    local -a auth=()
    [[ -n "$NTFY_TOKEN" ]] && auth=(-H "Authorization: Bearer $NTFY_TOKEN")
    curl -fsS --max-time 20 -o /dev/null \
        -H "Title: $1" -H "Priority: $2" -H "Tags: $3" "${auth[@]}" \
        -d "$4" "$NTFY_URL"
}

# --- the check -----------------------------------------------------------------

verdict="bad"
reason=""
if body="$(curl -fsS --max-time "$TIMEOUT" "$URL" 2>&1)"; then
    status="$(jq -r '.status // "missing"' <<<"$body" 2>/dev/null || echo "unreadable")"
    if [[ "$status" == "ok" ]]; then
        tick_mode="$(jq -r '.tick_scheduler.mode // "external"' <<<"$body" 2>/dev/null || echo "external")"
        tick_alive="$(jq -r '.tick_scheduler.alive | tostring' <<<"$body" 2>/dev/null || echo "null")"
        tick_failures="$(jq -r '.tick_scheduler.consecutive_failures // 0' <<<"$body" 2>/dev/null || echo 0)"
        if [[ "$tick_mode" == "internal" && "$tick_alive" == "false" ]]; then
            reason="status is \"ok\", but the tick scheduler has stopped"
        elif [[ "$tick_mode" == "internal" && "$tick_failures" =~ ^[1-9][0-9]*$ ]]; then
            reason="status is \"ok\", but the last $tick_failures tick(s) failed (is the database reachable?)"
        else
            verdict="ok"
        fi
    else
        schema="$(jq -r '.schema // "?"' <<<"$body" 2>/dev/null || echo "?")"
        reason="status is \"$status\" (schema: $schema)"
    fi
else
    reason="no answer: ${body:0:200}"
fi

# --- state: "<failures> <alerted>" ---------------------------------------------

failures=0
alerted=0
if [[ -r "$STATE_FILE" ]]; then
    read -r failures alerted <"$STATE_FILE" || true
    [[ "$failures" =~ ^[0-9]+$ ]] || failures=0
    [[ "$alerted" =~ ^[01]$ ]] || alerted=0
fi

rc=0
if [[ "$verdict" == "ok" ]]; then
    if [[ "$alerted" -eq 1 ]]; then
        if notify "PortfoliFLOW is back" default white_check_mark "$URL reports status ok again, and its ticks run."; then
            alerted=0
        else
            rc=1
        fi
    fi
    failures=0
    printf 'portfoliflow-monitor: ok\n'
else
    failures=$((failures + 1))
    printf 'portfoliflow-monitor: bad (%s in a row): %s\n' "$failures" "$reason"
    if [[ "$alerted" -eq 0 && "$failures" -ge "$THRESHOLD" ]]; then
        if notify "PortfoliFLOW is not ok" high warning "$URL: $reason"; then
            alerted=1
        else
            rc=1
        fi
    fi
fi

printf '%s %s\n' "$failures" "$alerted" >"$STATE_FILE"
exit "$rc"
