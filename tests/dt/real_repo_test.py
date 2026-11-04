"""dt against a copy of this repo's real components.json, a seeded HOME and stub commands."""
import json
import os
import re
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

STATUS_CLASSES = ROOT / "tests/dt/dt_status_classes.json"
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
        shutil.copytree(self.seed, self.home, symlinks=True)
        self.apps = self.base / f"apps{self.n}"
        self.apps.mkdir()
        self.state = self.base / f"state{self.n}/applied.json"
        self.env = {**self.env_for(self.home, self.state), "BOOTSTRAP_APPS_DIR": str(self.apps),
                    "DT_TEST_BREW_MARK": str(self.base / f"brew{self.n}.mark")}
        # The harness keys hold absolute home paths, so they are written per home, not copied.
        subprocess.run(["python3", "harness/apply.py", "--profile", "mac"], cwd=self.repo, env=self.env, check=True,
                       capture_output=True, stdin=subprocess.DEVNULL)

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

    # AC-1
    def test_real_manifest_validates(self):
        result = self.dt("--json")
        self.assertNotEqual(result.returncode, 2, result.stderr)
        self.assertGreaterEqual(len(json.loads(result.stdout)["components"]), 20)

    def test_clean_seeded_home_is_ok_or_skip_everywhere(self):
        self.stamp_all()
        result = self.dt("--json")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        bad = {c["id"]: c["state"] for c in json.loads(result.stdout)["components"] if c["state"] not in ANY_STATE}
        self.assertEqual(bad, {})

    # AC-8
    def test_uninstalled_app_component_is_skip_on_real_manifest(self):
        self.restrict("iterm2")
        self.assertEqual(self.by_id()["iterm2"]["state"], "skip")
        (self.apps / "iTerm.app").mkdir()
        self.assertNotEqual(self.by_id()["iterm2"]["state"], "skip")

    # AC-11
    def test_header_reports_dirty_count(self):
        self.restrict("omp")
        self.assertEqual(self.plan()["dirty"], 0)
        self.assertEqual(self.dt().stdout.splitlines()[0], "dirty: 0")
        (self.repo / "new_one.txt").write_text("x\n")
        (self.repo / "docs/new_two.txt").write_text("x\n")
        (self.repo / "README.md").write_text("edited\n")
        self.assertEqual(self.plan()["dirty"], 3)
        self.assertEqual(self.dt().stdout.splitlines()[0], "dirty: 3")

    # AC-12
    def test_real_manifest_brew_is_ask(self):
        self.restrict("brew")
        self.assertEqual(self.by_id()["brew"]["risk"], "ask")
        result = self.dt("up", "brew")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("skipped", result.stdout)
        self.assertFalse(Path(self.env["DT_TEST_BREW_MARK"]).exists(), "brew bundle ran without --yes brew")

    # T-4c
    def test_real_repo_lint_passes(self):
        result = self.dt("lint")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    # T-4d: notify-only owners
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

    # AC-13
    def test_real_manifest_argv_scripts_inside_owns(self):
        manifest = json.loads((self.repo / "components.json").read_text())["components"]
        sys.path.insert(0, str(ROOT / "tools"))
        try:
            import dt_core
        finally:
            sys.path.remove(str(ROOT / "tools"))
        tracked = set(self.git("ls-files").splitlines())
        checked = 0
        for entry in manifest:
            if not entry["owns"]:
                continue
            for key in ("check", "apply"):
                for arg in entry.get(key) or []:
                    rel = os.path.normpath(arg)
                    # lib/check.sh is the shared dispatcher, owned by no single component (T-4c lint exempts it).
                    if rel in tracked and rel != "lib/check.sh":
                        checked += 1
                        self.assertTrue(dt_core.owned_files([rel], entry["owns"]),
                                        f"{entry['id']} {key} runs {rel}, outside owns {entry['owns']}")
        self.assertGreaterEqual(checked, 8)

    def test_runtime_files_a_component_ships_or_runs_are_owned_by_it(self):
        """A file outside owns never marks its component changed: the gap lint cannot see."""
        manifest = {e["id"]: e for e in json.loads((self.repo / "components.json").read_text())["components"]}
        sys.path.insert(0, str(ROOT / "tools"))
        try:
            import dt_core
        finally:
            sys.path.remove(str(ROOT / "tools"))

        def assert_owned(cid, rel):
            self.assertTrue((self.repo / rel).exists(), rel)
            self.assertTrue(dt_core.owned_files([rel], manifest[cid]["owns"]), f"{cid} does not own {rel}")

        conf = (self.repo / "wezterm/tmux/tmux.conf").read_text()
        wsl_run = set(re.findall(r'BOOTSTRAP_WSL/([\w.-]+)', conf))
        self.assertGreaterEqual(len(wsl_run), 5)
        for name in wsl_run | {"project_label.py", "tmux.conf"}:  # bar.py imports project_label
            assert_owned("wezterm-tmux", f"wsl/{name}")
        for name in re.findall(r'wsl/([\w.-]+\.py)', (self.repo / "wezterm/lib/panes.lua").read_text()):
            assert_owned("wezterm-lib", f"wsl/{name}")
        shipped = re.findall(r'\$HERE/\.\./wsl/|lib/([\w]+\.py)', (self.repo / "iterm2/install.sh").read_text())
        for name in {n for n in shipped if n and (self.repo / "wsl" / n).exists()}:
            assert_owned("iterm2", f"wsl/{name}")

    # AC-9, AC-10
    def classes(self):
        return json.loads(STATUS_CLASSES.read_text())

    def test_status_class_mapping_covers_components(self):
        ids = {c["id"] for c in json.loads((ROOT / "components.json").read_text())["components"]}
        mapped = self.classes()
        for row in mapped:
            if row["component"] is not None:
                self.assertIn(row["component"], ids, row["old_class"])
            self.assertIn(row["fixture"], FIXTURES, row["old_class"])
        words = set(re.findall(r'echo "([A-Z]{3,})\s', (ROOT / "lib/status.sh").read_text()))
        words |= set(re.findall(r'echo "pack [^"]* ([A-Z]{3,}) ', (ROOT / "lib/packs.sh").read_text()))
        self.assertTrue({"BROKEN", "WRONG", "REPLACED", "MISSING", "SHADOW", "LONG", "BUILD", "DRIFT"} <= words, words)
        known = {w for row in mapped for w in row["old_class"].split()}
        self.assertEqual(sorted(words - known), [], "problem line classes with no mapping in dt_status_classes.json")

    def test_every_old_status_line_class_is_reported(self):
        for row in self.classes():
            with self.subTest(row["old_class"]):
                self.setUp()  # fresh repo copy and home per class
                self.restrict(row["component"] or "omp")
                extra = FIXTURES[row["fixture"]](self) or {}
                self.stamp_all(extra)
                result = self.plan(extra)
                if row["component"] is None:
                    self.assertGreater(result["dirty"], 0)
                    continue
                comp = {c["id"]: c for c in result["components"]}[row["component"]]
                self.assertEqual(comp["state"], row["state"], comp["reason"])
                self.assertIn(row["output"], comp["check_output"])


