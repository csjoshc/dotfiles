"""The WSL host's dt report, run inside WSL: the Linux base it links and the runtime components it finds."""
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "utils/tools"))
import dt  # noqa: E402


def load_impact():
    """test-impact's checkout copy helpers. impact.py imports fcntl, so only a Linux test may load it."""
    spec = importlib.util.spec_from_file_location("impact", ROOT / "lib/tools/impact.py")  # link-ok: base package owns the repository tooling
    assert spec and spec.loader
    impact = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(impact)
    return impact


def real_manifest():
    # DT_MANIFEST is dropped so the checkout's own manifest (fragments merged) is what loads.
    with mock.patch.dict(os.environ, {k: v for k, v in os.environ.items() if k != "DT_MANIFEST"}, clear=True):
        return dt.load_manifest_data(str(ROOT))


@unittest.skipUnless(sys.platform == "linux", "requires Linux; Windows gate uses real wsl.exe")
@unittest.skipIf(os.environ.get("TESTS_FAST") == "1", "native WSL report checks run in the WSL suite")
class WslReport(unittest.TestCase):
    def report_env(self, home, manifest, path):
        env = {
            "HOME": str(home), "PATH": path, "DT_MANIFEST": str(manifest),
            "XDG_CONFIG_HOME": str(home / ".config"), "XDG_STATE_HOME": str(home / ".local/state"),
            "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1", "PYTHONDONTWRITEBYTECODE": "1",
        }
        # The container has a native kernel but exercises the WSL adapter.
        (home / "sitecustomize.py").write_text(
            "import os; u = os.uname(); "
            "os.uname = lambda: os.uname_result((u.sysname, u.nodename, 'microsoft-WSL2', "
            "u.version, u.machine))\n")
        env["PYTHONPATH"] = str(home)
        return env

    def test_linked_command_checks_linux_base_and_reports_missing_runtime_link(self):
        with tempfile.TemporaryDirectory(prefix="dt Linux home ") as temporary:
            home = Path(temporary)
            manifest = home / "dt-fixture.json"
            env = self.report_env(home, manifest, os.environ["PATH"])
            registry = real_manifest()
            names = {"windows-host", "wsl-base", "wsl-harness"}
            manifest.write_text(json.dumps({"components": [c for c in registry["components"] if c["id"] in names]}),
                                encoding="utf-8")
            install = ('set -euo pipefail; REPO=$1; DRY=0; STAMP=test; INCOMPLETE=0; '
                       'GITCONFIG_SRC=$REPO/git/gitconfig; PACKS_LIB=$REPO/utils/lib/packs.sh; '
                       'source "$REPO/lib/shell/common.sh"; source "$REPO/linux/wsl/shell.sh"; wsl_configure_base; '  # link-ok: base package owns the shared shell library
                       'link_to "$REPO/utils/tools/dt.py" "$HOME/.local/bin/dt" backup')
            subprocess.run(["bash", "-c", install, "dt", str(ROOT)], env=env, check=True, capture_output=True)
            dt_link = home / ".local/bin/dt"
            self.assertTrue(dt_link.is_symlink())
            (home / ".config/git/ignore").unlink()
            result = subprocess.run([str(dt_link), "--json"], env={**env, "PYTHONDONTWRITEBYTECODE": "1"},
                                    cwd=home, capture_output=True, text=True, timeout=20)
            self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
            plan = json.loads(result.stdout)
            self.assertEqual(plan["repo"], str(ROOT))
            components = {c["id"]: c for c in plan["components"]}
            self.assertEqual(components["windows-host"]["state"], "skip")
            self.assertIsNotNone(components["wsl-base"]["current_hash"])
            self.assertIn(f"DRIFT    {home}/.config/git/ignore", components["wsl-base"]["check_output"])
            self.assertEqual(components["wsl-harness"]["state"], "unknown")
            self.assertFalse((home / ".local/state/dotfiles/applied.json").exists())

    def test_runtime_components_report_against_the_real_distro(self):
        """Report Python tooling and the Herdr prerequisite."""
        impact = load_impact()
        with tempfile.TemporaryDirectory(prefix="dt Linux home ") as temporary:
            home = Path(temporary)
            repo = home / "checkout"
            impact.copy_checkout(ROOT, repo)
            subprocess.run(["git", "init", "-q", "-b", "main", str(repo)], check=True, capture_output=True)
            subprocess.run(["git", "-C", str(repo), "add", "-Af"], check=True, capture_output=True)
            subprocess.run(["git", "-C", str(repo), "-c", "user.name=test", "-c", "user.email=test@localhost",
                            "-c", "core.hooksPath=/dev/null", "commit", "-qm", "fixture"], check=True, capture_output=True)
            impact.mark_unread(ROOT, repo)
            manifest = home / "dt-fixture.json"
            env = self.report_env(home, manifest, "/usr/bin:/bin")
            registry = real_manifest()
            names = {"python-tooling", "herdr-runtime"}
            manifest.write_text(json.dumps({"components": [c for c in registry["components"] if c["id"] in names]}),
                                encoding="utf-8")
            install = ('set -euo pipefail; REPO=$1; DRY=0; STAMP=test; INCOMPLETE=0; '
                       'GITCONFIG_SRC=$REPO/git/gitconfig; PACKS_LIB=$REPO/utils/lib/packs.sh; '
                       'source "$REPO/lib/shell/common.sh"; source "$REPO/linux/wsl/shell.sh"; wsl_configure_base; '
                       'link_to "$REPO/utils/tools/dt.py" "$HOME/.local/bin/dt" backup')
            subprocess.run(["bash", "-c", install, "dt", str(repo)], env=env, check=True, capture_output=True)
            dt_link = home / ".local/bin/dt"
            env["PYTHONDONTWRITEBYTECODE"] = "1"

            def plan():
                result = subprocess.run([str(dt_link), "--json"], env=env, cwd=home,
                                        capture_output=True, text=True, timeout=30)
                self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
                return {c["id"]: c for c in json.loads(result.stdout)["components"]}

            components = plan()
            self.assertEqual(components["python-tooling"]["state"], "unknown")
            # No herdr on PATH: dt names the missing check and the manual remedy (BOM.md).
            self.assertEqual(components["herdr-runtime"]["state"], "drift")
            self.assertIn("herdr", components["herdr-runtime"]["check_output"])
            self.assertIn("upstream instructions", components["herdr-runtime"]["hint"])

            # On Linux apply only re-runs the check (issue #293: dt up downloads nothing), then ok.
            result = subprocess.run([str(dt_link), "up", "python-tooling", "--yes", "python-tooling"],
                                    env=env, cwd=home, capture_output=True, text=True, timeout=30)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertEqual(plan()["python-tooling"]["state"], "ok")
            impact.report_reads(ROOT, repo)


if __name__ == "__main__":
    unittest.main()
