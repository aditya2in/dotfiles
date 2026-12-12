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
    cols, _rows = shutil.get_terminal_size((80, 24))
    # The capture window opens monitor-sized (Hyprland ignores the size rule for
    # this app), so the content is padded into a readable centred column instead.
    pad = " " * max(2, min(8, (cols - 90) // 2))
    width = max(40, min(cols - len(pad) - 2, 90))
    out = [
        CLEAR,
        f"{pad}{BOLD}💡  INSTANT IDEA{RESET}   {DIM}{datetime.now().strftime('%Y-%m-%d %H:%M')}{RESET}\n",
        f"{pad}{DIM}speak now · Enter / F2 = save · Esc / Shift+F2 = discard{RESET}\n",
        f"{pad}" + "─" * width + "\n\n",
    ]
    if text.strip():
        out.append(textwrap.fill(" ".join(text.split()), width=width,
                                 initial_indent=pad, subsequent_indent=pad))
        out.append("\n" + pad + "█\n")
    else:
        out.append(f"{pad}{DIM}🎙  listening…{RESET}\n")
    sys.stdout.write("".join(out))
    sys.stdout.flush()


def main() -> int:
    fd = sys.stdin.fileno()
    old = termios.tcgetattr(fd)
    try:
        tty.setraw(fd)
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
