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
# /usr/bin/obsidian exits rc=1 without the full Wayland/X11 env (2026-12-16).
export DISPLAY="${DISPLAY:-:0}"
export ELECTRON_OZONE_PLATFORM_HINT="${ELECTRON_OZONE_PLATFORM_HINT:-wayland}"
export OZONE_PLATFORM="${OZONE_PLATFORM:-wayland}"
export XDG_SESSION_TYPE="${XDG_SESSION_TYPE:-wayland}"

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

obsidian_window_exists() {
    hyprctl clients -j 2>/dev/null \
        | jq -e 'any(.[]; (.class // "") | test("obsidian"; "i"))' >/dev/null 2>&1
}

# 1. Wait for the Obsidian window to exist (hyprctl only — never hangs).
#    2026-12-16: previously this waited on `obscli eval code=1`; when
#    Obsidian was not yet up, that Electron call BECAME the app, never exited,
#    held obscli.lock for 6h, and the popout never opened.
for _ in $(seq 1 60); do
    obsidian_window_exists && break
    sleep 1
done

# 1a. Still no window? Launch Obsidian ourselves (cold-boot fallback), then wait.
if ! obsidian_window_exists; then
    setsid nohup /usr/bin/obsidian >/dev/null 2>&1 < /dev/null &
    for _ in $(seq 1 60); do
        obsidian_window_exists && break
        sleep 1
    done
fi

# 1b. Record which Obsidian window is the MAIN one, before the popout exists.
#     obs-open.sh uses this so new documents never open inside the scratchpad.
STATE_DIR="${HOME}/.local/state/scratchpad"
MAIN_STATE="${STATE_DIR}/main-obsidian-window"
main_addr="$(hyprctl clients -j 2>/dev/null \
    | jq -r '.[] | select(.class | test("obsidian"; "i"))
             | select(.floating == false)
             | select((.title // "") | test("000_SCRATCHPAD") | not)
             | .address' 2>/dev/null | head -n 1)"
if [ -n "${main_addr}" ] && [ "${main_addr}" != "null" ]; then
    mkdir -p "${STATE_DIR}"
    printf '%s\n' "${main_addr}" > "${MAIN_STATE}"
fi

# 1c. Probe the Obsidian CLI with a short deadline until it answers.
#     obscli itself also has a hard 20s timeout; this wraps it tighter.
for _ in $(seq 1 30); do
    timeout 8 obscli eval code="1" >/dev/null 2>&1 && break
    sleep 1
done

# 2. Open the popout only if it is not already there. Retry 3 times because
#    right after boot Obsidian may not answer the API on the first try.
addr="$(find_addr)"
if [ -z "${addr}" ] || [ "${addr}" = "null" ]; then
    for attempt in 1 2 3; do
        timeout 15 obscli eval code="app.workspace.openLinkText('${NOTE}','','window')" >/dev/null 2>&1
        for _ in $(seq 1 20); do
            sleep 0.5
            addr="$(find_addr)"
            [ -n "${addr}" ] && [ "${addr}" != "null" ] && break
        done
        [ -n "${addr}" ] && [ "${addr}" != "null" ] && break
        sleep 1
    done
fi

# 3. Focus it — the engine's focus handler does the placement.
if [ -n "${addr}" ] && [ "${addr}" != "null" ]; then
    hyprctl dispatch "hl.dsp.focus({ window = 'address:${addr}' })" >/dev/null 2>&1
else
    notify-send "Scratchpad" "Could not open the scratchpad popout" -t 3000 2>/dev/null || true
fi
