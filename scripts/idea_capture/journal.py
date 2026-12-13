#!/usr/bin/python3
"""
journal.py — append one captured idea as a bullet to today's Logseq journal.

Format matches the existing journals (plain bullets, no timestamps):
    - the idea text

Safety, copied from the IdeaNode worker because Logseq is a file rewriter:
  * if Logseq is running, the append is QUEUED instead of applied (Logseq would
    otherwise overwrite it on its next save)
  * queued items are replayed the next time this runs with Logseq closed
  * the journal is written to .part and renamed, so a sync never sees half a file
"""

import glob
import json
import os
import subprocess
import sys
import time
from pathlib import Path

JOURNALS = Path.home() / "Logseq Sync 17Sep2025" / "journals"
STATE = Path.home() / ".local" / "state" / "idea-capture"
QUEUE = STATE / "queue"


def log(text: str) -> None:
    STATE.mkdir(parents=True, exist_ok=True)
    with open(STATE / "journal.log", "a") as fh:
        fh.write(f"{time.strftime('%Y-%m-%dT%H:%M:%S')} {text}\n")


def logseq_running() -> bool:
    """True only if the real Logseq app is running.

    `pgrep -f logseq` is wrong here: it matches ANY command line that merely
    mentions "logseq" (a path in a shell command, a log line), which produced a
    false positive in testing. Match the executable path instead.
    """
    for link in glob.glob("/proc/[0-9]*/exe"):
        try:
            target = os.readlink(link).lower()
        except OSError:
            continue
        if "logseq" in target:
            return True
    return False


def journal_path(when: float) -> Path:
    return JOURNALS / f"{time.strftime('%Y_%m_%d', time.localtime(when))}.md"


def render(text: str) -> str:
    """One capture = one fenced block.

    Three hyphens before and after mark the boundaries of a single F2 capture — in
    Obsidian/Logseq they render as a horizontal rule, so a day reads as clearly
    separated moments instead of one long list.

    The leading newline matters: a file whose FIRST line is `---` would be read as
    YAML frontmatter by Obsidian, so a capture never starts at column 0 line 1.
    """
    flat = " ".join(text.split())
    return f"---\n\n- {flat}\n\n---\n"


UNORGANIZED = "## #unorganized"


def _insert_into_unorganized(existing: str, block: str) -> str:
    """Put a new capture under `## #unorganized`, creating the heading if absent.

    Rationale: a processed day is organised into `## #OS/...` groups. Anything captured
    afterwards must NOT be dumped at the bottom of the file where it would look like part
    of the last group — it goes into an explicit "yet to be organised" section instead.
    """
    lines = existing.splitlines()
    idx = next((i for i, ln in enumerate(lines)
                if ln.strip().lower() in ("## #unorganized", "## unorganized")), None)

    if idx is None:
        sep = "" if not existing.strip() else "\n\n---\n"
        body = block[len("---\n\n"):] if block.startswith("---\n\n") else block
        return existing.rstrip("\n") + sep + "\n" + UNORGANIZED + "\n\n" + body

    # find the end of that section (next heading or EOF)
    end = next((i for i in range(idx + 1, len(lines)) if lines[i].startswith("## ")), len(lines))
    head = lines[:end]
    tail = lines[end:]
    while head and not head[-1].strip():
        head.pop()
    # The heading already separates; drop the capture's own opening rule so two
    # rules never stack, then let its closing rule act as the next separator.
    body = block[len("---\n\n"):] if block.startswith("---\n\n") else block
    if head and head[-1].strip() == "---":
        head.append("")
    else:
        head.append("")
    head.append(body.rstrip("\n"))
    out = head + ([""] + tail if tail else [""])
    return "\n".join(out)


def append_now(text: str, when: float) -> bool:
    target = journal_path(when)
    target.parent.mkdir(parents=True, exist_ok=True)
    existing = target.read_text() if target.exists() else ""
    block = render(text)
    if block.strip() in existing:          # idempotent: never double-write
        log("skip duplicate")
        return True
    body = _insert_into_unorganized(existing, block)
    tmp = target.with_suffix(".md.part")
    # Never force a leading newline: it would push YAML frontmatter off line 1 and
    # Obsidian would stop parsing it entirely (found 2026-12-13).
    tmp.write_text(body)
    os.replace(tmp, target)                # atomic
    log(f"appended under #unorganized in {target.name}")
    return True


def queue(text: str, when: float) -> None:
    QUEUE.mkdir(parents=True, exist_ok=True)
    (QUEUE / f"{int(when * 1000)}.json").write_text(
        json.dumps({"text": text, "when": when})
    )
    log("queued (Logseq is running)")


def drain() -> None:
    if logseq_running() or not QUEUE.is_dir():
        return
    for f in sorted(QUEUE.glob("*.json")):
        try:
            item = json.loads(f.read_text())
            append_now(item["text"], item["when"])
            f.unlink()
        except Exception as e:
            log(f"replay failed {f.name}: {e}")
            return


def main() -> int:
    drain()
    if len(sys.argv) < 2:
        print("usage: journal.py <text>", file=sys.stderr)
        return 2
    text = " ".join(sys.argv[1:]).strip()
    if not text:
        return 0
    when = time.time()
    if logseq_running():
        queue(text, when)
    else:
        append_now(text, when)
    return 0


if __name__ == "__main__":
    sys.exit(main())
