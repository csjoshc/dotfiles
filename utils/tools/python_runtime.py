"""The interpreter dotfiles tooling renders into commands that run outside a configured shell.

Herdr macros, WezTerm's GUI and agent hooks start with whatever PATH a login shell or Finder gives
them, where `python3` is Apple's 3.9. Rendered commands name this interpreter instead, so the
version is chosen here once; `wezterm/lib/platform.lua` names the same path for Lua (see the test).
On Linux the distro's `/usr/bin/python3` is that interpreter (`wsl/packages.apt`), so `--install`
downloads nothing there and only reports the check.

Usage: python_runtime.py --path | --check | --install
"""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

VERSION = "3.12"


def tooling_python(platform: str = sys.platform, home: Path | None = None) -> str:
    """On a Mac, uv's managed interpreter (BOM.md, Python); on Linux the distro's, pinned by apt."""
    if platform == "darwin":
        return str((home or Path.home()) / ".local/bin" / f"python{VERSION}")
    return "/usr/bin/python3"


def remedy(platform: str = sys.platform) -> str:
    """What puts the right interpreter at tooling_python()."""
    if platform == "darwin":
        return f"uv python install {VERSION}"
    return "apt owns it (wsl/packages.apt); use the Ubuntu release bootstrap-wsl.sh requires"


def check(path: str, platform: str = sys.platform) -> list[str]:
    """Problems with the interpreter at `path`, as dt prints them; empty when it is the right one."""
    if not os.access(path, os.X_OK):
        return [f"MISSING  {path} ({remedy(platform)})"]
    probe = subprocess.run([path, "-c", "import sys; print('%d.%d' % sys.version_info[:2])"],
                           capture_output=True, text=True, timeout=20, check=False)
    found = probe.stdout.strip()
    if probe.returncode != 0 or found != VERSION:
        return [f"DRIFT    {path} is Python {found or 'unknown'}, want {VERSION} ({remedy(platform)})"]
    return []


def install(platform: str = sys.platform, home: Path | None = None) -> list[str]:
    """Problems left once the interpreter is installed; on Linux nothing downloads, apt owns it."""
    if platform == "darwin":
        subprocess.run(["uv", "python", "install", VERSION], check=True)
    return check(tooling_python(platform, home), platform)


def main(argv: list[str]) -> int:
    if argv == ["--path"]:
        print(tooling_python())
        return 0
    if argv in (["--check"], ["--install"]):
        problems = check(tooling_python()) if argv == ["--check"] else install()
        print("\n".join(problems))
        return 1 if problems else 0
    print(__doc__.strip().splitlines()[-1], file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
