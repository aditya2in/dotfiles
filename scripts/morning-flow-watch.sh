#!/bin/bash
# morning-flow-watch.sh — run the Morning Flow and open its execution view LIVE,
# so each node lights up in the n8n canvas as it happens.
#
# How: fire the webhook in the background, poll the DB for the execution id that
# was just created, open Brave on that execution page, then wait for the run.
#
# The dialogs still take focus: each step script re-focuses its zenity window 1 s
# after opening, so Brave cannot swallow the prompt.
set -uo pipefail

WF="aIlVQISEV91yBT4i"  # Morning Flow — Boot v4 (one node per step)
URL="http://127.0.0.1:5678/webhook/morning-flow"
DB="$HOME/.n8n/database.sqlite"

BEFORE=$(sqlite3 "$DB" "select coalesce(max(id),0) from execution_entity where workflowId='$WF';" 2>/dev/null)

curl --silent --show-error --max-time 300 -X POST "$URL" >/dev/null 2>&1 &
CPID=$!

EXEC=""
for _ in $(seq 1 30); do
  sleep 0.4
  EXEC=$(sqlite3 "$DB" "select id from execution_entity where workflowId='$WF' and id > ${BEFORE:-0} order by id desc limit 1;" 2>/dev/null)
  [ -n "${EXEC:-}" ] && break
done

if [ -n "${EXEC:-}" ]; then
  echo "live execution: http://127.0.0.1:5678/workflow/$WF/executions/$EXEC"
  WAYLAND_DISPLAY="${WAYLAND_DISPLAY:-wayland-1}" XDG_RUNTIME_DIR=/run/user/1000 \
    /opt/brave-bin/brave "http://127.0.0.1:5678/workflow/$WF/executions/$EXEC" >/dev/null 2>&1 || true
else
  echo "no execution detected — open http://127.0.0.1:5678/executions manually"
fi

wait "$CPID"

# The webhook now ACKs immediately (responseMode: onReceived), so curl returning
# does NOT mean the flow finished. Poll the execution row until it settles.
if [ -n "${EXEC:-}" ]; then
  for _ in $(seq 1 120); do
    STATE=$(sqlite3 "$DB" "select status from execution_entity where id=$EXEC;" 2>/dev/null)
    case "$STATE" in
      success|error|crashed) echo "flow finished: $STATE"; exit 0 ;;
      *) sleep 2 ;;
    esac
  done
  echo "flow still running after 4 min — execution $EXEC"
else
  echo "flow fired (no execution id captured)"
fi
