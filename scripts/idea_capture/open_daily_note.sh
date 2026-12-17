#!/usr/bin/env bash
# F2 LONG PRESS — open today's daily note (Logseq journal) in the MAIN Obsidian window,
# then jump to tmux K8 window 11 "Idea" (same path as F3 hold → window 15).
notify-send "Opening today's daily note…" -i dialog-information -t 300 2>/dev/null || true
today=$(date +%Y_%m_%d)
bash "${HOME}/DOTfiles/scripts/obs-open.sh" "ENV3 - Sustain/Logseq/journals/${today}.md" >/dev/null 2>&1 || true
exec bash "${HOME}/DOTfiles/scripts/project_capture/focus_k8_window.sh" "Idea" 11 "${HOME}"
