"""The Freebuff build `freebuff/build-herdr.sh --installed` accepts on this Mac, for a throwaway HOME.

bootstrap.sh builds Freebuff when that check fails, so a full run in a home without these files clones the
mirror, downloads packages and compiles for minutes.
"""
import hashlib
import platform
import re
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]


def install(home: Path) -> None:
    release = re.search(r"^RELEASE=(\S+)$", (REPO / "freebuff/build-herdr.sh").read_text(), re.M)
    assert release, "freebuff/build-herdr.sh names no RELEASE"
    target = "darwin-x64" if platform.machine() == "x86_64" else "darwin-arm64"
    patch = hashlib.sha256((REPO / "freebuff/patches/herdr-agent-state.patch").read_bytes()).hexdigest()
    config = home / ".config/manicode"
    config.mkdir(parents=True, exist_ok=True)
    (config / "freebuff").write_text("#!/bin/sh\n# report-agent 7501;\n")
    (config / "freebuff").chmod(0o755)
    (config / "freebuff-metadata.json").write_text(f'{{\n  "version": "{release[1]}",\n  "target": "{target}"\n}}\n')
    (config / "freebuff-herdr.stamp").write_text(f"{release[1]} {target} {patch}\n")
