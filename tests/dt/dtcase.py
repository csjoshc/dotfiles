"""Shared setup for the dt tests: a fixture git repo, a throwaway HOME, a hand-written ledger, and
utils/tools/dt.py run as a subprocess against them, so nothing touches the real machine.
"""
import atexit
import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
DT = ROOT / "utils/tools/dt.py"
THIS_PLATFORM = {"darwin": "mac", "win32": "windows"}.get(sys.platform, sys.platform)
if sys.platform == "linux" and any(tag in os.uname().release.lower() for tag in ("microsoft", "wsl")):
    THIS_PLATFORM = "wsl"


def component(cid, owns=None, **extra):
    entry = {"id": cid, "title": cid, "platforms": [THIS_PLATFORM], "owns": owns if owns is not None else [cid + "/**"],
             "check": None, "apply": None, "activate": {"kind": "none", "safe": True}, "risk": "safe"}
    entry.update(extra)
    return entry


def sh(script):
    return ["sh", "-c", script]


def appliable(cid, marker, **extra):
    """Fixture component: apply touches the marker and check passes only once the marker exists."""
    return component(cid, apply=sh(f"touch '{marker}'"), check=["test", "-f", str(marker)], **extra)


NOW = "2026-11-03T10:20:30Z"


def load_dt():
    """Import the adapter in-process for the checks no subprocess can reach (write failure, predicate)."""
    sys.path.insert(0, str(ROOT / "utils" / "tools"))
    try:
        import dt
    finally:
        sys.path.remove(str(ROOT / "utils" / "tools"))
    return dt


def real_manifest(repo: Path = ROOT) -> dict:
    """The checkout's manifest data, loaded through dt's own loader (fragments merged with the root
    components.json); DT_MANIFEST is dropped so the glob path runs."""
    with mock.patch.dict(os.environ, {k: v for k, v in os.environ.items() if k != "DT_MANIFEST"}, clear=True):
        return load_dt().load_manifest_data(str(repo))



_TEMPLATE: Path | None = None
GIT_ENV = {"GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}


def fixture_repo() -> Path:
    """The init commit every test starts from, built once per process: six git starts per test cost more
    than the rest of a typical test, and a copy of a small .git is a few milliseconds."""
    global _TEMPLATE
    if _TEMPLATE is None:
        root = Path(tempfile.mkdtemp(prefix="dt template ")).resolve()
        atexit.register(shutil.rmtree, root, True)
        repo = root / "repo"
        repo.mkdir()
        env = {"PATH": os.environ["PATH"], "HOME": str(root), **GIT_ENV}
        setup: list[tuple[str, ...]] = [("init", "-q", "-b", "main"), ("config", "user.email", "t@example.com"),
                                        ("config", "user.name", "t"), ("config", "maintenance.auto", "false"),
                                        ("config", "gc.auto", "0")]
        for args in setup:
            subprocess.run(["git", *args], cwd=repo, env=env, check=True, capture_output=True)
        for rel in ("a/one.txt", "b/two.txt", "c/three.txt"):
            (repo / rel).parent.mkdir(exist_ok=True)
            (repo / rel).write_text(rel + "\n")
        for args in [("add", "."), ("commit", "-q", "-m", "init")]:
            subprocess.run(["git", *args], cwd=repo, env=env, check=True, capture_output=True)
        _TEMPLATE = repo
    return _TEMPLATE


class DtCase(unittest.TestCase):
    def setUp(self):
        self.assertTrue(DT.exists(), "utils/tools/dt.py not found")
        temp = tempfile.TemporaryDirectory(prefix="dt test ")
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name).resolve()
        self.repo = self.base / "repo"
        self.home = self.base / "home"
        self.home.mkdir()
        self.state = self.base / "state/applied.json"
        self.manifest = self.base / "components.json"
        self.env = {"PATH": os.environ["PATH"], "HOME": str(self.home), "DT_STATE": str(self.state),
                    "DT_REPO": str(self.repo), "DT_MANIFEST": str(self.manifest),
                    "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}
        # *.lock: git's background maintenance may hold one in the template while it is copied.
        shutil.copytree(fixture_repo(), self.repo, symlinks=True, ignore=shutil.ignore_patterns("*.lock"))
        self.set_hooks(True)

    def set_hooks(self, present):
        for name in ("post-merge", "post-rewrite"):
            hook = self.repo / ".git/hooks" / name
            if present:
                hook.write_text("#!/bin/sh\nexit 0\n")
            elif hook.exists():
                hook.unlink()

    def git(self, *args, cwd=None):
        return subprocess.run(["git", *args], cwd=str(cwd or self.repo), env=self.env, check=True,
                              text=True, capture_output=True).stdout

    def write(self, rel, text, mode=None):
        path = self.repo / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        if mode:
            path.chmod(mode)
        return path

    def set_manifest(self, *components):
        self.manifest.write_text(json.dumps({"components": list(components)}))

    def dt(self, *args, **env):
        """dt's main() in this process under the test's env and cwd: a fresh interpreter costs more than the
        command. What needs a real process (the shipped entry point, a hook run by git) starts its own."""
        out, err = io.StringIO(), io.StringIO()
        here = os.getcwd()
        with contextlib.ExitStack() as stack:
            stack.enter_context(mock.patch.dict(os.environ, {**self.env, **env}, clear=True))
            stack.enter_context(mock.patch.object(sys, "stdin", io.StringIO()))
            stack.enter_context(contextlib.redirect_stdout(out))
            stack.enter_context(contextlib.redirect_stderr(err))
            os.chdir(self.base)
            try:
                code = load_dt().main(list(args))
            except SystemExit as exit_:  # argparse exits with its status
                code = exit_.code if isinstance(exit_.code, int) else int(exit_.code is not None)
            finally:
                os.chdir(here)
        return subprocess.CompletedProcess(["dt", *args], code, out.getvalue(), err.getvalue())

    def plan(self, **env):
        result = self.dt("--json", **env)
        self.assertIn(result.returncode, (0, 1), result.stderr)
        data = json.loads(result.stdout)
        return {c["id"]: c for c in data["components"]}, data

    def stamp(self, *ids, **env):
        """Write a ledger that records the current hash as applied (and activated, when needed)."""
        by_id, _ = self.plan(**env)
        entries = {}
        for cid in ids:
            h = by_id[cid]["current_hash"]
            entries[cid] = {"applied": {"hash": h, "commit": "x", "at": "t"}}
            if by_id[cid]["activate"]["kind"] != "none":
                entries[cid]["activated"] = {"hash": h, "at": "t"}
        self.write_ledger({"schema": 1, "repo": str(self.repo), "components": entries})

    def write_ledger(self, data):
        self.state.parent.mkdir(parents=True, exist_ok=True)
        self.state.write_text(json.dumps(data))

    def states(self, **env):
        by_id, _ = self.plan(**env)
        return {cid: c["state"] for cid, c in by_id.items()}

    def assert_manifest_rejected(self, needle, *components):
        self.set_manifest(*components)
        result = self.dt("--json")
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertIn(needle, result.stderr)

    def up(self, *args, **env):
        return self.dt("up", *args, DT_NOW=NOW, **env)
