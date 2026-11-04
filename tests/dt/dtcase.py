"""Shared setup for the dt tests: a fixture git repo, a throwaway HOME, a hand-written ledger, and
tools/dt.py run as a subprocess against them, so nothing touches the real machine.
"""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DT = ROOT / "tools/dt.py"
CORE = ROOT / "tools/dt_core.py"
THIS_PLATFORM = {"darwin": "mac", "linux": "linux"}.get(sys.platform, sys.platform)
# What the git hook runs: python itself failing (missing file) must still end as one line, exit 0.
HOOK_CMD = 'python3 -B "$1" --hook || echo "dt: hook failed, run dt"; exit 0'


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
    sys.path.insert(0, str(ROOT / "tools"))
    try:
        import dt
    finally:
        sys.path.remove(str(ROOT / "tools"))
    return dt



class DtCase(unittest.TestCase):
    def setUp(self):
        self.assertTrue(DT.exists(), "tools/dt.py not found")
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
        self.repo.mkdir()
        self.git("init", "-q", "-b", "main")
        self.git("config", "user.email", "t@example.com")
        self.git("config", "user.name", "t")
        for rel in ("a/one.txt", "b/two.txt", "c/three.txt"):
            self.write(rel, rel + "\n")
        self.git("add", ".")
        self.git("commit", "-q", "-m", "init")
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
        return subprocess.run([sys.executable, "-B", str(DT), *args], cwd=str(self.base), stdin=subprocess.DEVNULL,
                              env={**self.env, **env}, text=True, capture_output=True)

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


    # ---- dt up (T-3) ----

    def up(self, *args, **env):
        return self.dt("up", *args, DT_NOW=NOW, **env)
