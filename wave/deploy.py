"""Deploy committed Wave runtime bytes without retaining a feature worktree dependency."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

from config import assert_unlinked

REQUIRED = (
    "wave/runtime.py", "wave/launch.py", "wave/wsl.zsh", "wave/cli.py",
    "wsl/terminal_target.py",
)


def git(repo: Path, *args: str) -> bytes:
    return subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True,
                          timeout=30).stdout


def deploy(repo: Path, directory: Path, *, dry_run: bool = False) -> Path:
    assert_unlinked(directory)
    commit = git(repo, "rev-parse", "--verify", "HEAD^{commit}").decode().strip()
    paths = git(repo, "ls-tree", "-r", "--name-only", commit, "--", "wave").decode().splitlines()
    files = {name for name in paths if len(Path(name).parts) == 2
             and Path(name).suffix in {".py", ".zsh", ".sh", ".ps1"}}
    files.update(name for name in REQUIRED if name.startswith("wsl/"))
    if not set(REQUIRED).issubset(files):
        raise ValueError("Committed Wave runtime dependency closure is incomplete")
    dirty = git(repo, "status", "--porcelain=v1", "--untracked-files=all", "--", "wave", "wsl/terminal_target.py")
    if dirty.strip():
        raise ValueError("Refusing deployment with uncommitted Wave runtime changes")
    payload = {name: git(repo, "show", f"{commit}:{name}") for name in sorted(files)}
    manifest = {"source_commit": commit, "files": {
        name: hashlib.sha256(content).hexdigest() for name, content in payload.items()
    }}
    target = directory / commit
    assert_unlinked(target)
    if target.exists():
        assert_unlinked(target / "manifest.json")
        if json.loads((target / "manifest.json").read_text(encoding="utf-8")) != manifest:
            raise ValueError("Existing Wave snapshot manifest differs; preserved")
        for name, content in payload.items():
            assert_unlinked(target / name)
            if (target / name).read_bytes() != content:
                raise ValueError(f"Existing Wave snapshot changed; preserved: {name}")
        return target
    if dry_run:
        return target
    directory.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".deploy-", dir=directory) as temporary:
        staging = Path(temporary)
        for name, content in payload.items():
            path = staging / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content)
        (staging / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
        os.replace(staging, target)
    return target


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo-root", type=Path, required=True)
    parser.add_argument("--destination", type=Path, required=True)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    try:
        print(deploy(args.repo_root, args.destination, dry_run=args.dry_run))
        return 0
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        print(f"Wave deployment failed: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
