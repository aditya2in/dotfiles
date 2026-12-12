-- Change the default Omarchy look'n'feel.

-- https://wiki.hypr.land/Configuring/Basics/Variables/#general
hl.config({
  general = {
    gaps_in = 2,
    gaps_out = 2,
    border_size = 2,
    ["col.active_border"] = { colors = { "rgba(33ccffff)", "rgba(00ff99ff)" }, angle = 45 },
    ["col.inactive_border"] = "rgba(595959ff)",
    layout = "dwindle",
  },
  decoration = {
    rounding = 0,
    active_opacity = 1.0,
    inactive_opacity = 1.0,
    dim_inactive = false,
    blur = {
      enabled = false,
    },
    shadow = {
      enabled = true,
      range = 4,
      render_power = 3,
      color = "rgba(1a1a1aff)",
    },
  },
  animations = {
    enabled = false,
  },
  dwindle = {
    preserve_split = true,
  },
  misc = {
    force_default_wallpaper = 0,
    disable_hyprland_logo = true,
  },
})

-- Force opaque windows rule overrides
o.window(".*", { tag = "-default-opacity" })
o.window(".*", { tag = "-terminal" })
o.window(".*", { opacity = "1.0 1.0 override" })

-- General App Mappings
o.window("(Alacritty|kitty|org.wezfurlong.wezterm)", { workspace = "1" })
o.window("^com.mitchellh.ghostty$", { workspace = "1", fullscreen = true, focus_on_activate = false })
o.window("^com.mitchellh.ghostty\\.secondary$", { workspace = "2" })
o.window("brave-browser", { workspace = "2" })
o.window("(^md\\.obsidian\\.Obsidian$|^obsidian$)", { workspace = "3", fullscreen = true, focus_on_activate = false })
o.window("org.omarchy.wiremix", { workspace = "3" })
o.window("steam", { workspace = "4" })

-- Stability Rules
o.window("brave-browser", { suppress_event = "maximize" })
o.window({ class = "brave-browser" }, { fullscreen = 0 })

-- Scratchpad Custom Look  (2026-12-12: a ghost notebook on workspace 1 —
-- almost invisible when unfocused so it never competes with a video; fully
-- opaque the moment you put the cursor in it and start dictating.)
-- no_blur  : no frosted glass — see straight through to what is behind
-- hyprbars : suppress Omarchy's title bar only; the BORDER stays (border colour
--            is what shows the window edges). decorate is left alone on purpose.
o.window({ title = ".*000_SCRATCHPAD_Brain_Dump.*" }, {
  opacity = "1.0 0.01 override",  -- 1 % when unfocused: effectively invisible, faint outline
  fullscreen = 0,
  no_blur = true,
  ["hyprbars:no_bar"] = true,
})

-- Spacious Floating TUI App Sizing
o.window({ class = "org.omarchy.btop", tag = "floating-window" }, { size = { 1050, 700 } })
o.window({ class = "org.omarchy.nload", tag = "floating-window" }, { size = { 1050, 700 } })

-- Small floating popups for zenity dialogs (Stage 2 Phase A questions, etc.)
o.window({ class = "zenity" }, { float = true, center = true, size = { 520, 240 } })

-- Gaming Window Rules (Focus lock, true fullscreen, and low-latency tearing)
o.window("^(witcher3.exe|steam_app_.*|gamescope)$", {
  fullscreen = true,
  immediate = true,
  stay_focused = true,
})
o.window({ title = ".*Witcher 3.*" }, {
  fullscreen = true,
  immediate = true,
  stay_focused = true,
})





-- Opt another application in to Omarchy's standard transparency.
-- Find its class with: hyprctl clients
-- o.transparent_window("my-app")
-- o.transparent_window("my-app", "0.9 0.85") -- Custom active/inactive opacity.

-- ---------------------------------------------------------------------------
-- Instant Idea Capture (F2) — floating capture box
-- NOTE: ghostty 1.4 ignores --class (always com.mitchellh.ghostty), and Hyprland
-- ignores size/move for this mapped terminal, so this rule only floats it.
-- 'move = "center"' is INVALID here (vec2 needs two expressions, e.g. "900 380")
-- and produced the red config-error bar — do not reintroduce it.
-- ---------------------------------------------------------------------------
hl.window_rule({
  match = { title = "^(Idea Capture)$" },
  float = true,
  fullscreen = 0,   -- must open NON-fullscreen, otherwise it takes over the
                    -- workspace and drops the terminal out of fullscreen
})
