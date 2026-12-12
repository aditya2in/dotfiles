#!/usr/bin/env bash
# ==============================================================================
# obs-open.sh — open a vault document in the MAIN Obsidian window.
#
# Obsidian routes obsidian://open to whichever Obsidian window was focused last.
# Once the scratchpad popout exists, new documents were landing inside it. This
# helper focuses the recorded main window first, so tabs always go where they
# belong.
#
# Usage: obs-open.sh "<vault-relative/path/without .md>"
# ==============================================================================
set -uo pipefail

export WAYLAND_DISPLAY="${WAYLAND_DISPLAY:-wayland-1}"
export XDG_RUNTIME_DIR="${XDG_RUNTIME_DIR:-/run/user/1000}"

if [ -z "${HYPRLAND_INSTANCE_SIGNATURE:-}" ]; then
    for sig in $(ls -1t "${XDG_RUNTIME_DIR}/hypr" 2>/dev/null); do
        [ -S "${XDG_RUNTIME_DIR}/hypr/${sig}/.socket.sock" ] && export HYPRLAND_INSTANCE_SIGNATURE="${sig}" && break
    done
fi

STATE_DIR="${HOME}/.local/state/scratchpad"
STATE="${STATE_DIR}/main-obsidian-window"
TARGET="${1:-}"

if [ -z "${TARGET}" ]; then
    echo "usage: obs-open.sh <vault-relative-path>" >&2
    exit 2
fi

window_exists() {
    hyprctl clients -j 2>/dev/null \
        | jq -e --arg a "$1" '.[] | select(.address == $a)' >/dev/null 2>&1
}

addr="$(cat "${STATE}" 2>/dev/null || true)"

# Stored address may be stale after an Obsidian restart — fall back to any
# Obsidian window that is not the scratchpad popout.
if [ -z "${addr}" ] || ! window_exists "${addr}"; then
    addr="$(hyprctl clients -j 2>/dev/null \
        | jq -r '.[] | select(.class | test("obsidian"; "i"))
                 | select((.title // "") | test("000_SCRATCHPAD") | not)
                 | .address' 2>/dev/null | head -n 1)"
    if [ -n "${addr}" ] && [ "${addr}" != "null" ]; then
        mkdir -p "${STATE_DIR}"
        printf '%s\n' "${addr}" > "${STATE}"
    fi
fi

if [ -n "${addr}" ] && [ "${addr}" != "null" ]; then
    hyprctl dispatch "hl.dsp.focus({ window = 'address:${addr}' })" >/dev/null 2>&1
    sleep 0.3
fi

# If the main Obsidian window is ALREADY showing this note as its active tab,
# just focus it — opening another tab for the same file is pure noise.
# The window title tracks the active note ("<note name> - Obsidian - …"), which is
# reliable, whereas `obscli eval` runs against whichever Obsidian window its IPC
# happens to attach to (often the scratchpad popout) and cannot be trusted here.
main_title="$(hyprctl clients -j 2>/dev/null | jq -r --arg a "${addr}" '.[] | select(.address == $a) | .title' 2>/dev/null | head -n 1)"
note_base="$(basename "${TARGET}" .md)"
case "${main_title}" in
    "${note_base} - Obsidian"*) exit 0 ;;
esac

exec obscli open path="${TARGET}" newtab
