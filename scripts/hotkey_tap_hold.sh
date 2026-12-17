#!/usr/bin/env bash
# ==============================================================================
# hotkey_tap_hold.sh <KEY> press|release
#
# Hyprland's native long_press flag never fired for F2/F3 here, so tap vs hold
# is measured ourselves from o.bind_hold's press + release events.
#
#   press    → record timestamp
#   release  → elapsed < THRESHOLD_MS  → tap action
#              elapsed ≥ THRESHOLD_MS  → hold action
# ==============================================================================
set -uo pipefail

KEY="${1:-}"; PHASE="${2:-}"
STATE="${HOME}/.local/state/tap-hold"
THRESHOLD_MS="${TAP_HOLD_MS:-600}"
S="${HOME}/DOTfiles/scripts"

case "${KEY}" in
    F2) SHORT="bash ${S}/idea_capture/idea_capture.sh"
        LONG="bash ${S}/idea_capture/open_daily_note.sh"
        ARMED_MSG="Release to open today's daily note" ;;
    F3) SHORT="bash ${S}/project_capture/project_capture.sh"
        LONG="bash ${S}/project_capture/open_project.sh"
        ARMED_MSG="Release to open Master Project Tasks base" ;;
    *)  exit 1 ;;
esac

mkdir -p "${STATE}"
TS="${STATE}/${KEY}.ts"

if [ "${PHASE}" = "press" ]; then
    start=$(date +%s%3N)
    printf '%s\n' "${start}" > "${TS}"
    # Once held long enough, tell the user they may release NOW.
    # Survives this script exiting via setsid; silent if released earlier
    # (release deletes the timestamp file).
    setsid bash -c '
        sleep 0.6
        [ -f "$1" ] && [ "$(cat "$1" 2>/dev/null)" = "$2" ] && \
            notify-send "⏺ ${3} — you can let go" -i dialog-information -t 300 2>/dev/null
    ' _ "${TS}" "${start}" "${ARMED_MSG}" >/dev/null 2>&1 < /dev/null &
    exit 0
fi

if [ "${PHASE}" = "release" ]; then
    [ -f "${TS}" ] || exit 0
    start=$(cat "${TS}" 2>/dev/null || echo 0)
    rm -f "${TS}"
    now=$(date +%s%3N)
    held=$(( now - start ))
    printf '%s %s held=%sms %s\n' "$(date +%H:%M:%S)" "${KEY}" "${held}" \
        "$([ "${held}" -ge "${THRESHOLD_MS}" ] && echo HOLD || echo TAP)" >> "${STATE}/tap.log"
    if [ "${held}" -ge "${THRESHOLD_MS}" ]; then
        setsid bash -c "${LONG}" >/dev/null 2>&1 < /dev/null &
    else
        setsid bash -c "${SHORT}" >/dev/null 2>&1 < /dev/null &
    fi
    exit 0
fi
exit 2
