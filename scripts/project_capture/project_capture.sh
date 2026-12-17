#!/usr/bin/env bash
# ==============================================================================
# project_capture.sh — Project Idea Capture (F3)
#
#   F3         first press  -> open capture box (shows the CURRENT project)
#   F3         again        -> SAVE text into that project's .md under ## Captured
#   Enter      in the box   -> SAVE
#   Esc/Ctrl+C in the box   -> DISCARD
#
# After save: opens the Master Project Tasks base in Obsidian (main window) and
# jumps to tmux K8 window 15 "Projects" (plain shell; auto-created if missing).
# Dictation buffer is the SAME one F2 uses (nemotron writes only there while the
# idea-capture `active` marker exists).
# ==============================================================================
set -uo pipefail

export WAYLAND_DISPLAY="${WAYLAND_DISPLAY:-wayland-1}"
export XDG_RUNTIME_DIR="${XDG_RUNTIME_DIR:-/run/user/1000}"
export HYPRLAND_INSTANCE_SIGNATURE="${HYPRLAND_INSTANCE_SIGNATURE:-$(ls -1t "${XDG_RUNTIME_DIR}/hypr" 2>/dev/null | head -n 1)}"

IDEA_STATE="${HOME}/.local/state/idea-capture"
STATE="${HOME}/.local/state/project-capture"
MARKER="${IDEA_STATE}/active"
BUFFER="${IDEA_STATE}/buffer.log"
COMMIT="${IDEA_STATE}/commit"
DIR="${HOME}/DOTfiles/scripts/project_capture"
PBOX_PY="${DIR}/pbox.py"
TASK_PY="${DIR}/task_capture.py"
FIND_PY="${DIR}/find_current.py"
PY=/usr/bin/python3
VAULT="${HOME}/Obsidian"
PROJECTS_VAULT="All Things/Agents/Data_OS/data/projects"

notify() { notify-send "Project Capture" "$1" -i "${2:-dialog-information}" -t "${3:-2200}" 2>/dev/null || true; }

PROJECT_FILE="$("${PY}" "${FIND_PY}" 2>/dev/null || true)"

kill_box() {
    local pid
    pid=$(cat "${STATE}/box.pid" 2>/dev/null || true)
    [ -n "${pid}" ] && kill "${pid}" 2>/dev/null || true
    rm -f "${STATE}/box.pid"
}

cleanup() { rm -f "${MARKER}" "${COMMIT}" "${BUFFER}" 2>/dev/null || true; }

mkdir -p "${STATE}"

if [ "${1:-toggle}" = "--cancel" ]; then
    if [ -f "${MARKER}" ]; then
        kill_box; cleanup
        notify "Discarded — nothing saved" "edit-delete"
    fi
    exit 0
fi

# ---------------------------------------------------------------- toggle: save
if [ -f "${MARKER}" ]; then
    touch "${COMMIT}"
    exit 0
fi

# ------------------------------------------------------------------- start
if [ -z "${PROJECT_FILE}" ] || [ ! -f "${PROJECT_FILE}" ]; then
    notify "No current project — mark one file with current: true" "dialog-warning" 3500
    exit 1
fi

if ! pgrep -f "nemotron_realtime_stt.py" >/dev/null 2>&1; then
    notify "Dictation engine is OFF — press Shift+F4 to start it" "dialog-warning" 3500
    exit 1
fi

kill_box
: > "${BUFFER}"
rm -f "${COMMIT}"
touch "${MARKER}"

PROJECT_NAME="$(basename "${PROJECT_FILE}" .md)"
PROJECT_TITLE="$(awk -F': *' '/^project:/{gsub(/"/,"",$2); print $2; exit}' "${PROJECT_FILE}" 2>/dev/null)"
[ -n "${PROJECT_TITLE}" ] && PROJECT_NAME="${PROJECT_TITLE}"

FONT_SIZE="${IDEA_FONT_SIZE:-22}"
BOX_W=980; BOX_H=1210; BOX_X=40; BOX_Y=690

PROJECT_CAPTURE_PROJECT="${PROJECT_NAME}" ghostty --title="Project Capture" --font-size="${FONT_SIZE}" \
        -e "${PY}" "${PBOX_PY}" &
GHOSTTY_PID=$!
printf '%s\n' "${GHOSTTY_PID}" > "${STATE}/box.pid"

