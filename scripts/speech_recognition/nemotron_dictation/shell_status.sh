#!/bin/bash
# ==============================================================================
# Nemotron STT Top Bar Shell Status (Omarchy Shell / Waybar)
# ==============================================================================
# Visual Indicators:
#   🔴 RED (#f38ba8)    : LISTENING / RECORDING Active
#   🟡 YELLOW (#f9e2af) : PAUSED (Stand-by / Software Mute)
#   🔵 BLUE (#89b4fa)   : LOADING (Blinking hourglass while model loads)
#   ⚪ FADED (#585b70)  : OFF / NOT STARTED (VRAM Unloaded)
# ==============================================================================

PAUSE_FILE="/tmp/nemotron_paused"
READY_FILE="/tmp/nemotron_ready"

if pgrep -f "nemotron_realtime_stt.py" >/dev/null; then
    if [ ! -f "$READY_FILE" ]; then
        # Blink once per second while the model is loading (widget polls every 1s)
        if [ $(( $(date +%s) % 2 )) -eq 0 ]; then
            TEXT="󰔛"
        else
            TEXT=" "
        fi
        COLOR="#89b4fa" # 🔵 Blue (Model Loading)
        CLASS="loading"
        TOOLTIP="Nemotron STT: LOADING model…"
    elif [ -f "$PAUSE_FILE" ]; then
        TEXT="󰍭"
        COLOR="#f9e2af" # 🟡 Amber Yellow (Traffic Light Pause)
        CLASS="paused"
        TOOLTIP="Nemotron STT: PAUSED (F4 to Resume · Shift+F4 to Power Off)"
    else
        TEXT="󰍬"
        COLOR="#f38ba8" # 🔴 Vibrant Red (Recording / Listening Active)
        CLASS="recording"
        TOOLTIP="Nemotron STT: RECORDING → Terminal (F4 to Pause · Shift+F4 to Power Off)"
    fi
else
    TEXT=""
    COLOR="#585b70" # ⚪ Faded Gray (Stopped / Not Started)
    CLASS="stopped"
    TOOLTIP="Nemotron STT: OFF (Click or Shift+F4 to Power On)"
fi

echo "{\"text\": \"$TEXT\", \"class\": \"$CLASS\", \"tooltip\": \"$TOOLTIP\"}"
