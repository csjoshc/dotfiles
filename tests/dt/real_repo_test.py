"""dt against a copy of this repo's real components.json, a seeded HOME and stub commands."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import pytest
from dtcase import ROOT

# The class setup runs bootstrap.sh --fix-links on a copy of this checkout.
pytestmark = pytest.mark.e2e

ANY_STATE = {"ok", "skip"}


def copy_checkout(dst: Path) -> None:
    """Copy what git would see of this checkout (tracked and untracked, not ignored), then commit it."""
    listing = subprocess.run(["git", "ls-files", "-co", "--exclude-standard", "-z"], cwd=ROOT, check=True,
                             capture_output=True).stdout
    for rel in filter(None, listing.decode().split("\0")):
        src = ROOT / rel
        if not (src.exists() or src.is_symlink()):
            continue  # deleted but still in the index
        (dst / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst / rel, follow_symlinks=False)
    env = {**os.environ, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}
    for args in (["init", "-q", "-b", "main"], ["add", "-A"],
                 ["-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false", "commit", "-qm", "copy"]):
        subprocess.run(["git", *args], cwd=dst, env=env, check=True, capture_output=True)


def copy_home(src: Path, dst: Path) -> None:
    """Copy the home at `src` to `dst`, renaming `src`'s path in its links and files to `dst`'s.

    The harness keys hold absolute home paths; renamed, the copy is byte for byte what applying the
    harness at `dst` writes, without the second of apply.py it costs.
    """
    shutil.copytree(src, dst, symlinks=True)
    old, new = str(src), str(dst)
    for d, dirs, files in os.walk(dst):
        for path in (Path(d, name) for name in dirs + files):
            if path.is_symlink():
                target = os.readlink(path)
                if old in target:
                    path.unlink()
                    path.symlink_to(target.replace(old, new))
            elif path.is_file():
                data = path.read_bytes()
                if old.encode() in data:
                    st = path.stat()
                    path.write_bytes(data.replace(old.encode(), new.encode()))
                    os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns))


@unittest.skipUnless(sys.platform == "darwin", "the seeded HOME and stubs model a Mac; Linux and WSL: "
                     "dt_platform_test.py WslReport; Windows: windows/tests/run.ps1")
class RealRepoTests(unittest.TestCase):
    """dt against a copy of this repo's real components.json, a seeded HOME and stub commands.

    Nothing here touches the real machine: HOME, state, apps dir and every command that talks to the
    system (brew, defaults, dscl, omp, the skills sync) are throwaway stubs.
    """

    @classmethod
    def setUpClass(cls):
        cls._temp = tempfile.TemporaryDirectory(prefix="dtreal-")
        cls.base = Path(cls._temp.name).resolve()
        cls.repo = cls.base / "repo"
        cls.repo.mkdir()
        copy_checkout(cls.repo)
        for name in ("post-merge", "post-rewrite"):  # installed, so the header stays "dirty: N"
            (cls.repo / ".git/hooks" / name).write_text("#!/bin/sh\nexit 0\n")
        cls.bin = cls.base / "bin"
        cls.bin.mkdir()
        (cls.bin / "python3").symlink_to(sys.executable)
        cls.stub(cls.bin, "brew", 'if [ "$1" = bundle ] && [ "$2" != check ]; then touch "$DT_TEST_BREW_MARK"; fi; exit 0')
        cls.stub(cls.bin, "code", "exit 0")
        cls.stub(cls.bin, "defaults", "echo 0")
        cls.stub(cls.bin, "dscl", 'echo "NFSHomeDirectory: $HOME"')
        cls.stub(cls.bin, "omp", f'[ "$1" = --version ] && {{ echo omp/0.0.0; exit 0; }}\n'
                                 f"exec python3 '{ROOT}/harness/tests/fake_omp.py' \"$@\"")
        # The skills sync talks to the network; its own suite covers it. A stub that passes stands in.
        (cls.repo / "skills/sync/sync.py").write_text("import sys\nsys.exit(0)\n")
        cls.git("-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false", "commit", "-qam", "stub sync")
        cls.homes = cls.base / "homes"
        cls.homes.mkdir()
        cls.seed = cls.homes / "seed"
        (cls.seed / ".local/bin").mkdir(parents=True)
        (cls.seed / ".omp/agent").mkdir(parents=True)
        shutil.copy2(cls.bin / "omp", cls.seed / ".local/bin/omp")
        # An npm-shaped guard (harness finds it by the package.json two levels above the real file)
        # that blocks like the real one when the guard check probes `cc-safety-net hook`.
        package = cls.seed / ".local/lib/node_modules/cc-safety-net"
        (package / "dist/bin").mkdir(parents=True)
        (package / "dist/pi").mkdir()
        (package / "dist/index.js").write_text("\n")  # the opencode and omp plugins link to these
        (package / "dist/pi/index.js").write_text("\n")
        (package / "package.json").write_text('{"name": "cc-safety-net"}\n')
        cls.stub(package / "dist/bin", "cc-safety-net.js", "echo '{\"permissionDecision\":\"deny\"}'")
        (cls.seed / ".local/bin/cc-safety-net").symlink_to("../lib/node_modules/cc-safety-net/dist/bin/cc-safety-net.js")
        build = {**cls.env_for(cls.seed, cls.base / "unused"), "DT_TEST_BREW_MARK": str(cls.base / "brew.mark")}
        subprocess.run(["./bootstrap.sh", "--fix-links"], cwd=cls.repo, env=build, check=True, capture_output=True,
                       stdin=subprocess.DEVNULL)
        # Once for the seed; each test's home is a copy_home of it (the harness reads no per-test variable).
        subprocess.run(["python3", "harness/apply.py", "--profile", "mac"], cwd=cls.repo, env=build, check=True,
                       capture_output=True, stdin=subprocess.DEVNULL)

    @classmethod
    def tearDownClass(cls):
        cls._temp.cleanup()

    @staticmethod
    def stub(directory, name, body):
        path = Path(directory) / name
        path.write_text(f"#!/bin/sh\n{body}\n")
        path.chmod(0o755)

    @classmethod
    def git(cls, *args):
        env = {**os.environ, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}
        return subprocess.run(["git", *args], cwd=cls.repo, env=env, check=True, text=True, capture_output=True).stdout

    @classmethod
    def env_for(cls, home, state):
        # No WEZTERM_CONFIG_FILE: these tests usually run inside WezTerm, which sets it.
        return {"PATH": f"{cls.bin}:/opt/homebrew/bin:/usr/bin:/bin:/usr/sbin:/sbin", "HOME": str(home),
                "USER": os.environ.get("USER", "t"), "DT_STATE": str(state),
                "BOOTSTRAP_APPS_DIR": str(cls.base / "apps"), "GIT_CONFIG_GLOBAL": os.devnull,
                "GIT_CONFIG_NOSYSTEM": "1"}

    def setUp(self):
        self.git("reset", "-q", "--hard")
        self.git("clean", "-fdq")
        self.n = getattr(type(self), "_n", 0) + 1
        type(self)._n = self.n
        # Same depth as the seed home, so its relative links still reach the repo copy.
        self.home = self.homes / f"h{self.n}"
        copy_home(self.seed, self.home)
        self.apps = self.base / f"apps{self.n}"
        self.apps.mkdir()
        self.state = self.base / f"state{self.n}/applied.json"
        self.env = {**self.env_for(self.home, self.state), "BOOTSTRAP_APPS_DIR": str(self.apps),
                    "DT_TEST_BREW_MARK": str(self.base / f"brew{self.n}.mark")}

    def restrict(self, *ids):
        """Plan only these entries of the real manifest: the base-links check alone costs seconds per component."""
        real = json.loads((self.repo / "components.json").read_text())["components"]
        path = self.base / f"manifest{self.n}.json"
        path.write_text(json.dumps({"components": [e for e in real if e["id"] in ids]}))
        self.env["DT_MANIFEST"] = str(path)

    def dt(self, *args, env=None):
        return subprocess.run([sys.executable, "-B", str(self.repo / "tools/dt.py"), *args], cwd=str(self.base),
                              stdin=subprocess.DEVNULL, env={**self.env, **(env or {})}, text=True,
                              capture_output=True)

    def plan(self, env=None):
        result = self.dt("--json", env=env)
        self.assertIn(result.returncode, (0, 1), result.stdout + result.stderr)
        return json.loads(result.stdout)

    def stamp_all(self, env=None):
        """Record every hashable component as applied and activated at its current hash."""
        entries = {}
        for c in self.plan(env)["components"]:
            if c["current_hash"] is None:
                continue
            entries[c["id"]] = {"applied": {"hash": c["current_hash"], "commit": "x", "at": "t"},
                                "activated": {"hash": c["current_hash"], "at": "t"}}
        self.state.parent.mkdir(parents=True, exist_ok=True)
        self.state.write_text(json.dumps({"schema": 1, "repo": str(self.repo), "components": entries}))

    def by_id(self, env=None):
        return {c["id"]: c for c in self.plan(env)["components"]}

    def test_clean_seeded_home_is_ok_or_skip_everywhere(self):
        self.stamp_all()
        result = self.dt("--json")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        bad = {c["id"]: c["state"] for c in json.loads(result.stdout)["components"] if c["state"] not in ANY_STATE}
        self.assertEqual(bad, {})

    def test_a_removed_link_reaches_dt_as_drift(self):
        """lib/check.sh's classes are owned by tests/bootstrap/check_test.py; this row runs one through dt."""
        self.restrict("git")
        (self.home / ".config/git/ignore").unlink()
        self.stamp_all()
        git = self.by_id()["git"]
        self.assertEqual(git["state"], "drift", git["reason"])
        self.assertIn(f"MISSING  {self.home}/.config/git/ignore", git["check_output"])

    def test_uninstalled_app_component_is_skip_on_real_manifest(self):
        self.restrict("iterm2")
        self.assertEqual(self.by_id()["iterm2"]["state"], "skip")
        (self.apps / "iTerm.app").mkdir()
        self.assertNotEqual(self.by_id()["iterm2"]["state"], "skip")

    def test_header_reports_dirty_count(self):
        self.restrict("omp")
        self.assertEqual(self.plan()["dirty"], 0)
        self.assertEqual(self.dt().stdout.splitlines()[0], "dirty: 0")
        (self.repo / "new_one.txt").write_text("x\n")
        (self.repo / "docs/new_two.txt").write_text("x\n")
        (self.repo / "README.md").write_text("edited\n")
        self.assertEqual(self.plan()["dirty"], 3)
        self.assertEqual(self.dt().stdout.splitlines()[0], "dirty: 3")

    def test_real_manifest_brew_is_ask(self):
        self.restrict("brew")
        self.assertEqual(self.by_id()["brew"]["risk"], "ask")
        result = self.dt("up", "brew")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("skipped", result.stdout)
        self.assertFalse(Path(self.env["DT_TEST_BREW_MARK"]).exists(), "brew bundle ran without --yes brew")

    # Notify-only owners.
    NOTIFY_SET = ("vscode", "obsidian", "vaults", "git", "agent-links", "zsh")

    def notify_setup(self):
        self.restrict(*self.NOTIFY_SET)
        self.stamp_all()

    def states(self):
        return {cid: c["state"] for cid, c in self.by_id().items()}

    def tree_snapshot(self):
        snap = {}
        for root in (self.home, self.repo):
            for path in sorted(root.rglob("*")):
                if ".git" in path.parts or not path.is_file() or path.is_symlink():
                    continue
                snap[str(path)] = path.read_bytes()
        return snap

    def test_vscode_edit_marks_only_vscode_changed(self):
        self.notify_setup()
        self.assertEqual(set(self.states().values()), {"ok"})
        (self.repo / "vscode/settings.json").write_text('{"edited": true}\n')
        states = self.states()
        self.assertEqual(states.pop("vscode"), "changed")
        self.assertEqual(set(states.values()), {"ok"}, states)

    def test_notify_only_component_stays_pending_after_up(self):
        self.notify_setup()
        (self.repo / "vscode/settings.json").write_text('{"edited": true}\n')
        result = self.dt("up", "vscode")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("docs/operations.md#agent-assisted-settings-migration", result.stdout)
        comp = self.by_id()["vscode"]
        self.assertEqual(comp["state"], "pending-activation")
        self.assertIn("agent-assisted-settings-migration", comp["hint"])

    def test_activate_records_notify_only_without_writing(self):
        self.notify_setup()
        (self.repo / "vscode/settings.json").write_text('{"edited": true}\n')
        self.dt("up", "vscode")
        before = self.tree_snapshot()
        result = self.dt("up", "--activate", "vscode")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self.by_id()["vscode"]["state"], "ok")
        self.assertEqual(self.tree_snapshot(), before, "activation wrote a file outside the ledger")

    def test_obsidian_edit_marks_obsidian_changed(self):
        self.notify_setup()
        vaults_before = self.by_id()["vaults"]
        (self.repo / "obsidian/community-plugins.json").write_text('["edited"]\n')
        by_id = self.by_id()
        self.assertEqual(by_id["obsidian"]["state"], "changed")
        self.assertIn("--add-vault", by_id["obsidian"]["hint"])
        self.assertEqual(by_id["vaults"]["check_output"], vaults_before["check_output"])
        self.assertEqual(by_id["vaults"]["state"], vaults_before["state"])

    def test_common_sh_edit_marks_link_owners(self):
        self.notify_setup()
        with open(self.repo / "lib/common.sh", "a") as fh:
            fh.write("# edited\n")
        states = self.states()
        self.assertEqual((states["git"], states["agent-links"], states["vscode"]), ("changed", "changed", "ok"))

    def test_dt_link_installed_by_fix_links_resolves_repo(self):
        link = self.home / ".local/bin/dt"
        self.assertTrue(link.is_symlink(), "bootstrap --fix-links did not link dt")
        self.assertEqual(link.resolve(), (self.repo / "tools/dt.py").resolve())
        self.restrict("omp")
        env = {k: v for k, v in self.env.items() if k != "DT_REPO"}
        result = subprocess.run([str(link), "--json"], cwd=str(self.base), env=env, stdin=subprocess.DEVNULL,
                                text=True, capture_output=True)
        self.assertIn(result.returncode, (0, 1), result.stdout + result.stderr)
        self.assertEqual(json.loads(result.stdout)["repo"], str(self.repo.resolve()))

    def test_bootstrap_reminder_names_missing_dt_hook(self):
        def reminder():
            out = subprocess.run(["./bootstrap.sh", "--dry-run"], cwd=self.repo, env=self.env, text=True,
                                 stdin=subprocess.DEVNULL, capture_output=True)
            return out.stdout + out.stderr
        self.assertNotIn("dt post-merge", reminder())
        (self.repo / ".git/hooks/post-rewrite").unlink()
        try:
            text = reminder()
        finally:
            (self.repo / ".git/hooks/post-rewrite").write_text("#!/bin/sh\nexit 0\n")
        self.assertRegex(text, r"dt post-merge.*\./bootstrap\.sh --git-hooks")


if __name__ == "__main__":
    unittest.main()
