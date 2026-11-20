#!/usr/bin/env python3
"""av's own runtime, outside the repo: the two ACP adapters av runs for Codex and Claude Code, installed
under ~/.local/share/av/acp at the versions av/acp/package.json pins, every package below them pinned
by av/acp/package-lock.json; and the av server's interpreter, a uv venv at ~/.local/share/av/venv on
the tooling Python (lib/python_runtime.py) holding the repo's `av` dependency group at its lock's pins.

Not the Brewfile, which has neither, and not a global npm install, which `npm update` floats past the
pins; only the av server runs them (avlib/acp/harnesses.py). The venv is the server's own because `av` starts as
`#!/usr/bin/env python3`, so a hook or the WezTerm GUI can run it on Apple's 3.9, and only the server
needs `cryptography` (avlib/passkey.py): av.ensure() starts the server on the venv's interpreter.

    runtime.py --install   copy the two files there and run `npm ci` in it; make or update the venv with uv
    runtime.py --check     `ok`, or a MISSING or DRIFT line per adapter and for the venv, as dt prints; exit 1 on either
    runtime.py --path      print the adapters' directory, then the venv's interpreter
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parents[1]

PINS = Path(__file__).resolve().parent / "acp"
FILES = ("package.json", "package-lock.json")
# No install scripts. Optional packages are kept: the Claude SDK's platform binary is one.
CI = ("ci", "--ignore-scripts", "--no-audit", "--no-fund")
NPM_TIMEOUT = 600  # seconds `npm ci` is given
UV_TIMEOUT = 600  # seconds `uv sync` is given
# What the venv holds: the `av` dependency group alone, at the repo lock's pins, with nothing downloaded but the packages.
SYNC = ("sync", "--frozen", "--only-group", "av", "--no-python-downloads")


def home() -> Path:
    return Path.home() / ".local" / "share" / "av" / "acp"


def venv() -> Path:
    return Path.home() / ".local" / "share" / "av" / "venv"


def python() -> Path:
    """The av server's interpreter, in the venv."""
    return venv() / "bin" / "python"


def interpreter() -> str:
    """What a process av starts for itself runs on: the venv's interpreter when it is there, else this one."""
    return str(python()) if python().exists() else sys.executable


def locked() -> str | None:
    """The version of cryptography the repo's lock pins, or None."""
    lock = (REPO / "uv.lock").read_text()  # link-ok: the venv is the lock's av group, so its pins are what --check compares
    found = re.search(r'\[\[package\]\]\nname = "cryptography"\nversion = "([^"]+)"', lock)
    return found[1] if found else None


def _tooling() -> Any:
    """lib/python_runtime.py, which names the tooling Python. Imported when the venv is checked or made, not
    when av.py imports this module for `interpreter`: a copy of av/ alone (restart_test.py) still starts."""
    sys.path.insert(0, str(REPO / "lib"))
    import python_runtime

    return python_runtime


def _venv_version() -> str | None:
    """The version of cryptography installed in the venv for the tooling Python, read from its metadata."""
    try:
        config = (venv() / "pyvenv.cfg").read_text()
    except OSError:
        return None
    version = re.search(r"^version_info = (\d+\.\d+)\.", config, re.M)
    if not version:
        return None
    # Ubuntu's tooling Python may be newer than the Mac pin; uv records the venv's actual version.
    site = venv() / "lib" / f"python{version[1]}" / "site-packages"
    found = sorted(site.glob("cryptography-*.dist-info"))
    return found[-1].name.removeprefix("cryptography-").removesuffix(".dist-info") if found else None


def venv_check() -> str:
    """ok, MISSING or DRIFT for the server's venv: its interpreter, on the tooling Python, with uv.lock's cryptography."""
    if not python().exists():
        return f"MISSING av server venv {venv()}: run dt up av-runtime"
    found, pin = _venv_version(), locked()
    if found != pin:
        return f"DRIFT av server venv: cryptography {found or 'missing'} for tooling Python, pinned {pin}: run dt up av-runtime"
    return f"ok av server venv {venv()} (cryptography {pin})"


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
    return [*lines, venv_check()]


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


def _uv(args: tuple[str, ...], env: dict[str, str]) -> tuple[int, str]:
    """Run uv for the repo's project with `env`: its status and what it said. What tests replace."""
    uv = shutil.which("uv")
    if uv is None:
        return 127, "uv is not installed: install this host's uv package"
    try:
        done = subprocess.run([uv, *args], cwd=REPO, env=env, capture_output=True, text=True, timeout=UV_TIMEOUT)
    except subprocess.TimeoutExpired:
        return 124, f"uv {args[0]} did not finish in {UV_TIMEOUT} s"
    return done.returncode, done.stderr.strip() or done.stdout.strip()


def install() -> str | None:
    """Copy the pins to the runtime and install them exactly, then make or update the server's venv: None,
    or why it failed."""
    home().mkdir(parents=True, exist_ok=True)
    for name in FILES:
        shutil.copyfile(PINS / name, home() / name)
    status, said = _npm(CI, home())
    if status:
        return f"npm ci failed ({status}): {said[-500:]}"
    env = {**os.environ, "UV_PROJECT_ENVIRONMENT": str(venv())}
    status, said = _uv((*SYNC, "--project", str(REPO), "--python", _tooling().tooling_python()), env)
    return None if status == 0 else f"uv sync failed ({status}): {said[-500:]}"


def main(argv: list[str]) -> int:
    if argv == ["--path"]:
        print(home())
        print(python())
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
