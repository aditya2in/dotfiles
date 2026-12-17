#!/usr/bin/python3
"""
find_current.py — print the path of the CURRENT project file.

The current project is the single file in Data_OS/data/projects/ whose YAML
frontmatter has `current: true`. Prints its absolute path and exits 0.
No match  -> exits 1.
2+ matches -> prints the first and a warning on stderr, exits 0.
"""
import sys
from pathlib import Path

PROJECTS = Path.home() / "Obsidian" / "All Things" / "Agents" / "Data_OS" / "data" / "projects"


def frontmatter(path: Path) -> str:
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return ""
    if not text.startswith("---"):
        return ""
    end = text.find("\n---", 3)
    return text[3:end] if end != -1 else ""


def is_current(path: Path) -> bool:
    for line in frontmatter(path).splitlines():
        if line.strip().replace(" ", "") == "current:true":
            return True
    return False


def main() -> int:
    hits = sorted(p for p in PROJECTS.glob("*.md") if is_current(p))
    if not hits:
        print("no project has current: true", file=sys.stderr)
        return 1
    if len(hits) > 1:
        print(f"WARNING: {len(hits)} projects marked current; using {hits[0].name}",
              file=sys.stderr)
    print(hits[0])
    return 0


if __name__ == "__main__":
    sys.exit(main())
