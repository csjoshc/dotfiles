#!/usr/bin/env python3
"""av's own runtime, outside the repo: the two ACP adapters av runs for Codex and Claude Code, installed
under ~/.local/share/av/acp at the versions av/acp/package.json pins, every package below them pinned
by av/acp/package-lock.json.

Not the Brewfile, which has neither, and not a global npm install, which `npm update` floats past the
pins; only the av server runs them (avlib/acp.py).

    runtime.py --install   copy the two files there and run `npm ci` in it
    runtime.py --check     `ok`, or a MISSING or DRIFT line per adapter, as dt prints; exit 1 on either
    runtime.py --path      print the directory
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

PINS = Path(__file__).resolve().parent / "acp"
FILES = ("package.json", "package-lock.json")
# No install scripts. Optional packages are kept: the Claude SDK's platform binary is one.
CI = ("ci", "--ignore-scripts", "--no-audit", "--no-fund")
NPM_TIMEOUT = 600  # seconds `npm ci` is given


def home() -> Path:
    return Path.home() / ".local" / "share" / "av" / "acp"


def pins() -> dict[str, str]:
    return json.loads((PINS / "package.json").read_text())["dependencies"]


def installed(name: str) -> str | None:
    """The version of a package installed in the runtime, or None."""
    try:
        return json.loads((home() / "node_modules" / name / "package.json").read_text())["version"]
    except (OSError, ValueError, KeyError, TypeError):
        return None


def check() -> list[str]:
    """One line per adapter: ok, MISSING, or DRIFT when the installed version is not the pin."""
    lines = []
    for name, pin in sorted(pins().items()):
        found = installed(name)
        if found is None:
            lines.append(f"MISSING {name} {pin}: run dt up av-runtime")
        elif found != pin:
            lines.append(f"DRIFT {name} {found}, pinned {pin}: run dt up av-runtime")
        else:
            lines.append(f"ok {name} {pin}")
    return lines


def _npm(args: tuple[str, ...], cwd: Path) -> tuple[int, str]:
    """Run npm in `cwd`: its status and what it said. What tests replace."""
    npm = shutil.which("npm")
    if npm is None:
        return 127, "npm is not installed: install node 22 or later (mise use -g node@24)"
    try:
        done = subprocess.run([npm, *args], cwd=cwd, capture_output=True, text=True, timeout=NPM_TIMEOUT)
    except subprocess.TimeoutExpired:
        return 124, f"npm {args[0]} did not finish in {NPM_TIMEOUT} s"
    return done.returncode, done.stderr.strip() or done.stdout.strip()


def install() -> str | None:
    """Copy the pins to the runtime and install them exactly: None, or why it failed."""
    home().mkdir(parents=True, exist_ok=True)
    for name in FILES:
        shutil.copyfile(PINS / name, home() / name)
    status, said = _npm(CI, home())
    return None if status == 0 else f"npm ci failed ({status}): {said[-500:]}"


def main(argv: list[str]) -> int:
    if argv == ["--path"]:
        print(home())
        return 0
    if argv == ["--install"]:
        failed = install()
        if failed:
            print(f"FAIL {failed}", file=sys.stderr)
            return 1
        argv = ["--check"]
    if argv == ["--check"]:
        lines = check()
        print("\n".join(lines))
        return 0 if all(line.startswith("ok ") for line in lines) else 1
    print("usage: runtime.py --install | --check | --path", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
