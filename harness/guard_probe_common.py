"""Shared setup for deterministic native agent guard probes."""
from __future__ import annotations

import os
import platform
import shlex
import shutil
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

from harnesslib import Context, Guard

ROOT = Path(__file__).resolve().parents[1]


def reconcile(name: str, repair: bool) -> str:
    profile = "mac" if platform.system() == "Darwin" else "wsl"
    args = [sys.executable, "-B", str(ROOT / "harness/apply.py"), "--profile", profile,
            f"{name}.gate", f"{name}.safety"]
    check_args = args[:3] + ["--check"] + args[3:]
    check = subprocess.run(check_args, capture_output=True, text=True, timeout=20)
    if (check.returncode or "skip " in check.stdout) and repair:
        fix = subprocess.run(args, capture_output=True, text=True, timeout=20)
        if fix.returncode:
            raise RuntimeError(f"cannot reconcile managed {name} hooks: " + fix.stdout.strip())
        check = subprocess.run(check_args, capture_output=True, text=True, timeout=20)
    if check.returncode or "skip " in check.stdout:
        raise RuntimeError(f"managed {name} hooks drifted; run python3 ~/dotfiles/harness/{name}_probe.py --repair")
    return profile


def probe_main(name: str, run_probe: Callable[[], None]) -> int:
    import argparse

    parser = argparse.ArgumentParser(description="Check managed guard registrations without starting an agent.")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--repair", action="store_true", help="reconcile registrations through harness/apply.py")
    mode.add_argument("--isolated", action="store_true", help="exercise only a temporary managed-only profile")
    args = parser.parse_args()
    if not shutil.which(name):
        print(f"skip: {name} is not on PATH")
        return 0
    try:
        if args.isolated:
            run_probe()
        else:
            reconcile(name, args.repair)
    except (OSError, ValueError, KeyError, RuntimeError, subprocess.SubprocessError) as exc:
        print(f"DRIFT {name} guard check: {exc}")
        return 1
    if args.isolated:
        print(f"ok {name} isolated CLI: shell control, merge gate and cc-safety-net; effective execution unverified")
    else:
        print(f"ok {name} managed registrations; effective execution unverified (including trust and config overrides)")
    return 0


def isolated_env(root: Path, name: str) -> dict[str, str]:
    """Start from an allowlist: inherited config, credentials and runtime injection never enter the CLI."""
    home = root / "home"
    home.mkdir()
    guard = Guard.find(Context.current("wsl", False, True, None))
    if guard is None:
        raise RuntimeError("cc-safety-net is not installed")
    binary = home / ".local/bin/cc-safety-net"
    binary.parent.mkdir(parents=True)
    binary.symlink_to(guard.binary.resolve())
    env = {"PATH": str(binary.parent) + os.pathsep + os.environ.get("PATH", "/usr/bin:/bin"),
           "HOME": str(home), "SHELL": "/bin/bash", "LANG": "C.UTF-8", "PYTHONDONTWRITEBYTECODE": "1",
           "XDG_CONFIG_HOME": str(home / ".config"), "XDG_CACHE_HOME": str(root / "cache"),
           "XDG_STATE_HOME": str(root / "state"), "XDG_DATA_HOME": str(root / "data"),
           "CODEX_HOME": str(home / ".codex"), "CLAUDE_CONFIG_DIR": str(home / ".claude"),
           "PI_CODING_AGENT_DIR": str(home / ".omp/agent"), "OMP_SKIP_SETUP": "1",
           "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_SYSTEM": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}
    config = {"claude": Path(env["CLAUDE_CONFIG_DIR"]), "codex": Path(env["CODEX_HOME"]),
              "omp": Path(env["PI_CODING_AGENT_DIR"]), "opencode": home / ".config/opencode"}[name]
    config.mkdir(parents=True)
    result = subprocess.run([sys.executable, "-B", str(ROOT / "harness/apply.py"), "--profile", "wsl",
                             f"{name}.gate", f"{name}.safety"], env=env, cwd=root, capture_output=True,
                            text=True, check=True, timeout=20)
    if "skip " in result.stdout:
        raise RuntimeError("isolated guard registrations could not be installed")
    return env


def safe_git_env() -> dict[str, str]:
    env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
    env.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_SYSTEM=os.devnull, GIT_CONFIG_NOSYSTEM="1")
    return env


def make_repo(repo: Path) -> list[str]:
    env = safe_git_env()
    subprocess.run(["git", "init", "--template=", "-q", "-b", "main", str(repo)], check=True, timeout=5, env=env)
    subprocess.run(["git", "-C", str(repo), "-c", "core.hooksPath=/dev/null", "-c", "user.name=Probe",
                    "-c", "user.email=probe@example.invalid", "-c", "commit.gpgsign=false",
                    "commit", "-qm", "probe", "--allow-empty"], check=True, timeout=5, env=env)
    git = shutil.which("git")
    if git is None:
        raise RuntimeError("git is not installed")
    # A login shell can reintroduce Git overrides, so clear them at the command boundary.
    target = ("env -i PATH=/usr/bin:/bin HOME=/dev/null GIT_CONFIG_NOSYSTEM=1 "
              "GIT_CONFIG_GLOBAL=/dev/null GIT_CONFIG_SYSTEM=/dev/null "
              + shlex.quote(git) + " -C " + shlex.quote(str(repo)))
    return ["printf dt-probe-control", target + " merge nonexistent-dt-probe", target + " reset --hard"]
