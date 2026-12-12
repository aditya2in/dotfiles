#!/usr/bin/env bash
# ==============================================================================
# scratchpad_startup.sh — open the Obsidian scratchpad popout at login.
#
# Opens the note as a separate Obsidian window (paneType=window), then focuses it
# so the Nemotron engine (F4) arranges it:
#     exit fullscreen -> float -> workspace 1 -> 980x620 @ (40,40) -> no pin
#
# Idempotent: if the popout already exists it is just focused, never duplicated.
# ==============================================================================
set -uo pipefail

export WAYLAND_DISPLAY="${WAYLAND_DISPLAY:-wayland-1}"
export XDG_RUNTIME_DIR="${XDG_RUNTIME_DIR:-/run/user/1000}"

# hyprctl needs the compositor instance signature; autostart inherits it, a
# manual run from a plain shell does not.
if [ -z "${HYPRLAND_INSTANCE_SIGNATURE:-}" ]; then
    for sig in $(ls -1t "${XDG_RUNTIME_DIR}/hypr" 2>/dev/null); do
        [ -S "${XDG_RUNTIME_DIR}/hypr/${sig}/.socket.sock" ] && export HYPRLAND_INSTANCE_SIGNATURE="${sig}" && break
    done
fi

NOTE="All Things/Agents/Learning_&_HomeLab_OS/Project_K8s_-_KUBESTRONAUT/Tasks_or_Projects_(around_KUBESTRONAUT)/2. Project_kubernetes/2. CKAD_Certification_Course_-_Certified_Kubernetes_Application_Developer_Course/000_SCRATCHPAD_Brain_Dump"
TITLE="000_SCRATCHPAD_Brain_Dump"

find_addr() {
    hyprctl clients -j 2>/dev/null \
        | jq -r --arg t "$TITLE" '.[] | select((.title // "") | test($t)) | .address' 2>/dev/null \
        | head -n 1
}

# 1. Wait for Obsidian's CLI to answer (up to ~2 minutes after login).
for _ in $(seq 1 60); do
    obscli eval code="1" >/dev/null 2>&1 && break
    sleep 2
done

# 1b. Record which Obsidian window is the MAIN one, before the popout exists.
#     obs-open.sh uses this so new documents never open inside the scratchpad.
STATE_DIR="${HOME}/.local/state/scratchpad"
MAIN_STATE="${STATE_DIR}/main-obsidian-window"
main_addr="$(hyprctl clients -j 2>/dev/null \
    | jq -r '.[] | select(.class | test("obsidian"; "i"))
             | select((.title // "") | test("000_SCRATCHPAD") | not)
             | .address' 2>/dev/null | head -n 1)"
if [ -n "${main_addr}" ] && [ "${main_addr}" != "null" ]; then
    mkdir -p "${STATE_DIR}"
    printf '%s\n' "${main_addr}" > "${MAIN_STATE}"
fi

# 2. Open the popout only if it is not already there.
addr="$(find_addr)"
if [ -z "${addr}" ] || [ "${addr}" = "null" ]; then
    obscli eval code="app.workspace.openLinkText('${NOTE}','','window')" >/dev/null 2>&1
    for _ in $(seq 1 30); do
        sleep 0.5
        addr="$(find_addr)"
        [ -n "${addr}" ] && [ "${addr}" != "null" ] && break
    done
fi

# 3. Focus it — the engine's focus handler does the placement.
if [ -n "${addr}" ] && [ "${addr}" != "null" ]; then
    hyprctl dispatch "hl.dsp.focus({ window = 'address:${addr}' })" >/dev/null 2>&1
else
    notify-send "Scratchpad" "Could not open the scratchpad popout" -t 3000 2>/dev/null || true
fi
