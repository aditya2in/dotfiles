#!/usr/bin/env bash
# F3 LONG PRESS — open the Master Project Tasks base (view: 🎯 Current Project)
# in the MAIN Obsidian window.
set -uo pipefail
export WAYLAND_DISPLAY="${WAYLAND_DISPLAY:-wayland-1}"
export XDG_RUNTIME_DIR="${XDG_RUNTIME_DIR:-/run/user/1000}"

notify-send "Opening Master Project Tasks base…" -i dialog-information -t 300 2>/dev/null || true
BASE_REL="All Things/Agents/Projects_OS/base_files/PROJECTS_OS_MASTER_PROJECT_TASKS.base"
bash "${HOME}/DOTfiles/scripts/obs-open.sh" "${BASE_REL}" >/dev/null 2>&1 || true
exec bash "${HOME}/DOTfiles/scripts/project_capture/focus_k8_window.sh" "Projects" 15 "${HOME}/Obsidian/All Things/Agents/Projects_OS/projects"