def fix_broken(t):
    shutil.rmtree(t.repo / "nvim")


def fix_wrong(t):
    link = t.home / ".config/wezterm/wezterm.lua"
    link.unlink()
    link.symlink_to("/nowhere/wezterm.lua")


def fix_replaced(t):
    (t.home / ".zshrc").unlink()
    (t.home / ".zshrc").write_text("# mine\n")


def fix_missing(t):
    (t.home / ".config/git/ignore").unlink()


def fix_clean(t):
    return {}


def fix_shadow_file(t):
    (t.home / ".wezterm.lua").write_text("return {}\n")


def fix_shadow_env(t):
    return {"WEZTERM_CONFIG_FILE": "/elsewhere.lua"}


def fix_dirty(t):
    (t.repo / "untracked.txt").write_text("x\n")


def fix_long(t):
    with open(t.repo / "agents/AGENTS.md", "a") as fh:
        fh.writelines(f"- filler {i}\n" for i in range(120))


def fix_brew_shadow(t):
    if not any(Path(p).is_dir() for p in ("/opt/homebrew/opt/gh/bin", "/usr/local/opt/gh/bin")):
        t.skipTest("brew shadow needs Homebrew gh")
    other = t.base / f"shadow{t.n}"
    other.mkdir()
    RealRepoTests.stub(other, "gh", "exit 0")
    return {"PATH": f"{other}:{t.env['PATH']}"}


def fix_build(t):
    RealRepoTests.stub(t.bin.parent, "wez-other", 'echo "wezterm 20990101-000000-deadbeef"')
    return {"WEZTERM_APP": str(t.base / "wez-other")}


def fix_pack_missing(t):
    packs = t.base / f"packs{t.n}"
    packs.mkdir()
    (packs / "50-gone").symlink_to(t.base / "no-such-pack")
    return {"BOOTSTRAP_PACKS_DIR": str(packs)}


def fix_vault_missing(t):
    vaults = t.base / f"vaults{t.n}"
    vaults.mkdir()
    (vaults / "gone").symlink_to(t.base / "no-such-vault")
    return {"BOOTSTRAP_VAULTS_DIR": str(vaults)}


def fix_app_installed(name):
    def fixture(t):
        (t.apps / name).mkdir()
    return fixture


def fix_omp_broken(t):
    RealRepoTests.stub(t.home / ".local/bin", "omp", "exit 127")


def fix_defaults(t):
    other = t.base / f"defaults{t.n}"
    other.mkdir()
    RealRepoTests.stub(other, "defaults", "echo 1")
    return {"PATH": f"{other}:{t.env['PATH']}"}


def fix_skills(t):
    (t.repo / "skills/sync/sync.py").write_text("import sys\nprint('conflict x')\nsys.exit(1)\n")


def fix_harness(t):
    path = t.home / ".claude/settings.json"
    data = json.loads(path.read_text())
    data["permissions"]["deny"] = []
    path.write_text(json.dumps(data))


def fix_guard_broken(t):
    (t.home / ".local/bin/cc-safety-net").unlink()
    t.stub(t.home / ".local/bin", "cc-safety-net", "exit 127")


FIXTURES = {
    "guard-broken": fix_guard_broken,
    "broken-link": fix_broken, "wrong-link": fix_wrong, "replaced-link": fix_replaced, "missing-link": fix_missing,
    "clean-links": fix_clean, "wezterm-lua-in-home": fix_shadow_file, "foreign-config-env": fix_shadow_env,
    "uncommitted-file": fix_dirty, "long-agents-md": fix_long, "shadowing-gh": fix_brew_shadow,
    "other-wezterm-build": fix_build, "pack-folder-gone": fix_pack_missing, "vault-folder-gone": fix_vault_missing,
    "iterm-installed-unconfigured": fix_app_installed("iTerm.app"),
    "warp-installed-unconfigured": fix_app_installed("Warp.app"),
    "omp-broken": fix_omp_broken, "defaults-not-false": fix_defaults, "skills-audit-fails": fix_skills,
    "deny-list-removed": fix_harness,
}


if __name__ == "__main__":
    unittest.main()
