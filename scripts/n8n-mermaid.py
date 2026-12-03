#!/usr/bin/env python3
"""n8n-mermaid.py — render an exported n8n workflow as a Mermaid flowchart.

Usage:  n8n-mermaid.py ~/DOTfiles/n8n/workflows/<name>.json

Why: the n8n canvas is fine for 5 nodes and unreadable at 30. This produces a
map that renders in Obsidian and is derived from the workflow file itself, so it
cannot drift from the truth. Re-run after every export.
"""
import json
import sys

SHAPES = {
    "n8n-nodes-base.webhook": ('([', '])'),
    "n8n-nodes-base.manualTrigger": ('([', '])'),
    "n8n-nodes-base.respondToWebhook": ('([', '])'),
    "n8n-nodes-base.if": ('{', '}'),
    "n8n-nodes-base.switch": ('{', '}'),
    "n8n-nodes-base.executeCommand": ('[', ']'),
    "n8n-nodes-base.httpRequest": ('[', ']'),
}

SHORT = {
    "n8n-nodes-base.webhook": "webhook",
    "n8n-nodes-base.manualTrigger": "manual",
    "n8n-nodes-base.respondToWebhook": "respond",
    "n8n-nodes-base.if": "IF",
    "n8n-nodes-base.switch": "SWITCH",
    "n8n-nodes-base.executeCommand": "shell",
    "n8n-nodes-base.httpRequest": "http",
}


def main(path: str) -> None:
    wf = json.load(open(path))
    nodes = wf.get("nodes", [])
    conns = wf.get("connections", {})

    ids, lines = {}, []
    lines.append("```mermaid")
    lines.append("flowchart TD")

    for i, n in enumerate(nodes):
        key = f"N{i}"
        ids[n["name"]] = key
        open_s, close_s = SHAPES.get(n["type"], ('[', ']'))
        label = n["name"].replace('"', "'")
        short = SHORT.get(n["type"])
        if short:
            label = f"{label}<br/><i>{short}</i>"
        lines.append(f'    {key}{open_s}"{label}"{close_s}')

    for src, outputs in conns.items():
        if src not in ids:
            continue
        for out_index, targets in enumerate(outputs.get("main", [])):
            for t in targets or []:
                if t["node"] not in ids:
                    continue
                if outputs["main"] and len(outputs["main"]) > 1:
                    edge = "Yes" if out_index == 0 else ("No" if out_index == 1 else f"out{out_index}")
                    lines.append(f"    {ids[src]} -->|{edge}| {ids[t['node']]}")
                else:
                    lines.append(f"    {ids[src]} --> {ids[t['node']]}")

    lines.append("```")
    print("\n".join(lines))


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("usage: n8n-mermaid.py <workflow.json>")
    main(sys.argv[1])
