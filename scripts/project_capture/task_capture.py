#!/usr/bin/python3
"""
task_capture.py — turn one F3 capture into a new task note (Inbox row).

Usage: task_capture.py <current_project.md> <text>

Creates Projects_OS/project_tasks/T{YY}{MM}-{NNNN}-{slug}.md with:
    project: <project filename (stem)>     ← connect-by-name
    status:  next
    priority: medium
    order:   max(order in project's tasks) + 1
    created: today
Prints the new task file path on success.
"""
import re
import sys
import time
from pathlib import Path

VAULT = Path.home() / "Obsidian"
PROJECTS_OS = VAULT / "All Things" / "Agents" / "Projects_OS"
TASKS = PROJECTS_OS / "project_tasks"


def frontmatter(text: str) -> dict:
    if not text.startswith("---"):
        return {}
    end = text.find("\n---", 3)
    if end == -1:
        return {}
    fm = {}
    for ln in text[3:end].splitlines():
        if ":" in ln:
            k, v = ln.split(":", 1)
            fm[k.strip()] = v.strip().strip('"').strip("'")
    return fm


def slugify(text: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return "-".join(s.split("-")[:6])[:50] or "task"


def next_id(prefix: str) -> str:
    nums = []
    for p in TASKS.glob(f"{prefix}-*.md"):
        m = re.match(rf"{prefix}-(\d+)", p.name)
        if m:
            nums.append(int(m.group(1)))
    return f"{prefix}-{(max(nums) + 1 if nums else 1):04d}"


def main() -> int:
    if len(sys.argv) < 3:
        print("usage: task_capture.py <project.md> <text>", file=sys.stderr)
        return 2
    proj_path = Path(sys.argv[1])
    text = " ".join(sys.argv[2:]).strip()
    if not text:
        return 1
    proj_fm = frontmatter(proj_path.read_text(encoding="utf-8"))
    proj_stem = proj_path.stem
    TASKS.mkdir(parents=True, exist_ok=True)

    # existing tasks of this project → max order
    orders = []
    for p in TASKS.glob("*.md"):
        fm = frontmatter(p.read_text(encoding="utf-8"))
        if fm.get("project") == proj_stem:
            try:
                orders.append(int(fm.get("order", "0")))
            except ValueError:
                pass

    prefix = f"T{time.strftime('%y%m')}"
    tid = next_id(prefix)
    fname = f"{tid}-{slugify(text)}.md"
    safe = text.replace('"', '\\"')
    fm_lines = [
        "---",
        "type: project_task",
        f"id: {tid}",
        f'title: "{safe}"',
        f"project: {proj_stem}",
        "status: next",
        "priority: medium",
        f"order: {max(orders, default=0) + 1}",
        f"created: {time.strftime('%Y-%m-%d')}",
        "---",
        "",
        f"# {tid} — {text}",
        "",
    ]
    target = TASKS / fname
    tmp = TASKS / (fname + ".part")
    tmp.write_text("\n".join(fm_lines), encoding="utf-8")
    tmp.replace(target)
    print(target)
    return 0


if __name__ == "__main__":
    sys.exit(main())
