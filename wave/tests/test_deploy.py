"""Real Git and filesystem checks for immutable trial runtime deployment."""

import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SOURCE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SOURCE))
spec = importlib.util.spec_from_file_location("wave_deploy", SOURCE / "deploy.py")
assert spec and spec.loader
deploy = importlib.util.module_from_spec(spec)
spec.loader.exec_module(deploy)


class DeployTests(unittest.TestCase):
    def git(self, root, *args):
        return subprocess.run(["git", "-C", str(root), *args], check=True, capture_output=True,
                              text=True, timeout=15).stdout.strip()

    def test_snapshot_uses_committed_dependency_closure_and_is_reusable(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            repo, output = root / "repo", root / "trial snapshots"
            repo.mkdir()
            self.git(repo, "init")
            for name in deploy.REQUIRED:
                target = repo / name
                target.parent.mkdir(exist_ok=True, parents=True)
                target.write_text("# committed runtime\n")
            self.git(repo, "add", ".")
            self.git(repo, "-c", "user.name=Test", "-c", "user.email=test@example.invalid", "commit", "-m", "runtime")
            commit = self.git(repo, "rev-parse", "HEAD")
            self.assertEqual(deploy.deploy(repo, output, dry_run=True), output / commit)
            self.assertFalse(output.exists())
            snapshot = deploy.deploy(repo, output)
            self.assertEqual(snapshot, output / commit)
            self.assertEqual((snapshot / "wave/runtime.py").read_text(), "# committed runtime\n")
            manifest = json.loads((snapshot / "manifest.json").read_text())
            self.assertEqual(manifest["source_commit"], commit)
            self.assertIn("wsl/terminal_target.py", manifest["files"])
            self.assertEqual(deploy.deploy(repo, output), snapshot)
            (repo / "wave/runtime.py").write_text("# uncommitted change\n")
            with self.assertRaisesRegex(ValueError, "uncommitted"):
                deploy.deploy(repo, output)
            self.assertEqual((snapshot / "wave/runtime.py").read_text(), "# committed runtime\n")
            self.git(repo, "restore", "wave/runtime.py")
            (snapshot / "wave/runtime.py").write_text("# tampered snapshot\n")
            with self.assertRaisesRegex(ValueError, "snapshot changed"):
                deploy.deploy(repo, output)


if __name__ == "__main__":
    unittest.main()
