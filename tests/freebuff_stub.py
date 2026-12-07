"""The Freebuff build `freebuff/build-herdr.sh --installed` accepts on this Mac, for a throwaway HOME.

bootstrap.sh builds Freebuff when that check fails, so a full run in a home without these files clones the
mirror, downloads packages and compiles for minutes.
"""
import hashlib
import platform
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]

# Any release at all: the check only holds the stamp, the metadata and the patches in agreement, and
# --check alone asks npm which release is due. A real version sorts below what that test publishes.
RELEASE = "0.0.1"


def patches_digest() -> str:
    """What the build's stamp records of freebuff/patches: every patch, in name order."""
    patches = sorted((REPO / "freebuff/patches").glob("*.patch"))
    return hashlib.sha256(b"".join(patch.read_bytes() for patch in patches)).hexdigest()


def install(home: Path) -> None:
    target = "darwin-x64" if platform.machine() == "x86_64" else "darwin-arm64"
    config = home / ".config/manicode"
    config.mkdir(parents=True, exist_ok=True)
    (config / "freebuff").write_text("#!/bin/sh\n# report-agent 7501;\n")
    (config / "freebuff").chmod(0o755)
    (config / "freebuff-metadata.json").write_text(f'{{\n  "version": "{RELEASE}",\n  "target": "{target}"\n}}\n')
    (config / "freebuff-herdr.stamp").write_text(f"{RELEASE} {target} {patches_digest()}\n")
