#!/usr/bin/env python3
"""A stand-in for `omp config get|set` with real OMP's storage: config.yml under ~/.omp and OMP_PROFILE.

State lives in a JSON sidecar and is rendered to block-style YAML on every set, like omp does.
A home-relative log gets one line per call so a test can prove nothing ran.
"""
import json
import os
import sys
from pathlib import Path


def render(data, indent=0):
    lines = []
    for key, value in data.items():
        if isinstance(value, dict):
            lines += [" " * indent + f"{key}:"] + render(value, indent + 2)
        else:
            lines.append(" " * indent + f"{key}: {json.dumps(value) if isinstance(value, bool) else value}")
    return lines


def main(args):
    home = Path(os.environ.get("HOME") or Path.home())
    with (home / "omp.log").open("a", encoding="utf-8") as log:
        log.write(" ".join(args) + "\n")
    if args[:1] == ["--version"]:
        print(f"omp/{os.environ.get('FAKE_OMP_VERSION', '0.0.0')}")
        return 0
    selected = os.environ.get("OMP_PROFILE", "").strip()
    base = Path(os.environ.get("HOME") or Path.home()) / ".omp"
    root = base / "profiles" / selected / "agent" if selected and selected != "default" else base / "agent"
    state = root / ".fake-omp.json"
    data = json.loads(state.read_text()) if state.exists() else {}
    action, key = args[1], args[2]
    *parents, leaf = key.split(".")
    node = data
    for part in parents:
        node = node.setdefault(part, {})
    if action == "get":
        print(json.dumps({"key": key, "value": node.get(leaf, {})}))
        return 0
    raw = args[3]
    node[leaf] = json.loads(raw) if raw in ("true", "false") or raw.startswith("{") or raw.isdigit() else raw
    root.mkdir(parents=True, exist_ok=True)
    state.write_text(json.dumps(data))
    (root / "config.yml").write_text("\n".join(render(data)) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
