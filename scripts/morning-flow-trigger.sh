#!/bin/bash
# morning-flow-trigger.sh — fire the Morning Flow webhook, then open the finished
# execution in Brave so the flow can be reviewed visually.
#
# The webhook blocks while the dialogs are answered, so Brave opens AFTER the flow
# ends — opening it earlier would steal focus from the zenity prompts.
set -uo pipefail

WF="HRwc9zfSQEtVlfVt"          # n8n workflow id: "Morning Flow — Boot"
URL="http://127.0.0.1:5678/webhook/morning-flow"
DB="$HOME/.n8n/database.sqlite"

curl --silent --show-error --max-time 300 -X POST "$URL" >/dev/null 2>&1 || exit 0

EXEC=$(sqlite3 "$DB" "select id from execution_entity where workflowId='$WF' order by startedAt desc limit 1;" 2>/dev/null)
if [ -n "${EXEC:-}" ]; then
  WAYLAND_DISPLAY="${WAYLAND_DISPLAY:-wayland-1}" XDG_RUNTIME_DIR=/run/user/1000 \
    /opt/brave-bin/brave "http://127.0.0.1:5678/workflow/$WF/executions/$EXEC" >/dev/null 2>&1 || true
fi
