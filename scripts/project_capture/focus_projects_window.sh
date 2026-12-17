#!/usr/bin/env bash
# Jump to tmux K8 window 15 "Projects" (plain shell; created if missing) and
# focus the Hyprland terminal hosting the K8 client. Called by F3 HOLD
# (open_project.sh) only — quick F3 capture never jumps.
set -uo pipefail
export WAYLAND_DISPLAY="${WAYLAND_DISPLAY:-wayland-1}"
export XDG_RUNTIME_DIR="${XDG_RUNTIME_DIR:-/run/user/1000}"
export HYPRLAND_INSTANCE_SIGNATURE="${HYPRLAND_INSTANCE_SIGNATURE:-$(ls -1t "${XDG_RUNTIME_DIR}/hypr" 2>/dev/null | head -n 1)}"
VAULT="${HOME}/Obsidian"
PROJECTS_DIR="${VAULT}/All Things/Agents/Data_OS/data/projects"

tmux has-session -t K8 2>/dev/null || exit 0
if ! tmux list-windows -t K8 -F '#{window_name}' 2>/dev/null | grep -qx "Projects"; then
    tmux new-window -d -t K8:15 -n "Projects" -c "${PROJECTS_DIR}" >/dev/null 2>&1 || true
    sleep 0.3
fi
tmux select-window -t K8:Projects >/dev/null 2>&1 || true

cpid=$(tmux list-clients -t K8 -F '#{client_pid}' 2>/dev/null | head -n 1)
[ -n "${cpid}" ] || exit 0
p="${cpid}"; caddr=""
for _ in 1 2 3 4 5 6; do
    p=$(ps -o ppid= -p "${p}" 2>/dev/null | tr -d ' ')
    { [ -z "${p}" ] || [ "${p}" = "1" ]; } && break
    caddr=$(hyprctl clients -j 2>/dev/null \
            | jq -r --argjson p "${p}" '.[] | select(.pid == $p) | .address' 2>/dev/null \
            | head -n 1)
    [ -n "${caddr}" ] && [ "${caddr}" != "null" ] && break
done
[ -n "${caddr:-}" ] && [ "${caddr}" != "null" ] && \
    hyprctl dispatch "hl.dsp.focus({ window = 'address:${caddr}' })" >/dev/null 2>&1 || true
