"""dt's process and checkout boundaries, exercised with real native commands."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from dtcase import ROOT, load_dt, real_manifest

dt = load_dt()


class NativeLinuxRouting(unittest.TestCase):
    def test_wsl_components_skip_on_native_linux(self):
        entries = {e["id"]: e for e in dt.dt_core.validate_manifest(real_manifest(), shared_scripts=dt.SHARED_SCRIPTS)}
        with mock.patch.object(dt.host_platform, "current_host", return_value={"host": "linux", "runtime": "linux"}):
            for name in ("wsl-base", "herdr-runtime"):
                with self.subTest(name=name):
                    result = dt.observe_entry(entries[name], ".", True, lambda: [])
                    self.assertIn("platform linux", result["skip"])

    def test_shared_components_remain_available_on_native_linux(self):
        entries = {e["id"]: e for e in dt.dt_core.validate_manifest(real_manifest(), shared_scripts=dt.SHARED_SCRIPTS)}
        for name in ("skills", "gh-guard", "secrets", "vaults"):
            with self.subTest(name=name):
                self.assertIn("linux", entries[name]["platforms"])

class CheckoutBoundary(unittest.TestCase):
    def test_ledger_naming_linked_worktree_cannot_authorize_apply(self):
        with tempfile.TemporaryDirectory(prefix="dt checkout ") as temporary:
            root = Path(temporary)
            primary, linked = root / "primary", root / "linked"
            state, manifest = root / "applied.json", root / "manifest.json"
            env = {**os.environ, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1",
                   "DT_REPO": str(linked), "DT_STATE": str(state), "DT_MANIFEST": str(manifest)}
            subprocess.run(["git", "init", "-q", str(primary)], check=True, env=env)
            subprocess.run(["git", "-c", "user.name=Test", "-c", "user.email=test@example.com", "-C", str(primary),
                            "commit", "-qm", "fixture", "--allow-empty"], check=True, env=env)
            subprocess.run(["git", "-C", str(primary), "worktree", "add", "-q", "--detach", str(linked)],
                           check=True, env=env)
            manifest.write_text('{"components": []}', encoding="utf-8")
            state.write_text(json.dumps({"schema": 1, "repo": str(linked), "components": {}}), encoding="utf-8")
            # boundary reason: the real entry point must refuse to apply from a linked worktree
            result = subprocess.run([sys.executable, "-B", str(ROOT / "utils/tools/dt.py"), "up"],
                                    env=env, capture_output=True, text=True, timeout=15)
            self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
            self.assertIn("linked worktree", result.stderr)


class InstalledProbe(unittest.TestCase):
    """Only a clean silent refusal reads as not-installed; a probe that timed out or printed anything
    (a hanging source, a usage error, could not run) is unknown, never a silent skip."""

    def entry(self, owns):
        return {"id": "probe-row", "platforms": [dt.host_platform.current_host()["runtime"]],
                "installed": ["probe"], "owns": owns, "check": None}

    def test_clean_absence_skips_but_a_failed_probe_is_unknown(self):
        ledger = {"status": "ok", "repo": ".", "components": {}}
        shapes = [
            ({"ok": False, "timed_out": False, "output": ""}, "skip"),
            ({"ok": False, "timed_out": True, "output": ""}, "unknown"),
            ({"ok": False, "timed_out": False, "output": "could not run probe: no such file"}, "unknown"),
            ({"ok": False, "timed_out": False, "output": "usage: probe <name>\n"}, "unknown"),
        ]
        for owns in (["probe/**"], []):
            entry = self.entry(owns)
            for result, state in shapes:
                with self.subTest(owns=owns, result=result):
                    with mock.patch.object(dt, "run", return_value=result):
                        obs = dt.observe_entry(entry, ".", True, lambda: [])
                    self.assertEqual(dt.dt_core._classify(entry, ledger, ".", obs)[0], state)
                    if state == "skip":
                        self.assertEqual(obs, {"skip": "not installed on this machine"})
                    else:
                        self.assertNotIn("skip", obs)
                        self.assertIn("error", obs)
        with mock.patch.object(dt, "run", return_value={"ok": True, "timed_out": False, "output": ""}):
            self.assertEqual(dt.observe_entry(self.entry([]), ".", True, lambda: []), {})


if __name__ == "__main__":
    unittest.main()
