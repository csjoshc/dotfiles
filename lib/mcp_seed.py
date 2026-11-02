#!/usr/bin/env python3
"""Create the private MCP definition store from its template, once, on macOS and Linux.

Usage: mcp_seed.py [--dry-run] TEMPLATE MASTER
Prints one line when it creates (or with --dry-run would create) MASTER, nothing when MASTER
already is a regular file. Exit 0 on those; on failure prints the cause to stderr and exits 1.
"""
import json
import os
import sys
from pathlib import Path


def seed(template: Path, master: Path, dry_run: bool = False) -> str:
    if master.exists() or master.is_symlink():
        if not master.is_file():
            raise ValueError(f"{master} is not a regular config file; left untouched")
        return ""
    if dry_run:
        return f"[dry-run] create {master} (700 directory, 600 file) from {template}"
    data = json.loads(template.read_text())
    # Disabled entries actively remove servers, so examples stay outside the managed server map.
    examples = data.pop("mcpServers")
    for server in examples.values():
        server["enabled"] = False
    data["_exampleServers"] = examples
    data["mcpServers"] = {}
    data["_readme"] = data.get("_readme", "") + (
        " Copy entries from _exampleServers into mcpServers and enable only the servers you use.")
    os.umask(0o077)
    master.parent.mkdir(parents=True, exist_ok=True)
    master.parent.chmod(0o700)
    # Exclusive creation also protects a config created by another process during this run.
    with master.open("x") as stream:
        json.dump(data, stream, indent=2)
        stream.write("\n")
    return f"create   {master} from {template} (empty server list; examples saved separately)"


def main(argv: list[str]) -> int:
    dry_run = argv[:1] == ["--dry-run"]
    template, master = map(Path, argv[dry_run:])
    try:
        message = seed(template, master, dry_run)
        if message:
            print(message)
    except (OSError, ValueError, KeyError) as exc:
        print(exc, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