arrange_box() {
    local addr="" i info floating pinned fsmode
    for i in $(seq 1 50); do
        addr=$(hyprctl clients -j 2>/dev/null \
               | jq -r '.[] | select(.title == "Project Capture") | .address' 2>/dev/null \
               | head -n 1)
        [ -n "${addr}" ] && [ "${addr}" != "null" ] && break
        sleep 0.1
    done
    [ -z "${addr}" ] || [ "${addr}" = "null" ] && return 0
    info=$(hyprctl clients -j 2>/dev/null | jq -c --arg a "${addr}" '.[] | select(.address == $a)')
    floating=$(printf '%s' "${info}" | jq -r '.floating // false')
    pinned=$(printf '%s' "${info}" | jq -r '.pinned // false')
    fsmode=$(printf '%s' "${info}" | jq -r '.fullscreen // 0')
    if [ "${fsmode}" != "0" ]; then
        hyprctl dispatch "hl.dsp.window.fullscreen({ window = 'address:${addr}', state = 0 })" >/dev/null 2>&1
        sleep 0.2
    fi
    [ "${floating}" = "true" ] || hyprctl dispatch "hl.dsp.window.float({ window = 'address:${addr}' })" >/dev/null 2>&1
    sleep 0.1
    hyprctl dispatch "hl.dsp.window.resize({ window = 'address:${addr}', x = ${BOX_W}, y = ${BOX_H} })" >/dev/null 2>&1
    hyprctl dispatch "hl.dsp.window.move({ window = 'address:${addr}', x = ${BOX_X}, y = ${BOX_Y} })" >/dev/null 2>&1
    [ "${pinned}" = "true" ] || hyprctl dispatch "hl.dsp.window.pin({ window = 'address:${addr}' })" >/dev/null 2>&1
    hyprctl dispatch "hl.dsp.focus({ window = 'address:${addr}' })" >/dev/null 2>&1
}
arrange_box &

LOG="${STATE}/focus.log"
flog() { printf '%s %s\n' "$(date +%H:%M:%S)" "$*" >> "${LOG}"; }

focus_projects_window() {
    flog "focus called TMUX=${TMUX:-none} sig=${HYPRLAND_INSTANCE_SIGNATURE:-none}"
    tmux has-session -t K8 2>/dev/null || { flog "no K8 session"; return 0; }
    if ! tmux list-windows -t K8 -F '#{window_name}' 2>/dev/null | grep -qx "Projects"; then
        # Window 15 "Projects" is a plain terminal shell (no viewer).
        tmux new-window -d -t K8:15 -n "Projects" -c "${VAULT}/${PROJECTS_VAULT}" >/dev/null 2>&1 || true
        sleep 0.3
    fi
    tmux select-window -t K8:Projects >/dev/null 2>&1 || true
    flog "selected: $(tmux display-message -p -t K8 'now=#{window_index}:#{window_name}' 2>&1)"
    local cpid p caddr
    cpid=$(tmux list-clients -t K8 -F '#{client_pid}' 2>/dev/null | head -n 1)
    flog "client_pid=${cpid:-none}"
    if [ -n "${cpid}" ]; then
        # tmux client → shell → terminal (ghostty): walk up ancestors to find
        # the Hyprland window whose pid matches.
        p="${cpid}"
        for _ in 1 2 3 4 5 6; do
            p=$(ps -o ppid= -p "${p}" 2>/dev/null | tr -d ' ')
            [ -z "${p}" ] || [ "${p}" = "1" ] && break
            caddr=$(hyprctl clients -j 2>/dev/null \
                    | jq -r --argjson p "${p}" '.[] | select(.pid == $p) | .address' 2>/dev/null \
                    | head -n 1)
            [ -n "${caddr}" ] && [ "${caddr}" != "null" ] && break
        done
        flog "ancestor p=${p} caddr=${caddr:-none}"
        [ -n "${caddr:-}" ] && [ "${caddr}" != "null" ] && \
            flog "hypr focus: $(hyprctl dispatch "hl.dsp.focus({ window = 'address:${caddr}' })" 2>&1)" || flog "no caddr"
    fi
}

wait "${GHOSTTY_PID}"
rc=$?

kill_box
if [ "${rc}" -eq 0 ]; then
    text=$(tr '\n' ' ' < "${BUFFER}" 2>/dev/null | sed 's/[[:space:]]\+/ /g; s/^ //; s/ $//')
    if [ -n "${text}" ]; then
        if newtask=$("${PY}" "${TASK_PY}" "${PROJECT_FILE}" "${text}"); then
            notify "Next task → ${PROJECT_NAME} ✅" "emblem-ok"
            # Open the Master Project Tasks base (view: 🎯 Current Project).
            bash "${HOME}/DOTfiles/scripts/obs-open.sh" \
                "All Things/Agents/Data_OS/base_files/DATA_OS_MASTER_PROJECT_TASKS.base" >/dev/null 2>&1 || true
            focus_projects_window
        else
            notify "Save failed — could not create task note" "dialog-error" 4000
        fi
    else
        notify "Nothing captured"
    fi
else
    notify "Discarded — nothing saved" "edit-delete"
fi

cleanup
exit 0
