#!/usr/bin/python3
"""
scratchpad_guard.py — re-open the Obsidian scratchpad popout on demand.

Why: scratchpad_startup.sh only runs at login. If the popout is closed, clicking
Obsidian should bring it back.

How: Hyprland publishes every focus change on its socket2. This process blocks on
read() — the kernel parks it — so idle CPU is 0%. Only when a non-scratchpad
Obsidian window gains focus does it do one `hyprctl clients -j` (a few ms) and,
if the popout is gone, run the startup script.

Controls:
    scratchpad-guard off      # stop auto-reopening (deliberate close is respected)
    scratchpad-guard on
    scratchpad-guard status
"""

import json
import os
import signal
import socket
import subprocess
import sys
import time
from pathlib import Path

STATE = Path.home() / ".local" / "state" / "scratchpad"
DISABLED = STATE / "disabled"
START_SCRIPT = Path.home() / "DOTfiles" / "scripts" / "scratchpad_startup.sh"
TITLE = "000_SCRATCHPAD_Brain_Dump"
RATE_LIMIT = 15.0          # never attempt more than once per 15 s
OBSIDIAN_CLASSES = ("obsidian", "md.obsidian.Obsidian")

running = True
last_attempt = 0.0


def log(msg: str) -> None:
    print(f"[guard] {msg}", flush=True)


def on_term(_sig, _frm):
    global running
    running = False


def socket_path() -> str | None:
    sig = os.environ.get("HYPRLAND_INSTANCE_SIGNATURE")
    uid = os.getuid()
    candidates = []
    if sig:
        candidates += [f"/run/user/{uid}/hypr/{sig}", f"/tmp/hypr/{sig}"]
    root = f"/run/user/{uid}/hypr"
    if os.path.isdir(root):
        for d in sorted(os.listdir(root), key=lambda x: os.path.getmtime(os.path.join(root, x)), reverse=True):
            candidates.append(os.path.join(root, d))
    for c in candidates:
        p = os.path.join(c, ".socket2.sock")
        if os.path.exists(p):
            return p
    return None


def scratchpad_exists() -> bool:
    try:
        res = subprocess.run(["hyprctl", "clients", "-j"], capture_output=True, text=True, timeout=3)
        if res.returncode != 0:
            return True          # unknown -> do nothing rather than spawn windows
        for c in json.loads(res.stdout):
            if TITLE in (c.get("title") or ""):
                return True
        return False
    except Exception:
        return True


def maybe_open() -> None:
    global last_attempt
    if DISABLED.exists():
        return
    now = time.time()
    if now - last_attempt < RATE_LIMIT:
        return
    if scratchpad_exists():
        return
    last_attempt = now
    log("popout missing — reopening")
    try:
        subprocess.Popen(["bash", str(START_SCRIPT)],
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         start_new_session=True)
    except Exception as e:
        log(f"launch failed: {e}")


def main() -> int:
    STATE.mkdir(parents=True, exist_ok=True)
    signal.signal(signal.SIGTERM, on_term)
    signal.signal(signal.SIGINT, on_term)

    while running:
        path = socket_path()
        if not path:
            time.sleep(5)
            continue
        try:
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
                s.connect(path)
                s.settimeout(1.0)
                buf = b""
                while running:
                    try:
                        chunk = s.recv(4096)
                    except socket.timeout:
                        continue
                    if not chunk:
                        break
                    buf += chunk
                    while b"\n" in buf:
                        line, buf = buf.split(b"\n", 1)
                        text = line.decode("utf-8", "replace")
                        if not text.startswith("activewindow>>"):
                            continue
                        payload = text.split(">>", 1)[1]
                        cls, _, title = payload.partition(",")
                        if cls.strip() in OBSIDIAN_CLASSES and TITLE not in title:
                            maybe_open()
        except Exception as e:
            log(f"socket error: {e}")
            time.sleep(2)
    return 0


if __name__ == "__main__":
    sys.exit(main())
