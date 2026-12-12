#!/usr/bin/python3
"""
box.py — the Instant Idea Capture window.

Reads the dictation buffer that nemotron_realtime_stt.py fills (it writes ONLY
there while the capture marker exists), draws it live, and returns:

    0  save     (Enter, or F2 pressed again via the commit flag file)
    2  cancel   (Esc, Ctrl+C, or Shift+F2 removing the marker)

The box never talks to the browser, the terminal, or the clipboard. It is purely
a view over a text file plus a key reader.
"""

import os
import shutil
import sys
import termios
import tty
import select
import textwrap
from datetime import datetime

STATE = os.path.expanduser("~/.local/state/idea-capture")
MARKER = os.path.join(STATE, "active")
BUFFER = os.path.join(STATE, "buffer.log")
COMMIT = os.path.join(STATE, "commit")

RESET, BOLD, DIM = "\033[0m", "\033[1m", "\033[2m"
CLEAR = "\033[2J\033[H"


def read_buffer() -> str:
    try:
        with open(BUFFER, encoding="utf-8") as fh:
            return fh.read()
    except FileNotFoundError:
        return ""


def draw(text: str) -> None:
    cols, rows = shutil.get_terminal_size((80, 24))
    # At font-size 22 this window is only ~60 columns wide, so never assume 80:
    # everything is laid out to the REAL width (minus a 2-column margin).
    width = max(20, cols - 4)
    out = [CLEAR]
    out.append(f"{BOLD}💡 INSTANT IDEA{RESET}  {DIM}{datetime.now().strftime('%H:%M')}{RESET}\n")
    hint = "Enter / F2 = save    Esc = discard"
    out.append(f"{DIM}{hint[:width]}{RESET}\n")
    out.append("─" * width + "\n\n")

    body = " ".join(text.split())
    if body:
        out.append(textwrap.fill(body, width=width, break_long_words=False))
        out.append("\n\n█")
    else:
        out.append(f"{DIM}🎙  listening…{RESET}")

    sys.stdout.write("".join(out))
    sys.stdout.flush()


def main() -> int:
    fd = sys.stdin.fileno()
    old = termios.tcgetattr(fd)
    try:
        tty.setraw(fd)
        # Raw mode also disables output post-processing, so "\n" only moves down
        # and never returns to column 0 — text then crawls to the right edge and
        # wraps raggedly. Keep input raw but restore ONLCR for our own output.
        attrs = termios.tcgetattr(fd)
        attrs[1] |= termios.OPOST | termios.ONLCR
        termios.tcsetattr(fd, termios.TCSADRAIN, attrs)
        last = None
        draw(read_buffer())
        while True:
            if os.path.exists(COMMIT):
                return 0
            if not os.path.exists(MARKER):
                return 2
            text = read_buffer()
            if text != last:
                draw(text)
                last = text
            r, _, _ = select.select([fd], [], [], 0.25)
            if r:
                ch = os.read(fd, 1)
                if ch in (b"\r", b"\n"):
                    return 0
                if ch in (b"\x03", b"\x1b"):
                    return 2
    finally:
        termios.tcsetattr(fd, termios.TCSADRAIN, old)


if __name__ == "__main__":
    sys.exit(main())
