#!/usr/bin/env bash
# ==============================================================================
# idea_capture.sh — Instant Idea Capture (F2)
#
#   F2         first press  -> start capturing
#   F2         again        -> SAVE  (writes a bullet to today's Logseq journal)
#   Enter      in the box   -> SAVE
#   Shift+F2   any time     -> DISCARD (nothing written)
#   Esc/Ctrl+C in the box   -> DISCARD
#
# The words never touch the terminal or the browser: the dictation engine writes
# to ~/.local/state/idea-capture/buffer.log while the `active` marker exists.
# ==============================================================================
set -uo pipefail

STATE="${HOME}/.local/state/idea-capture"
MARKER="${STATE}/active"
BUFFER="${STATE}/buffer.log"
COMMIT="${STATE}/commit"
BOX_PY="${HOME}/DOTfiles/scripts/idea_capture/box.py"
JOURNAL_PY="${HOME}/DOTfiles/scripts/idea_capture/journal.py"
PY=/usr/bin/python3

notify() { notify-send "Idea Capture" "$1" -i "${2:-dialog-information}" -t "${3:-2200}" 2>/dev/null || true; }

kill_box() {
    local pids
    pids=$(pgrep -f "idea_capture/box.py" 2>/dev/null || true)
    [ -n "${pids}" ] && kill ${pids} 2>/dev/null || true
}

cleanup() { rm -f "${MARKER}" "${COMMIT}" "${BUFFER}" 2>/dev/null || true; }

mkdir -p "${STATE}"

# ---------------------------------------------------------------- cancel branch
if [ "${1:-toggle}" = "--cancel" ]; then
    if [ -f "${MARKER}" ]; then
        kill_box
        cleanup
        notify "Discarded — nothing saved" "edit-delete"
    else
        notify "No capture in progress"
    fi
    exit 0
fi

# ---------------------------------------------------------------- toggle branch
if [ -f "${MARKER}" ]; then
    # second press = save; the box sees the flag and exits 0
    touch "${COMMIT}"
    exit 0
fi

# ------------------------------------------------------------------- start branch
if ! pgrep -f "nemotron_realtime_stt.py" >/dev/null 2>&1; then
    notify "Dictation engine is OFF — press Shift+F4 to start it" "dialog-warning" 3500
    exit 1
fi

kill_box                       # never two boxes
: > "${BUFFER}"
rm -f "${COMMIT}"
touch "${MARKER}"              # <- from this instant, dictation writes here only

ghostty --class=idea-capture --title="Idea Capture" \
        -e "${PY}" "${BOX_PY}" &
GHOSTTY_PID=$!

# The float rule fires on open, but a tiled window keeps its tiled geometry, so
# size/centre are dispatched explicitly once the window actually exists.
arrange_box() {
    local addr="" i
    for i in $(seq 1 40); do
        addr=$(hyprctl clients -j 2>/dev/null \
               | jq -r '.[] | select(.title == "Idea Capture") | .address' 2>/dev/null \
               | head -n 1)
        [ -n "${addr}" ] && [ "${addr}" != "null" ] && break
        sleep 0.1
    done
    [ -z "${addr}" ] || [ "${addr}" = "null" ] && return 0
    hyprctl dispatch setfloating "address:${addr}" >/dev/null 2>&1 || true
    hyprctl dispatch resizewindowpixel "exact 900 380,address:${addr}" >/dev/null 2>&1 || true
    hyprctl dispatch centerwindow "address:${addr}" >/dev/null 2>&1 || true
    hyprctl dispatch focuswindow "address:${addr}" >/dev/null 2>&1 || true
}
arrange_box &

wait "${GHOSTTY_PID}"
rc=$?

kill_box
if [ "${rc}" -eq 0 ]; then
    text=$(tr '\n' ' ' < "${BUFFER}" 2>/dev/null | sed 's/[[:space:]]\+/ /g; s/^ //; s/ $//')
    if [ -n "${text}" ]; then
        if "${PY}" "${JOURNAL_PY}" "${text}"; then
            notify "Idea saved ✅" "emblem-ok"
        else
            notify "Save failed — see ~/.local/state/idea-capture/journal.log" "dialog-error" 4000
        fi
    else
        notify "Nothing captured"
    fi
else
    notify "Discarded — nothing saved" "edit-delete"
fi

cleanup
exit 0
