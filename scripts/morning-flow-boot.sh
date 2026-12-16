#!/bin/bash
# morning-flow-boot.sh — fire the Morning Flow once, 60s after login, then open
# the finished execution in Brave so the run can be reviewed visually.
#
# Called by: morning-flow-boot.service (systemd user unit, once per graphical session)
# The webhook blocks while the zenity dialogs are answered, so Brave opens AFTER
# the flow ends — opening it earlier would steal focus from the prompts.
set -uo pipefail

WF="M5Vko9jOqeCGMblO"  # Morning Flow — Boot v5 (full pipeline)
URL="http://127.0.0.1:5678/webhook/morning-flow"
DB="$HOME/.n8n/database.sqlite"
DELAY="${1:-60}"        # default: wait 60s after login before firing

# give the desktop and n8n time to settle
sleep "$DELAY"

# open the n8n workflow canvas in Brave first, so it is on screen alongside the
# boot dialogs and cannot steal focus from them
WAYLAND_DISPLAY="${WAYLAND_DISPLAY:-wayland-1}" XDG_RUNTIME_DIR=/run/user/1000 \
  /opt/brave-bin/brave "http://localhost:5678/workflow/$WF" >/dev/null 2>&1 || true
sleep 2

# fire the flow (blocks until the webhook ACKs)
curl --silent --show-error --max-time 300 -X POST "$URL" >/dev/null 2>&1 || exit 0

# open the latest execution in Brave
EXEC=$(sqlite3 "$DB" "select id from execution_entity where workflowId='$WF' order by startedAt desc limit 1;" 2>/dev/null)
if [ -n "${EXEC:-}" ]; then
  WAYLAND_DISPLAY="${WAYLAND_DISPLAY:-wayland-1}" XDG_RUNTIME_DIR=/run/user/1000 \
    /opt/brave-bin/brave "http://127.0.0.1:5678/workflow/$WF/executions/$EXEC" >/dev/null 2>&1 || true
fi
