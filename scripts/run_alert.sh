#!/usr/bin/env bash
# Run-health alert: posts to Discord when this workflow STARTS failing, and once more
# when it RECOVERS. Quiet in between, so a fault that fails every run (on the 15-minute
# risk sweep that would be ~30 runs a day) produces one message, not a flood that gets
# the channel muted along with the trade alerts.
#
# Run by the last step of trade.yml and risk.yml, which executes whether or not the
# earlier steps passed. Uses only bash, jq, gh and curl (all on the GitHub runner), so
# it still works when the thing that broke is Python or the dependency install.
# It must never fail the job: every path exits 0.
#
# Env: JOB_STATUS (success|failure), RUN_LABEL, WORKFLOW_FILE, DISCORD_WEBHOOK_URL,
#      GH_TOKEN, ALFRED_ERROR_FILE (main.py writes the exception there on a crash), and
#      GitHub's own GITHUB_RUN_ID / GITHUB_REF_NAME / GITHUB_SERVER_URL / GITHUB_REPOSITORY.
#      DRY_RUN=1 prints the message instead of sending it.
set -uo pipefail

if [ -z "${DISCORD_WEBHOOK_URL:-}" ]; then echo "alert: webhook not configured"; exit 0; fi

# This workflow's earlier finished runs on this branch, newest first, keeping only
# success/failure (cancelled and skipped runs say nothing about health). It is what
# tells a NEW failure from one already reported, and how long an outage lasted.
history=$(gh run list --workflow "$WORKFLOW_FILE" --branch "$GITHUB_REF_NAME" \
            --status completed --limit 30 --json databaseId,conclusion \
            --jq "[.[] | select(.databaseId != ${GITHUB_RUN_ID}) | .conclusion
                    | select(. == \"success\" or . == \"failure\")]" 2>/dev/null) || history=""
if [ -n "$history" ] && prev=$(jq -er '.[0] // "none"' <<<"$history" 2>/dev/null); then
  streak=$(jq -r 'index("success") // length' <<<"$history")
else
  prev="unknown"; streak=0          # can't tell: on failure we alert anyway (a duplicate beats a miss)
fi
run_url="${GITHUB_SERVER_URL}/${GITHUB_REPOSITORY}/actions/runs/${GITHUB_RUN_ID}"

case "$JOB_STATUS" in
  failure)
    if [ "$prev" = "failure" ]; then echo "alert: quiet (already reported, still failing)"; exit 0; fi
    if [ -s "${ALFRED_ERROR_FILE:-/nonexistent}" ]; then
      what="**Error:** \`$(head -c 400 "$ALFRED_ERROR_FILE" | tr -d '`\r' | tr '\n' ' ')\`"
    else
      what="Failed outside Alfred's own code: runner setup, dependency install, or saving the trade log."
    fi
    payload=$(jq -n --arg title "❌ ${RUN_LABEL} failed" --arg what "$what" --arg url "$run_url" \
      '{username: "Alfred", embeds: [{title: $title, color: 15158332,
        description: ($what + "\n\n[View the run](" + $url + ")\n\nNo more alerts until it recovers.")}]}')
    ;;
  success)
    if [ "$prev" != "failure" ]; then echo "alert: quiet (healthy)"; exit 0; fi
    payload=$(jq -n --arg title "✅ ${RUN_LABEL} recovered" --arg n "$streak" --arg url "$run_url" \
      '{username: "Alfred", embeds: [{title: $title, color: 3066993,
        description: ("Running normally again after " + $n + " failed run"
                      + (if $n == "1" then "" else "s" end) + ".\n\n[View the run](" + $url + ")")}]}')
    ;;
  *) echo "alert: nothing to do (status ${JOB_STATUS})"; exit 0 ;;
esac

if [ "${DRY_RUN:-0}" = "1" ]; then echo "$payload"; exit 0; fi
code=$(curl -sS -o /dev/null -w '%{http_code}' -m 10 -X POST \
         -H 'Content-Type: application/json' \
         -A 'AlfredLite/1.0 (+https://github.com/MaxNoddings/Alfred-Lite)' \
         -d "$payload" "$DISCORD_WEBHOOK_URL" 2>/dev/null) || code="network error"
echo "alert: sent ${JOB_STATUS} message (HTTP ${code})"
exit 0
