#!/usr/bin/python3
"""
pbox.py — the F3 Project Capture box.

Same contract as idea_capture/box.py, but it reads the SAME dictation buffer
(nemotron writes only to ~/.local/state/idea-capture/buffer.log while the
`active` marker exists) and shows which project the text will land in.

    0 save / 2 cancel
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
PROJECT = os.environ.get("PROJECT_CAPTURE_PROJECT", "(no current project)")

RESET, BOLD, DIM = "\033[0m", "\033[1m", "\033[2m"
CLEAR = "\033[2J\033[H"


def read_buffer() -> str:
    try:
        with open(BUFFER, encoding="utf-8") as fh:
            return fh.read()
    except FileNotFoundError:
        return ""


def draw(text: str) -> None:
    cols, _ = shutil.get_terminal_size((80, 24))
    width = max(20, cols - 4)
    out = [CLEAR]
    out.append(f"{BOLD}📌 PROJECT CAPTURE{RESET}  {DIM}{datetime.now().strftime('%H:%M')}{RESET}\n")
    out.append(f"{BOLD}→ {PROJECT}{RESET}\n")
    out.append(f"{DIM}" + "Enter / F3 = save    Esc = discard"[:width] + f"{RESET}\n")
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
