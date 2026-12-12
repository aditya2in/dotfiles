-- Extra autostart processes.
o.exec_on_start("xrandr --output DP-2 --primary")
o.exec_on_start("sleep 10 && uwsm-app -- /home/adityaws/DOTfiles/scripts/hyprsunset_watch.sh")
o.launch_on_start("brave http://localhost:8384")
-- o.launch_on_start("sticky")

-- Command Center Startup
o.launch_on_start("ghostty")
o.launch_on_start("brave")
o.launch_on_start("obsidian")

-- AI Dictation Autostart (Nemotron STT - F4)
o.exec_on_start("sleep 2 && /home/adityaws/DOTfiles/scripts/speech_recognition/nemotron_dictation/toggle_nemotron.sh --start")

-- Scratchpad autostart: opens the Obsidian popout once Obsidian's CLI answers.
-- The script waits for Obsidian internally, so no fixed sleep is needed here.
-- Placement (workspace 1, float, 980x620 @ 40,40, no pin) is done by the F4 engine.
o.exec_on_start("/home/adityaws/DOTfiles/scripts/scratchpad_startup.sh")


