#!/usr/bin/env bash
# F2 LONG PRESS — open today's daily note (Logseq journal) in the MAIN Obsidian window.
# Same file F2 ideas are written into.
notify-send "Opening today's daily note…" -i dialog-information -t 300 2>/dev/null || true
today=$(date +%Y_%m_%d)
exec bash "${HOME}/DOTfiles/scripts/obs-open.sh" "ENV3 - Sustain/Logseq/journals/${today}.md"
