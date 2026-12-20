"""dt against a copy of this repo's real components.json, a seeded HOME and stub commands."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from collections.abc import Callable
from pathlib import Path

import freebuff_stub
import pytest
from dtcase import ROOT, real_manifest
from shared_tree import build_once_for, clone_renamed

sys.path.insert(0, str(ROOT / "linux/tests/fixtures"))  # link-ok: the shared doubles live with the Linux layer tests
import mwg_stub  # noqa: E402
from skills_stub import STUB_SKILL, install_step, pin_stub_skill, pinned  # noqa: E402  # link-ok: the shared doubles live with the Linux layer tests

# The class setup runs utils/lib/admin.sh fix-links on a copy of this checkout.
pytestmark = pytest.mark.e2e

ANY_STATE = {"ok", "skip"}
# Built on the machine by `dt up`, outside the repo, so a freshly seeded home has none of them.
BUILT_BY_DT_UP = ("av-client", "av-runtime")


def copy_checkout(dst: Path) -> None:
    """Copy what git would see of this checkout (tracked and untracked, not ignored), pin the stub skill
    in place of the real install, then commit it."""
    listing = subprocess.run(["git", "ls-files", "-co", "--exclude-standard", "-z"], cwd=ROOT, check=True,
                             capture_output=True).stdout
    for rel in filter(None, listing.decode().split("\0")):
        src = ROOT / rel
        if not (src.exists() or src.is_symlink()):
            continue  # deleted but still in the index
        (dst / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst / rel, follow_symlinks=False)
    pin_stub_skill(dst)
    env = {**os.environ, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}
    for args in (["init", "-q", "-b", "main"], ["add", "-A"],
                 ["-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false", "commit", "-qm", "copy"]):
        subprocess.run(["git", *args], cwd=dst, env=env, check=True, capture_output=True)


def stub(directory, name, body):
    path = Path(directory) / name
    path.write_text(f"#!/bin/sh\n{body}\n")
    path.chmod(0o755)


def git(repo, *args):
    env = {**os.environ, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}
    return subprocess.run(["git", *args], cwd=repo, env=env, check=True, text=True, capture_output=True).stdout


def env_for(base, home, state):
    # No WEZTERM_CONFIG_FILE: these tests usually run inside WezTerm, which sets it.
    return {"PATH": f"{base / 'bin'}:/opt/homebrew/bin:/usr/bin:/bin:/usr/sbin:/sbin", "HOME": str(home),
            "USER": os.environ.get("USER", "t"), "DT_STATE": str(state),
            "BOOTSTRAP_APPS_DIR": str(base / "apps"), "GIT_CONFIG_GLOBAL": os.devnull,
            "GIT_CONFIG_NOSYSTEM": "1"}


def build_seed(base: Path) -> None:
    """The checkout copy, stubs and bootstrapped, harness-applied seed home that every worker clones.

    Built once per run (`build_once`); the checkout copy names no path under `base`, so a clone skips it.
    """
    repo = base / "repo"
    repo.mkdir()
    copy_checkout(repo)
    for name in pinned(repo):  # installed, as skills/skills.sh apply leaves a machine
        (repo / "skills" / name).mkdir()
        (repo / "skills" / name / "SKILL.md").write_text(STUB_SKILL)
    for name in ("post-merge", "post-rewrite"):  # installed, so the header stays "dirty: N"
        (repo / ".git/hooks" / name).write_text("#!/bin/sh\nexit 0\n")
    # A clone has new inodes and ctimes; without these its first status re-reads every file.
    git(repo, "config", "core.checkStat", "minimal")
    git(repo, "config", "core.trustCtime", "false")
    bin_dir = base / "bin"
    bin_dir.mkdir()
    (bin_dir / "python3").symlink_to(sys.executable)
    # The check reads (`bundle check`, `bundle list`); any other `bundle` call is the apply.
    stub(bin_dir, "brew", 'case "$1 $2" in "bundle check"|"bundle list") ;; bundle*) touch "$DT_TEST_BREW_MARK" ;; esac; exit 0')
    stub(bin_dir, "code", "exit 0")
    # freebuff's --check asks npm for the newest due release; the seed's 0.0.1 is stale against the real
    # registry on a networked machine, so the view answers only the stub release (old enough, not newer).
    stub(bin_dir, "npm", 'case "$1 $2" in "view freebuff") echo \'{"0.0.1":"2020-01-01T00:00:00.000Z"}\' ;; *) exit 0 ;; esac')
    stub(bin_dir, "defaults", "echo 0")
    stub(bin_dir, "dscl", 'echo "NFSHomeDirectory: $HOME"')
    stub(bin_dir, "modern-web-guidance", mwg_stub.body())
    stub(bin_dir, "omp", f'[ "$1" = --version ] && {{ echo omp/0.0.0; exit 0; }}\n'
                         f"exec python3 '{ROOT}/harness/tests/fake_omp.py' \"$@\"")
    # skills/skills.sh drives skillshare, which would link the seed home's roots; the stub reports every
    # target in sync, writes the stub skill on `install` (bin/ and repo/ are siblings in every clone of
    # the seed) and records its argv when a test asks for it.
    stub(bin_dir, "skillshare", '[ -n "$DT_TEST_SKILLSHARE_CALLS" ] && echo "$*" >> "$DT_TEST_SKILLSHARE_CALLS"\n'
                                '[ "$1" = diff ] && echo \'{"targets":[]}\'\n'
                                + install_step(pinned(repo), '"$(dirname "$0")/../repo/skills"') + 'exit 0')
    homes = base / "homes"
    seed = homes / "seed"
    (seed / ".local/bin").mkdir(parents=True)
    (seed / ".omp/agent").mkdir(parents=True)
    shutil.copy2(bin_dir / "omp", seed / ".local/bin/omp")
    # The python-tooling check probes this interpreter's version (lib/python_runtime.py).
    stub(seed / ".local/bin", "python3.12", '[ "$1" = -c ] && { echo 3.12; exit 0; }\nexec python3 "$@"')
    freebuff_stub.install(seed)
    # An npm-shaped guard (harness finds it by the package.json two levels above the real file)
    # that blocks like the real one when the guard check probes `cc-safety-net hook`.
    package = seed / ".local/lib/node_modules/cc-safety-net"
    (package / "dist/bin").mkdir(parents=True)
    (package / "dist/pi").mkdir()
    (package / "dist/index.js").write_text("\n")  # the opencode and omp plugins link to these
    (package / "dist/pi/index.js").write_text("\n")
    (package / "package.json").write_text('{"name": "cc-safety-net"}\n')
    stub(package / "dist/bin", "cc-safety-net.js", "echo '{\"permissionDecision\":\"deny\"}'")
    (seed / ".local/bin/cc-safety-net").symlink_to("../lib/node_modules/cc-safety-net/dist/bin/cc-safety-net.js")
    build = {**env_for(base, seed, base / "unused"), "DT_TEST_BREW_MARK": str(base / "brew.mark")}
    subprocess.run(["utils/lib/admin.sh", "fix-links"], cwd=repo, env=build, check=True, capture_output=True,
                   stdin=subprocess.DEVNULL)
    # Once for the seed; each test's home is a clone of it (the harness reads no per-test variable).
    subprocess.run(["python3", "harness/apply.py", "--profile", "mac"], cwd=repo, env=build, check=True,
                   capture_output=True, stdin=subprocess.DEVNULL)


@pytest.fixture(scope="session", name="build_once")
def build_once_fixture(tmp_path_factory: pytest.TempPathFactory) -> Callable[[str, Callable[[Path], object]], Path]:
    """The seed is built once per run, however many workers ask for it."""
    return build_once_for(tmp_path_factory)


@unittest.skipUnless(sys.platform == "darwin", "the seeded HOME and stubs model a Mac; Linux and WSL: "
                     "wsl/tests/test_dt_wsl_report.py; Windows: windows/tests/test_dt_windows_report.py")
class RealRepoTests(unittest.TestCase):
    """dt against a copy of this repo's real components.json, a seeded HOME and stub commands.

    Nothing here touches the real machine: HOME, state, apps dir and every command that talks to the
    system (brew, defaults, dscl, omp, skillshare) are throwaway stubs.
    """

    base: Path
    repo: Path
    bin: Path
    homes: Path
    seed: Path
    _n: int

    @pytest.fixture(scope="class", autouse=True)
    @classmethod
    def _tree(cls, request, build_once):
        """Each worker's own clone of the seed tree, which is built once per run (a method of the class so
        the attributes land on it; unittest's setUpClass cannot take build_once)."""
        seed_root = build_once("real-repo", build_seed)
        with tempfile.TemporaryDirectory(prefix="dtreal-") as temp:
            cls.base = Path(temp).resolve()
            clone_renamed(seed_root, cls.base, skip=("repo",))
            cls.repo, cls.bin, cls.homes = cls.base / "repo", cls.base / "bin", cls.base / "homes"
            cls.seed = cls.homes / "seed"
            yield

    @classmethod
    def git(cls, *args):
        return git(cls.repo, *args)

    @classmethod
    def env_for(cls, home, state):
        return env_for(cls.base, home, state)

    def setUp(self):
        self.git("reset", "-q", "--hard")
        self.git("clean", "-fdq")
        self.n = getattr(type(self), "_n", 0) + 1
        type(self)._n = self.n
        # Same depth as the seed home, so its relative links still reach the repo copy.
        self.home = self.homes / f"h{self.n}"
        clone_renamed(self.seed, self.home)
        self.apps = self.base / f"apps{self.n}"
        self.apps.mkdir()
        self.state = self.base / f"state{self.n}/applied.json"
        self.env = {**self.env_for(self.home, self.state), "BOOTSTRAP_APPS_DIR": str(self.apps),
                    "DT_TEST_BREW_MARK": str(self.base / f"brew{self.n}.mark")}

    def restrict(self, *ids):
        """Plan only these entries of the real manifest."""
        real = real_manifest(self.repo)["components"]
        path = self.base / f"manifest{self.n}.json"
        path.write_text(json.dumps({"components": [e for e in real if e["id"] in ids]}))
        self.env["DT_MANIFEST"] = str(path)

    def dt(self, *args, env=None):
        return subprocess.run([sys.executable, "-B", str(self.repo / "utils/tools/dt.py"), *args], cwd=str(self.base),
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

    def manifest_ids(self):
        return [e["id"] for e in real_manifest(self.repo)["components"]]

    def test_clean_seeded_home_is_ok_or_skip_everywhere(self):
        # Every row but brew-shadow: bin/ shadows Homebrew's skillshare on purpose, so on a machine that has
        # the formula that check reports the stub; the test below keeps it to the stubs. And but the rows
        # `dt up` builds outside the repo, which have a test of their own. And but wezterm-build: it compares
        # the host's WezTerm binary with WEZTERM_KNOWN_GOOD, so a seeded home on a host with a newer build
        # drifts through no fault of the seeding; check_test.py covers the pin itself.
        self.restrict(*(cid for cid in self.manifest_ids() if cid not in ("brew-shadow", "wezterm-build", *BUILT_BY_DT_UP)))
        self.stamp_all()
        result = self.dt("--json")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        bad = {c["id"]: c["state"] for c in json.loads(result.stdout)["components"] if c["state"] not in ANY_STATE}
        self.assertEqual(bad, {})


    def test_what_dt_up_builds_reads_as_drift_in_a_seeded_home_and_names_the_fix(self):
        self.restrict(*BUILT_BY_DT_UP)
        self.stamp_all()
        rows = self.by_id()
        self.assertEqual(sorted(rows), sorted(BUILT_BY_DT_UP))
        for cid, row in rows.items():
            with self.subTest(component=cid):
                self.assertEqual(row["state"], "drift", row["reason"])
                self.assertIn(f"run dt up {cid}", row["check_output"])


    def test_brew_shadow_names_only_the_fixture_stubs(self):
        self.restrict("brew-shadow")
        out = self.by_id()["brew-shadow"]["check_output"]
        self.assertEqual([line for line in out.splitlines() if str(self.bin) not in line], [], out)


    def test_one_up_repairs_git_and_av_without_cross_component_drift(self):
        self.restrict("av", "git", "agent-links")
        self.stamp_all()
        ignore = self.home / ".config/git/ignore"
        ignore.unlink()
        before = self.by_id()
        self.assertEqual(before["av"]["state"], "ok")
        self.assertEqual(before["agent-links"]["state"], "ok")
        self.assertEqual(before["git"]["state"], "drift")
        self.assertIn(f"MISSING  {ignore}", before["git"]["check_output"])
        # The live component comes before its repair in the real manifest.
        av = self.home / ".local/bin/av"
        av.unlink()
        result = self.dt("up")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("up av: applied", result.stdout)
        self.assertTrue(av.is_symlink())
        self.assertTrue(ignore.is_symlink())

    def test_uninstalled_app_component_is_skip_on_real_manifest(self):
        self.restrict("iterm2")
        self.assertEqual(self.by_id()["iterm2"]["state"], "skip")
        (self.apps / "iTerm.app").mkdir()
        self.assertNotEqual(self.by_id()["iterm2"]["state"], "skip")

    def test_wezterm_entry_component_is_skip_without_the_app(self):
        self.restrict("wezterm-entry", "opencode-plugin")
        rows = self.by_id()
        self.assertEqual(rows["wezterm-entry"]["state"], "skip")
        self.assertIsNone(rows["wezterm-entry"]["current_hash"])
        # The notify plugin flags iTerm2 and Rex panes too, so it hashes with no WezTerm.app.
        self.assertIsNotNone(rows["opencode-plugin"]["current_hash"])
        (self.apps / "WezTerm.app").mkdir()
        rows = self.by_id()
        self.assertNotEqual(rows["wezterm-entry"]["state"], "skip")
        self.assertIsNotNone(rows["wezterm-entry"]["current_hash"])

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


    def test_skills_component_checks_and_applies_through_skillshare(self):
        """The real manifest's skills row: dt runs skills/skills.sh status to check and skills/skills.sh apply to repair, both through skillshare.

        The pinned install is removed first, as a fresh clone lacks it, so the apply installs it before the sync.
        """
        self.restrict("skills")
        names = pinned(self.repo)
        self.assertTrue(names, "skills/.metadata.json pins nothing")
        for name in names:
            shutil.rmtree(self.repo / "skills" / name)
        calls = self.base / f"skillshare{self.n}.calls"
        env = {"DT_TEST_SKILLSHARE_CALLS": str(calls)}
        result = self.dt("up", "skills", env=env)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("up skills: applied", result.stdout)
        # The plan's check, the apply, then the check dt re-observes with before it stamps the ledger.
        self.assertEqual(calls.read_text().splitlines(), ["diff -g --json", "install -g", "sync -g", "diff -g --json"])
        self.assertEqual(self.by_id(env)["skills"]["state"], "ok")
        self.assertEqual((self.repo / "skills" / names[0] / "SKILL.md").read_text(), STUB_SKILL)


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
        self.assertIn("docs/dt.md#settings-migration", result.stdout)
        comp = self.by_id()["vscode"]
        self.assertEqual(comp["state"], "pending-activation")
        self.assertIn("docs/dt.md#settings-migration", comp["hint"])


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
        self.assertIn("dt vault add", by_id["obsidian"]["hint"])
        self.assertEqual(by_id["vaults"]["check_output"], vaults_before["check_output"])
        self.assertEqual(by_id["vaults"]["state"], vaults_before["state"])


    def test_common_sh_edit_marks_no_component_changed(self):
        # lib/shell/** is unowned since the shell-base move (lib/component.json's unowned list),
        # so editing lib/shell/common.sh marks no component - unlike an owned edit above.
        self.notify_setup()
        with open(self.repo / "lib/shell/common.sh", "a") as fh:  # link-ok: base package owns the shared shell library
            fh.write("# edited\n")
        states = self.states()
        self.assertEqual((states["git"], states["agent-links"], states["vscode"]), ("ok", "ok", "ok"))
        self.assertEqual(set(states.values()), {"ok"}, states)


    def test_dt_installs_its_own_name_and_fix_links_leaves_it_alone(self):
        link = self.home / ".local/bin/dt"
        # dt is not a declared link row: naming it there made links -> dt, half of the utils cycle.
        self.assertFalse(os.path.lexists(link), "admin.sh fix-links still links dt; dt owns its installed name")
        self.restrict("omp")
        recorded = self.dt("up", "--record")
        self.assertEqual(recorded.returncode, 0, recorded.stdout + recorded.stderr)
        self.assertTrue(link.is_symlink(), "dt up did not install its own name")
        self.assertEqual(link.resolve(), (self.repo / "utils/tools/dt.py").resolve())
        self.restrict("omp")
        env = {k: v for k, v in self.env.items() if k != "DT_REPO"}
        # boundary reason: the installed dt link itself is run, as a user runs it
        result = subprocess.run([str(link), "--json"], cwd=str(self.base), env=env, stdin=subprocess.DEVNULL,
                                text=True, capture_output=True)
        self.assertIn(result.returncode, (0, 1), result.stdout + result.stderr)
        self.assertEqual(json.loads(result.stdout)["repo"], str(self.repo.resolve()))


    def test_bootstrap_reminder_names_missing_dt_hook(self):
        def reminder():
            # link-ok: bootstrap.sh itself is the thing under test, run in a sandbox clone
            out = subprocess.run(["./bootstrap.sh", "--dry-run"], cwd=self.repo, env=self.env, text=True,
                                 stdin=subprocess.DEVNULL, capture_output=True)
            return out.stdout + out.stderr
        self.assertNotIn("dt post-merge", reminder())
        (self.repo / ".git/hooks/post-rewrite").unlink()
        try:
            text = reminder()
        finally:
            (self.repo / ".git/hooks/post-rewrite").write_text("#!/bin/sh\nexit 0\n")
        self.assertRegex(text, r"(?m)dt post-merge.*: dt hooks$")



if __name__ == "__main__":
    unittest.main()
