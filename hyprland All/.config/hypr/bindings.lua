-- ==============================================================================
-- Hyprland User Keybindings (Omarchy v4 Lua Architecture)
-- ==============================================================================
-- Keep only personal overrides and custom hotkeys here.
-- Omarchy automatically loads all default application and webapp bindings.
-- To view all active bindings: omarchy menu keybindings --print
-- ==============================================================================

-- 1. Custom Application Overrides
hl.unbind("SUPER + RETURN")
o.bind("SUPER + RETURN", "Smart Terminal", "/home/adityaws/DOTfiles/scripts/smart_terminal_launcher.sh")
o.bind("SUPER + ALT + RETURN", "Tmux", "env WAYLAND_DISPLAY= DISPLAY=:1 wezterm start --always-new-process --cwd \"$(omarchy-cmd-terminal-cwd)\"")
o.bind("SUPER + SHIFT + W", "Typora", "uwsm-app -- typora --enable-wayland-ime")
o.bind("SUPER + SHIFT + T", "Activity", "uwsm-app -- ghostty --class=org.omarchy.btop --font-size=10 -e btop")
o.bind("SUPER + Z", "Hyprshot Region", "hyprshot -m region")

-- 2. Scratchpad Window Manager
-- 2026-12-12: the "SUPER + N" bind added earlier was NOT requested — removed.
-- Scratchpad window handling now lives inside the Nemotron engine (F4), which
-- moves/floats/pins the popout to workspace 1 when it gains focus.
-- (The old "SUPER + code:49" bind registered an empty key and could never fire.)

-- 2b. Instant Idea Capture (F2) + tap/hold — 2026-12-17.
-- Hyprland's native long_press flag never fired for F2/F3 here, so tap vs hold
-- is measured from press/release events (o.bind_hold) in hotkey_tap_hold.sh:
--   F2 tap   = Instant Idea Capture (starts/saves)
--   F2 hold  = open today's daily note in Obsidian
-- SHIFT + F2 stays unbound (discard = Esc / Ctrl+C inside the box).
hl.unbind("F2")
hl.unbind("SHIFT + F2")
o.bind_hold("F2", "F2 press", "bash /home/adityaws/DOTfiles/scripts/hotkey_tap_hold.sh F2 press", "F2 release", "bash /home/adityaws/DOTfiles/scripts/hotkey_tap_hold.sh F2 release")

-- 2c. Project Idea Capture (F3) — 2026-12-17.
--   F3 tap   = capture toggle into the CURRENT project (it becomes a next task)
--   F3 hold  = open Master Project Tasks base (🎯 Current Project view)
hl.unbind("F3")
o.bind_hold("F3", "F3 press", "bash /home/adityaws/DOTfiles/scripts/hotkey_tap_hold.sh F3 press", "F3 release", "bash /home/adityaws/DOTfiles/scripts/hotkey_tap_hold.sh F3 release")

-- 3. Workspace Navigation Overrides
-- Keep SUPER + TAB bound to previous workspace even after hyprmoncfg-monitors.lua
-- loads last and calls o.rebind("SUPER + TAB", "Next workspace", ...).
o.rebind("SUPER + TAB", "Toggle previous workspace", hl.dsp.focus({ workspace = "previous" }))
do
  local orig_rebind = o.rebind
  o.rebind = function(keys, description, dispatcher, options)
    if keys == "SUPER + TAB" then
      return orig_rebind(keys, "Toggle previous workspace", hl.dsp.focus({ workspace = "previous" }), options)
    end
    return orig_rebind(keys, description, dispatcher, options)
  end
end
hl.unbind("SUPER_L")
hl.unbind("SUPER_R")

-- 4. AI Speech-to-Text Dictation Suite
-- Tier 1: Quick Prompt Submission
o.bind("F1", "Submit Prompt to Ghostty", "/home/adityaws/DOTfiles/scripts/speech_recognition/submit_to_ghostty.sh")

-- Tier 2: VoxType Dictation (Whisper.cpp GGML) — RETIRED 2026-12-12
-- F2 / Shift+F2 now belong to Instant Idea Capture (bindings section 2b).
-- Kept commented so the command is recoverable if VoxType is ever wanted again.
-- o.bind("F2", "VoxType Dictation", "/home/adityaws/DOTfiles/scripts/speech_recognition/VoxType/smart_voxtype.sh")
-- o.bind("SHIFT + F2", "Toggle VoxType Power", "/home/adityaws/DOTfiles/scripts/speech_recognition/VoxType/smart_voxtype.sh toggle-power")

-- Tier 3: NVIDIA Nemotron ASR Real-Time Streaming (0.6B FastConformer-RNNT)
o.bind("SHIFT + F4", "Toggle Nemotron Power", "/home/adityaws/DOTfiles/scripts/speech_recognition/nemotron_dictation/toggle_nemotron.sh --power")
o.bind("F4", "Toggle Nemotron Pause", "/home/adityaws/DOTfiles/scripts/speech_recognition/nemotron_dictation/toggle_nemotron.sh")
o.bind("CTRL + F4", "Toggle Nemotron Smart Pause Override", "/home/adityaws/DOTfiles/scripts/speech_recognition/nemotron_dictation/toggle_nemotron.sh --toggle-override")

-- Tier 4: Whisper Turbo STT (Faster-Whisper Large-v3-Turbo)
o.bind("F7", "Toggle Whisper Turbo STT", "/home/adityaws/DOTfiles/scripts/speech_recognition/whisper_turbo_stt/toggle_dictation.sh")
o.bind("F8", "Toggle Dictation Pause", "/home/adityaws/DOTfiles/scripts/speech_recognition/whisper_turbo_stt/toggle_dictation.sh --pause")
o.bind("F6", "Toggle Smart Pause Override", "/home/adityaws/DOTfiles/scripts/speech_recognition/whisper_turbo_stt/toggle_dictation.sh --toggle-override")

-- Tier 5: NVIDIA Parakeet 1.1B ASR Streaming Dictation (FastConformer-RNNT)
o.bind("SHIFT + F9", "Toggle Parakeet Power", "/home/adityaws/DOTfiles/scripts/speech_recognition/parakeet_dictation/toggle_parakeet.sh --power")
o.bind("F9", "Toggle Parakeet Pause", "/home/adityaws/DOTfiles/scripts/speech_recognition/parakeet_dictation/toggle_parakeet.sh")

-- Dictation keys from before Alt + Space and Right Alt became the defaults.
-- Remove these lines to give the keys back to applications.
if o.dictation_installed and o.dictation_installed() then
  o.rebind("SUPER + CTRL + X", "Toggle dictation", "omarchy-dictation toggle")
end
