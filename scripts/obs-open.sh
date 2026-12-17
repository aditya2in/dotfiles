#!/usr/bin/env bash
# ==============================================================================
# obs-open.sh — open a vault document in the MAIN Obsidian window.
#
# PROBLEM
#   Obsidian routes obsidian://open to whichever Obsidian window was focused
#   last (Electron single-instance hand-off). Once the floating scratchpad
#   popout exists, new documents land inside it instead of the workspace.
#   `obscli` itself has no window selector.
#
# SOLUTION
#   Identify the main window by a stable *window identity*, then focus it
#   BEFORE handing the open request to Obsidian, so the tab inherits the right
#   window. The workspace number is never used — the main window moves between
#   workspaces (2, 3, …) and empty workspaces get renumbered or removed.
#
# IDENTIFIER (in priority order, all workspace-independent)
#   1. The remembered Hyprland window ADDRESS (stable for the window's lifetime,
#      survives workspace moves). ~/.local/state/scratchpad/main-obsidian-window
#   2. STRUCTURE: the main window is TILED (floating == false). Popouts such as
#      the scratchpad are FLOATING by construction. Picks the largest tiled
#      Obsidian window.
#   3. RESCUE: the largest Obsidian window of any kind.
#
# Usage:
#   obs-open.sh "<vault-relative/path.md>"   open it in the main window
#   obs-open.sh --which                      print the resolved window and exit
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

clients() { hyprctl clients -j 2>/dev/null; }

# Is this address a live, TILED Obsidian window (i.e. not a floating popout)?
# An address alone must NEVER be trusted: after an Obsidian restart the window
# addresses are reassigned, and the scratchpad can inherit the address the main
# window had in the previous session.
is_main_window() {
    clients | jq -e --arg a "$1" \
        '.[] | select(.address == $a)
             | select((.class // "") | test("obsidian"; "i"))
             | select(.floating == false)' >/dev/null 2>&1
}

# Resolve the main Obsidian window address. Never uses workspace numbers.
resolve_main() {
    local addr

    # 1. remembered address — trusted only if it is still a TILED Obsidian
    #    window (a floating match means it is now the scratchpad popout)
    addr="$(cat "${STATE}" 2>/dev/null || true)"
    if [ -n "${addr}" ] && is_main_window "${addr}"; then
        printf '%s\n' "${addr}"; return
    fi

    # 2. structural: main window is TILED; scratchpad/popouts are FLOATING.
    #    Largest area wins if several are tiled.
    addr="$(clients | jq -r '
        [ .[] | select((.class // "") | test("obsidian"; "i"))
              | select(.floating == false) ]
        | sort_by(-(.size[0] * .size[1]))
        | (.[0].address // empty)')"
    if [ -n "${addr}" ]; then
        printf '%s\n' "${addr}"; return
    fi

    # 3. rescue: biggest Obsidian window regardless of floating
    clients | jq -r '
        [ .[] | select((.class // "") | test("obsidian"; "i")) ]
        | sort_by(-(.size[0] * .size[1]))
        | (.[0].address // empty)'
}

title_of() {
    clients | jq -r --arg a "$1" '.[] | select(.address == $a) | .title' 2>/dev/null | head -n 1
}

active_addr() {
    hyprctl activewindow -j 2>/dev/null | jq -r '.address // empty'
}

focus_window() {
    hyprctl dispatch "hl.dsp.focus({ window = 'address:$1' })" >/dev/null 2>&1 \
        || hyprctl dispatch focuswindow "address:$1" >/dev/null 2>&1
}

# ---------------------------------------------------------------- --which mode
if [ "${1:-}" = "--which" ]; then
    addr="$(resolve_main)"
    if [ -z "${addr}" ]; then
        echo "no obsidian window found" >&2; exit 1
    fi
    clients | jq -r --arg a "${addr}" \
        '.[] | select(.address == $a)
             | "address=\(.address)  ws=\(.workspace.name)  floating=\(.floating)  title=\(.title)"'
    exit 0
fi

TARGET="${1:-}"
if [ -z "${TARGET}" ]; then
    echo "usage: obs-open.sh <vault-relative-path> | --which" >&2
    exit 2
fi

addr="$(resolve_main)"

if [ -z "${addr}" ] || [ "${addr}" = "null" ]; then
    # No Obsidian running — start the REAL launcher, which pins the Electron
    # build the app expects. NEVER hand-pick /usr/lib/electron*/electron: running
    # the asar under a different Electron build fights the profile's
    # single-instance lock and can kill the app (incident 2026-12-12).
    if [ -x /usr/bin/obsidian ]; then
        setsid nohup /usr/bin/obsidian open "path=${TARGET}" \
            >/tmp/obsidian-start.log 2>&1 < /dev/null &
        echo "obs-open: Obsidian was not running — started it via /usr/bin/obsidian" >&2
        exit 0
    fi
    echo "obs-open: Obsidian is not running and /usr/bin/obsidian is missing" >&2
    exit 1
fi

mkdir -p "${STATE_DIR}"
printf '%s\n' "${addr}" > "${STATE}"

# Already the active tab of the main window? Just focus, do not duplicate a tab.
# The window title tracks the active note: "<note name> - Obsidian - …"
note_base="$(basename "${TARGET}")"
note_base="${note_base%.*}"        # .md and .base alike: Obsidian titles drop the extension
main_title="$(title_of "${addr}")"
case "${main_title}" in
    "${note_base} - Obsidian"*) focus_window "${addr}"; exit 0 ;;
esac

# Focus the main window and CONFIRM it took.
# The main window may sit on ANY workspace (2, 3, …) and on ANY monitor.
# `hl.dsp.focus({ window = 'address:…' })` follows the window there — the script
# never uses a workspace number and never moves the window.
focus_main() {
    local _try
    for _try in 1 2 3 4; do
        focus_window "${addr}"
        sleep 0.25
        [ "$(active_addr)" = "${addr}" ] && return 0
    done
    return 1
}

rc=0
landed=0
for attempt in 1 2; do
    if ! focus_main; then
        echo "obs-open: warning — could not focus ${addr} (main window); tab may land in another Obsidian window" >&2
        echo "obs-open: warning — focus failed (${addr})"        # duplicated: stdout so no pipe can hide it
    fi
    obscli open path="${TARGET}" newtab
    rc=$?
    # Obsidian updates the window title asynchronously; poll up to 4s before
    # declaring the tab lost (a fixed 0.4s check caused a needless ~20s retry).
    for _w in 1 2 3 4 5 6 7 8 9 10 11 12 13 14 15 16; do
        sleep 0.25
        after="$(title_of "${addr}")"
        case "${after}" in
            "${note_base} - Obsidian"*) landed=1; break ;;
        esac
    done
    [ "${landed}" = "1" ] && break
    echo "obs-open: retry ${attempt} — main window shows '${after}', expected '${note_base}'" >&2
    echo "obs-open: retry ${attempt} — landed in another Obsidian window; retrying"   # stdout
done

if [ "${landed}" != "1" ]; then
    echo "obs-open: FAILED — '${TARGET}' did not land in the main window (${addr})." >&2
    echo "obs-open: FAILED — '${TARGET}' did not land in the main window (${addr})"
    exit 1
fi

# Leave the user looking at the main window, wherever it lives.
focus_main || true
exit ${rc}
