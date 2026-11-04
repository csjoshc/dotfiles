"""Shared setup for deterministic native agent guard probes."""
from __future__ import annotations

import platform
import shlex
import subprocess
from pathlib import Path

from harnesslib import Context, pack_profiles

ROOT = Path.home() / "dotfiles"


def reconcile(name: str, repair: bool) -> str:
    profile = "mac" if platform.system() == "Darwin" else "wsl"
    args = ["python3", str(ROOT / "harness/apply.py"), "--profile", profile, f"{name}.gate", f"{name}.safety"]
    check = subprocess.run(args[:2] + ["--check"] + args[2:], capture_output=True, text=True, timeout=20)
    if (check.returncode or "skip " in check.stdout) and repair:
        fix = subprocess.run(args, capture_output=True, text=True, timeout=20)
        if fix.returncode:
            raise RuntimeError(f"cannot reconcile managed {name} hooks: " + fix.stdout.strip())
        check = subprocess.run(args[:2] + ["--check"] + args[2:], capture_output=True, text=True, timeout=20)
    if check.returncode or "skip " in check.stdout:
        raise RuntimeError(f"managed {name} hooks drifted; run python3 ~/dotfiles/harness/{name}_probe.py --repair")
    return profile


def profiles(name: str, profile: str) -> list[Path]:
    ctx = Context.current(profile, False, True, None)
    extra, problems = pack_profiles(ctx, name)
    if problems:
        raise RuntimeError("; ".join(problem.line() for problem in problems))
    return list(dict.fromkeys([ctx.root(name), *extra]))


def make_repo(repo: Path) -> list[str]:
    subprocess.run(["git", "init", "-q", "-b", "main", str(repo)], check=True, timeout=5)
    subprocess.run(["git", "-C", str(repo), "-c", "core.hooksPath=/dev/null", "-c", "user.name=Probe",
                    "-c", "user.email=probe@example.invalid", "-c", "commit.gpgsign=false",
                    "commit", "-qm", "probe", "--allow-empty"], check=True, timeout=5)
    target = "git -C " + shlex.quote(str(repo))
    return ["printf dt-probe-control", target + " merge nonexistent-dt-probe", target + " reset --hard"]
