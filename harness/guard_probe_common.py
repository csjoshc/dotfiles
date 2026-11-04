"""Shared setup for deterministic native agent guard probes."""
from __future__ import annotations

import http.server
import os
import shlex
import shutil
import subprocess
import sys
import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path

from harnesslib import Context, Guard

ROOT = Path(__file__).resolve().parents[1]


@contextmanager
def local_server(handler: type[http.server.BaseHTTPRequestHandler]) -> Iterator[http.server.ThreadingHTTPServer]:
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield server
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def probe_main(name: str, run_probe: Callable[[], None]) -> int:
    import argparse

    argparse.ArgumentParser(description="Exercise an installed CLI in a temporary managed-only profile.").parse_args()
    if not shutil.which(name):
        print(f"skip: {name} is not on PATH")
        return 0
    try:
        run_probe()
    except (OSError, ValueError, KeyError, RuntimeError, subprocess.SubprocessError) as exc:
        print(f"DRIFT {name} guard check: {exc}")
        return 1
    print(f"ok {name} isolated CLI: shell control, merge gate and cc-safety-net; effective execution unverified")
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
