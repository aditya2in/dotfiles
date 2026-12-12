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
    # Kill ONLY this session's box (tracked by PID). A pkill by pattern here used
    # to kill a newer capture window started moments later.
    local pid
    pid=$(cat "${STATE}/box.pid" 2>/dev/null || true)
    if [ -n "${pid}" ]; then
        kill "${pid}" 2>/dev/null || true
    fi
    rm -f "${STATE}/box.pid"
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

# Layout (vertical monitor 1080x1920): scratchpad owns y 40..660, capture box
# sits directly below it, same width and left edge, and is PINNED so it renders
# as an overlay — a fullscreen terminal underneath is never disturbed.
FONT_SIZE="${IDEA_FONT_SIZE:-22}"
# Bottom = 690 + 1210 = 1900, i.e. a 20 px margin above the panel edge so the
# window's bottom border is actually visible instead of being cut by the screen.
BOX_W=980; BOX_H=1210; BOX_X=40; BOX_Y=690

ghostty --title="Idea Capture" --font-size="${FONT_SIZE}" \
        -e "${PY}" "${BOX_PY}" &
GHOSTTY_PID=$!
printf '%s\n' "${GHOSTTY_PID}" > "${STATE}/box.pid"

# Geometry cannot come from a window rule here (Hyprland ignores size/move for
# this terminal), so it is dispatched once the window actually exists.
arrange_box() {
    local addr="" i info floating pinned fsmode
    for i in $(seq 1 50); do
        addr=$(hyprctl clients -j 2>/dev/null \
               | jq -r '.[] | select(.title == "Idea Capture") | .address' 2>/dev/null \
               | head -n 1)
        [ -n "${addr}" ] && [ "${addr}" != "null" ] && break
        sleep 0.1
    done
    [ -z "${addr}" ] || [ "${addr}" = "null" ] && return 0

    info=$(hyprctl clients -j 2>/dev/null | jq -c --arg a "${addr}" '.[] | select(.address == $a)')
    floating=$(printf '%s' "${info}" | jq -r '.floating // false')
    pinned=$(printf '%s' "${info}" | jq -r '.pinned // false')
    fsmode=$(printf '%s' "${info}" | jq -r '.fullscreen // 0')

    # Hyprland refuses resize/move/pin while the window is fullscreen.
    if [ "${fsmode}" != "0" ]; then
        hyprctl dispatch "hl.dsp.window.fullscreen({ window = 'address:${addr}', state = 0 })" >/dev/null 2>&1
        sleep 0.2
    fi

    # float/pin are TOGGLES — only call them when the state is wrong.
    [ "${floating}" = "true" ] || hyprctl dispatch "hl.dsp.window.float({ window = 'address:${addr}' })" >/dev/null 2>&1
    sleep 0.1
    hyprctl dispatch "hl.dsp.window.resize({ window = 'address:${addr}', x = ${BOX_W}, y = ${BOX_H} })" >/dev/null 2>&1
    hyprctl dispatch "hl.dsp.window.move({ window = 'address:${addr}', x = ${BOX_X}, y = ${BOX_Y} })" >/dev/null 2>&1
    [ "${pinned}" = "true" ] || hyprctl dispatch "hl.dsp.window.pin({ window = 'address:${addr}' })" >/dev/null 2>&1
    hyprctl dispatch "hl.dsp.focus({ window = 'address:${addr}' })" >/dev/null 2>&1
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
            # Show WHERE it landed: the journal itself, which Obsidian reaches
            # through the vault symlink "ENV3 - Sustain/Logseq" -> ~/Logseq Sync 17Sep2025.
            # The Idea OS intake mirror is still refreshed (silently) so the
            # Fitness/Ascent/Idea Bases keep working, but it is never surfaced.
            local today journal ingest intake
            today=$(date +%Y_%m_%d)
            journal="ENV3 - Sustain/Logseq/journals/${today}.md"
            ingest="${HOME}/Obsidian/All Things/Agents/Idea_OS/scripts/ingest.sh"
            intake="${HOME}/Obsidian/All Things/Agents/Idea_OS/intake/${today}.ideaos.md"
            if [ -f "${ingest}" ]; then
                bash "${ingest}" --refresh "${today}" >/dev/null 2>&1 || true
            fi
            bash "${HOME}/DOTfiles/scripts/obs-open.sh" "${journal}" >/dev/null 2>&1 || true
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
