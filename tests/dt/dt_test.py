"""Contract for `dt`, the read-only plan of what changed since the last apply.

Every test runs tools/dt.py as a subprocess against a fixture git repo, a throwaway HOME and a
hand-written ledger, so nothing here touches the real machine.
"""
import ast
import json
import os
import pty
import re
import select
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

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


class DtTests(unittest.TestCase):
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

    def dt_pty(self, *args, answer, cwd=None, **env):
        """Run dt with stdin and stdout on a pty and feed it one answer; skip when no pty is available."""
        try:
            master, slave = pty.openpty()
        except OSError as exc:
            self.skipTest(f"no pty: {exc}")
        proc = subprocess.Popen([sys.executable, "-B", str(DT), *args], cwd=str(cwd or self.base),
                                env={**self.env, **env}, stdin=slave, stdout=slave, stderr=slave)
        os.close(slave)
        os.write(master, answer.encode())
        out = b""
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline:
            if select.select([master], [], [], 0.2)[0]:
                try:
                    chunk = os.read(master, 4096)
                except OSError:  # EIO once the child closed the slave side
                    break
                if not chunk:
                    break
                out += chunk
            elif proc.poll() is not None:
                break
        os.close(master)
        proc.wait(timeout=10)
        return SimpleNamespace(returncode=proc.returncode, stdout=out.decode(errors="replace"))

    def ledger(self):
        return json.loads(self.state.read_text())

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

    # AC-1
    def test_no_ledger_every_hashable_component_unknown(self):
        self.set_manifest(component("a"), component("b"), component("c", owns=[], check=["true"]))
        self.assertEqual(self.states(), {"a": "unknown", "b": "unknown", "c": "ok"})

    # AC-2
    def test_owned_edit_committed_or_not_marks_only_that_component_changed(self):
        self.set_manifest(component("a"), component("b"))
        self.stamp("a", "b")
        self.assertEqual(self.states(), {"a": "ok", "b": "ok"})
        self.write("a/one.txt", "edited\n")
        self.assertEqual(self.states(), {"a": "changed", "b": "ok"})
        self.git("commit", "-qam", "edit")
        self.assertEqual(self.states(), {"a": "changed", "b": "ok"})
        self.write("b/new.txt", "untracked\n")
        self.assertEqual(self.states(), {"a": "changed", "b": "changed"})

    # AC-3
    def test_hash_stable_under_mtime_and_checkout_move(self):
        self.set_manifest(component("a"))
        before = self.plan()[0]["a"]["current_hash"]
        os.utime(self.repo / "a/one.txt", (1_000_000, 1_000_000))
        self.assertEqual(self.plan()[0]["a"]["current_hash"], before)
        moved = self.base / "elsewhere/clone"
        shutil.copytree(self.repo, moved, symlinks=True)
        self.assertEqual(self.plan(DT_REPO=str(moved))[0]["a"]["current_hash"], before)

    # AC-4
    def test_unchanged_hash_failing_check_is_drift(self):
        self.set_manifest(component("a", check=["false"]), component("b", check=["true"]))
        self.stamp("a", "b")
        self.assertEqual(self.states(), {"a": "drift", "b": "ok"})

    # AC-5
    def test_check_timeout_is_drift_and_kills_group(self):
        pidfile = self.base / "sleeper.pid"
        script = f"sleep 300 & echo $! > '{pidfile}'; wait"
        self.set_manifest(component("a", check=["sh", "-c", script]))
        self.stamp("a", DT_CHECK_TIMEOUT="0.5")
        by_id, _ = self.plan(DT_CHECK_TIMEOUT="0.5")
        self.assertEqual(by_id["a"]["state"], "drift")
        self.assertEqual(by_id["a"]["reason"], "check timed out")
        pid = int(pidfile.read_text())
        for _ in range(40):
            try:
                os.kill(pid, 0)
            except ProcessLookupError:
                return
            time.sleep(0.1)
        os.kill(pid, 9)
        self.fail("grandchild of the timed-out check is still running")

    # AC-6
    def test_platform_or_installed_failure_is_skip_and_exit_zero(self):
        self.set_manifest(component("a", owns=[], check=["true"]),
                          component("wrong", platforms=["plan9"], owns=[], check=["false"]),
                          component("absent", installed=["false"], owns=[], check=["false"]))
        result = self.dt("--json")
        self.assertEqual(result.returncode, 0, result.stderr)
        states = {c["id"]: c["state"] for c in json.loads(result.stdout)["components"]}
        self.assertEqual(states, {"a": "ok", "wrong": "skip", "absent": "skip"})

    # AC-7
    def test_check_only_component_ignores_ledger(self):
        self.set_manifest(component("good", owns=[], check=["true"]), component("bad", owns=[], check=["false"]))
        self.assertEqual(self.states(), {"good": "ok", "bad": "drift"})

    # AC-8
    def test_corrupt_ledger_is_unknown_and_bytes_unchanged(self):
        self.set_manifest(component("a"))
        self.state.parent.mkdir(parents=True)
        junk = b"{not json \xff\xfe"
        self.state.write_bytes(junk)
        result = self.dt("--json")
        data = json.loads(result.stdout)
        self.assertEqual(data["components"][0]["state"], "unknown")
        self.assertIn("corrupt", data["ledger"]["problem"])
        self.assertIn("corrupt", result.stderr)
        self.assertEqual(self.state.read_bytes(), junk)

    # AC-9
    def test_unknown_ledger_schema_is_reported_not_guessed(self):
        self.set_manifest(component("a"))
        self.stamp("a")
        data = json.loads(self.state.read_text())
        data["schema"] = 2
        self.write_ledger(data)
        result = self.dt("--json")
        out = json.loads(result.stdout)
        self.assertEqual(out["components"][0]["state"], "unknown")
        self.assertIn("schema", out["ledger"]["problem"])
        self.assertIn("schema", result.stderr)

    def assert_manifest_rejected(self, needle, *components):
        self.set_manifest(*components)
        result = self.dt("--json")
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertIn(needle, result.stderr)

    # AC-10
    def test_manifest_missing_id_exits_2(self):
        broken = component("x")
        del broken["id"]
        self.assert_manifest_rejected("components[1]", component("a"), broken)

    # AC-11
    def test_manifest_duplicate_id_exits_2(self):
        self.assert_manifest_rejected("'twin'", component("twin"), component("twin"))

    # AC-12
    def test_manifest_non_argv_check_exits_2(self):
        self.assert_manifest_rejected("'a'", component("a", check="make check"))

    # AC-13
    def test_manifest_unknown_activation_kind_exits_2(self):
        self.assert_manifest_rejected("'a'", component("a", activate={"kind": "reboot", "safe": True}))

    # AC-14
    def test_repo_mismatch_reports_unknown(self):
        self.set_manifest(component("a"))
        self.stamp("a")
        data = json.loads(self.state.read_text())
        data["repo"] = str(self.base / "other-checkout")
        self.write_ledger(data)
        by_id, _ = self.plan()
        self.assertEqual(by_id["a"]["state"], "unknown")
        self.assertIn("repo mismatch", by_id["a"]["reason"])

    # AC-15
    def test_default_repo_resolves_through_symlink(self):
        link_dir = self.base / "bin"
        link_dir.mkdir()
        (link_dir / "dt").symlink_to(DT)
        self.set_manifest(component("a"))
        env = {k: v for k, v in self.env.items() if k != "DT_REPO"}
        result = subprocess.run([sys.executable, "-B", str(link_dir / "dt"), "--json"], cwd=str(self.base),
                                env=env, text=True, capture_output=True)
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertEqual(json.loads(result.stdout)["repo"], str(ROOT))

    # AC-16
    def test_text_one_line_per_component_no_ansi_exit_1(self):
        noisy = "echo line1; echo line2; exit 1"
        self.set_manifest(component("alpha", owns=[], check=["true"]),
                          component("beta", owns=[], check=["sh", "-c", noisy]),
                          component("gamma"),
                          component("delta", platforms=["plan9"]))
        result = self.dt()
        self.assertEqual(result.returncode, 1, result.stderr)
        header, *lines = result.stdout.splitlines()
        self.assertEqual(header, "dirty: 0")
        self.assertEqual(len(lines), 4, result.stdout)
        self.assertNotIn("\x1b", result.stdout)
        for line, (cid, state) in zip(lines, [("alpha", "ok"), ("beta", "drift"), ("gamma", "unknown"),
                                              ("delta", "skip")], strict=True):
            self.assertIn(cid, line)
            self.assertIn(state, line)

    # AC-17
    def test_all_ok_or_skip_exits_zero(self):
        self.set_manifest(component("a", owns=[], check=["true"]), component("b", platforms=["plan9"]))
        result = self.dt()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    # AC-18
    def test_json_carries_reason_hashes_truncated_output_and_hint(self):
        noisy = "head -c 5000 /dev/zero | tr '\\0' x; echo; echo END; exit 1"
        activate = {"kind": "restart", "safe": False, "hint": "restart the mux server"}
        self.set_manifest(component("a", check=["sh", "-c", noisy], activate=activate, risk="ask",
                                    apply=["sh", "-c", "true"]))
        self.stamp("a")
        self.write("a/one.txt", "edited\n")
        c = self.plan()[0]["a"]
        self.assertEqual(c["state"], "changed")
        for key in ("id", "state", "reason", "apply", "activate", "risk", "stored_hash", "current_hash",
                    "check_output", "hint"):
            self.assertIn(key, c)
        self.assertTrue(c["reason"])
        self.assertNotEqual(c["stored_hash"], c["current_hash"])
        self.assertEqual(c["apply"], ["sh", "-c", "true"])
        self.assertEqual(c["activate"], activate)
        self.assertEqual(c["risk"], "ask")
        self.assertEqual(c["hint"], "restart the mux server")
        self.assertLessEqual(len(c["check_output"].encode()), 2048)
        self.assertTrue(c["check_output"].rstrip().endswith("END"))

    def noisy_check(self, problems, tail=5000):
        script = (f"i=1; while [ $i -le {problems} ]; do echo \"WRONG    link $i\"; i=$((i+1)); done; "
                  f"head -c {tail} /dev/zero | tr '\\0' x; echo; echo END; exit 1")
        self.set_manifest(component("a", owns=[], check=sh(script)))

    # AC-1 (T-4e)
    def test_json_keeps_every_problem_line(self):
        self.noisy_check(30)
        out = self.plan()[0]["a"]["check_output"]
        self.assertEqual([ln for ln in out.splitlines() if ln.startswith("WRONG")],
                         [f"WRONG    link {i}" for i in range(1, 31)])
        self.assertTrue(out.rstrip().endswith("END"))
        self.assertLess(len(out.encode()), 2048 + 30 * 20)

    # AC-2 (T-4e)
    def test_problem_lines_capped_with_more_marker(self):
        self.noisy_check(250, tail=100)
        out = self.plan()[0]["a"]["check_output"].splitlines()
        self.assertEqual(sum(ln.startswith("WRONG") for ln in out), 200)
        self.assertEqual(out.count("... 50 more"), 1)
        self.assertEqual(out[199], "WRONG    link 200")

    # AC-3 (T-4e)
    def test_text_shows_problem_lines(self):
        self.noisy_check(20, tail=100)
        lines = self.dt().stdout.splitlines()
        shown = [ln for ln in lines if ln.strip().startswith("WRONG")]
        self.assertEqual(shown, [f"         WRONG    link {i}" for i in range(1, 16)])
        self.assertIn("         ... 5 more (dt --json for all)", lines)
        self.assertNotIn("END", " ".join(lines))

    def test_text_hides_problem_lines_under_ok_component(self):
        self.set_manifest(component("a", owns=[], check=sh("echo 'WARN noise'; exit 0")))
        self.assertNotIn("WARN", self.dt().stdout)

    # AC-19
    def test_core_imports_no_os_subprocess_pathlib(self):
        tree = ast.parse(CORE.read_text())
        imported = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imported |= {a.name.split(".")[0] for a in node.names}
            elif isinstance(node, ast.ImportFrom) and node.module:
                imported.add(node.module.split(".")[0])
        self.assertFalse(imported & {"os", "subprocess", "pathlib"}, imported)

    # AC-20
    def test_hook_prints_one_line_naming_changed_components_or_nothing(self):
        self.set_manifest(component("a"), component("b"), component("c"))
        self.stamp("a", "b", "c")
        clean = self.dt("--hook")
        self.assertEqual((clean.returncode, clean.stdout), (0, ""), clean.stderr)
        self.write("a/one.txt", "edited\n")
        self.write("c/three.txt", "edited\n")
        hook = self.dt("--hook")
        self.assertEqual(hook.returncode, 0, hook.stderr)
        self.assertEqual(hook.stdout, "dt: a, c changed since last apply; run dt\n")

    # AC-21
    def test_hook_failure_prints_one_line_and_exits_zero(self):
        line = "dt: hook failed, run dt\n"
        self.manifest.write_text("{broken")
        corrupt = self.dt("--hook")
        self.assertEqual((corrupt.returncode, corrupt.stdout), (0, line), corrupt.stderr)
        missing = subprocess.run(["sh", "-c", HOOK_CMD, "hook", str(self.base / "no/such/dt.py")], cwd=str(self.base),
                                 env=self.env, text=True, capture_output=True)
        self.assertEqual((missing.returncode, missing.stdout), (0, line), missing.stderr)


    # AC-4 (T-4e): the whole loop on a manifest shaped like the real one (safe rerun, unsafe newshell/restart).
    def test_end_to_end_pull_then_up_converges(self):
        iterm_marker = self.base / "iterm.marker"
        self.set_manifest(
            appliable("iterm2", iterm_marker, owns=["iterm2/**"], activate={"kind": "rerun", "safe": True}),
            component("zsh", owns=["zsh/zshrc"], apply=sh("true"),
                      activate={"kind": "newshell", "safe": False, "hint": "open a new shell"}),
            component("wezterm-entry", owns=["wezterm/**"], apply=sh("true"),
                      activate={"kind": "restart", "safe": False, "hint": "restart the mux server"}),
            component("nvim", owns=["nvim/**"], apply=sh("true")))
        for rel in ("iterm2/profile.py", "zsh/zshrc", "wezterm/init.lua", "nvim/init.lua"):
            self.write(rel, "v1\n")
        self.git("add", ".")
        self.git("commit", "-q", "-m", "more files")
        self.hook_fixture()
        self.assertEqual(self.up().returncode, 0)
        self.assertEqual(self.states(), {"iterm2": "ok", "zsh": "pending-activation",
                                         "wezterm-entry": "pending-activation", "nvim": "ok"})
        self.push_upstream("iterm2/profile.py", "v2\n")
        self.push_upstream("zsh/zshrc", "v2\n")
        self.assertEqual(self.pull(), ["dt: iterm2, zsh changed since last apply; run dt"])
        by_id, _ = self.plan()
        self.assertEqual(sorted(i for i, c in by_id.items() if c["state"] == "changed"), ["iterm2", "zsh"])
        self.assertEqual(self.up().returncode, 0)
        self.assertEqual(self.states(), {"iterm2": "ok", "zsh": "pending-activation",
                                         "wezterm-entry": "pending-activation", "nvim": "ok"})

    def hook_fixture(self, dt_repo=None):
        """Give the fixture repo an upstream clone and plain post-merge/post-rewrite stubs, like T-4c installs."""
        tools = self.base / "tools"
        shutil.copytree(ROOT / "tools", tools, ignore=shutil.ignore_patterns("__pycache__"))
        self.hooked_dt = tools / "dt.py"
        stub = f'#!/bin/sh\npython3 -B "{self.hooked_dt}" --hook "$@" || echo "dt: hook failed, run dt"\nexit 0\n'
        for name in ("post-merge", "post-rewrite"):
            hook = self.repo / ".git/hooks" / name
            hook.write_text(stub)
            hook.chmod(0o755)
        upstream = self.base / "upstream.git"
        self.git("init", "-q", "--bare", "-b", "main", str(upstream))
        self.git("remote", "add", "origin", str(upstream))
        self.git("push", "-q", "-u", "origin", "main")
        self.pusher = self.base / "pusher"
        self.git("clone", "-q", str(upstream), str(self.pusher), cwd=self.base)
        self.git("config", "user.email", "t@example.com", cwd=self.pusher)
        self.git("config", "user.name", "t", cwd=self.pusher)

    def push_upstream(self, rel, text):
        path = self.pusher / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        self.git("add", ".", cwd=self.pusher)
        self.git("commit", "-q", "-m", f"upstream {rel}", cwd=self.pusher)
        self.git("push", "-q", cwd=self.pusher)

    def pull(self, *args, cwd=None, **env):
        """Real git pull; returns the dt lines the hook printed (git sends hook stdout to stderr)."""
        result = subprocess.run(["git", "pull", "-q", *args], cwd=str(cwd or self.repo), env={**self.env, **env},
                                text=True, capture_output=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        return [ln for ln in (result.stdout + result.stderr).splitlines() if ln.startswith("dt:")]

    # AC-1 (T-2)
    def test_fast_forward_pull_prints_one_line(self):
        self.set_manifest(component("a"), component("b"))
        self.hook_fixture()
        self.stamp("a", "b")
        self.push_upstream("a/one.txt", "upstream edit\n")
        self.assertEqual(self.pull(), ["dt: a changed since last apply; run dt"])

    # AC-2 (T-2)
    def test_pull_rebase_prints_one_line(self):
        self.set_manifest(component("a"), component("b"), component("c"))
        self.hook_fixture()
        self.write("c/three.txt", "local\n")
        self.git("commit", "-qam", "local")
        self.stamp("a", "b", "c")
        self.push_upstream("a/one.txt", "upstream edit\n")
        self.assertEqual(self.pull("--rebase"), ["dt: a changed since last apply; run dt"])

    # AC-3 (T-2)
    def test_clean_pull_prints_nothing(self):
        self.set_manifest(component("a"), component("b"))
        self.hook_fixture()
        self.stamp("a", "b")
        self.push_upstream("docs/readme.txt", "unowned\n")
        self.assertEqual(self.pull(), [])

    # AC-4 (T-2)
    def test_pull_in_linked_worktree_prints_nothing(self):
        self.set_manifest(component("a"))
        self.hook_fixture()
        self.stamp("a")
        wt = self.base / "wt"
        self.git("worktree", "add", "-q", "-b", "wt", str(wt), "origin/main")
        self.git("branch", "-q", "--set-upstream-to=origin/main", "wt", cwd=wt)
        self.push_upstream("a/one.txt", "upstream edit\n")
        # Primary left dirty and stamped so a hook that reads the primary (shared stub path) would speak.
        self.write("a/dirty.txt", "uncommitted\n")
        self.assertEqual(self.pull(cwd=wt), [])
        # Same pull with dt pointed at the worktree itself: still the wrong place to speak.
        self.push_upstream("a/one.txt", "second upstream edit\n")
        self.assertEqual(self.pull(cwd=wt, DT_REPO=str(wt)), [])

    # AC-5 (T-2)
    def test_amend_prints_nothing(self):
        self.set_manifest(component("a"))
        self.hook_fixture()
        self.stamp("a")
        self.write("a/one.txt", "edited\n")
        result = subprocess.run(["git", "commit", "-q", "-a", "--amend", "-m", "amended"], cwd=str(self.repo),
                                env=self.env, text=True, capture_output=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn("dt:", result.stdout + result.stderr)

    # AC-6 (T-2)
    def test_hook_fast_path_runs_no_check(self):
        marker = self.base / "marker"
        self.set_manifest(component("a", check=["sh", "-c", f"touch '{marker}'"]))
        self.hook_fixture()
        self.stamp("a")
        marker.unlink()  # stamping runs the full plan, which runs the check
        self.push_upstream("a/one.txt", "upstream edit\n")
        self.assertEqual(self.pull(), ["dt: a changed since last apply; run dt"])
        self.assertFalse(marker.exists(), "hook ran a check command")

    # AC-7 (T-2)
    def test_hook_failure_does_not_fail_the_pull(self):
        self.set_manifest(component("a"))
        self.hook_fixture()
        self.stamp("a")
        self.hooked_dt.unlink()
        self.push_upstream("a/one.txt", "upstream edit\n")
        self.assertEqual(self.pull(), ["dt: hook failed, run dt"])

    # AC-8 (T-2)
    def test_pull_with_unknown_components_names_them(self):
        self.set_manifest(component("a"), component("b"))
        self.hook_fixture()
        self.push_upstream("docs/readme.txt", "unowned\n")
        self.assertEqual(self.pull(), ["dt: not applied yet (2 components); run dt"])

    # AC-8 (T-2), mixed state keeps one line
    def test_hook_with_changed_and_unknown_is_one_line(self):
        self.set_manifest(component("a"), component("b"))
        self.stamp("a")
        self.write("a/one.txt", "edited\n")
        self.set_manifest(component("a"), component("b"), component("c"))
        hook = self.dt("--hook")
        self.assertEqual(hook.stdout, "dt: a changed since last apply; not applied yet (2 components); run dt\n")


    # ---- dt up (T-3) ----

    def up(self, *args, **env):
        return self.dt("up", *args, DT_NOW=NOW, **env)

    def head(self):
        return self.git("rev-parse", "HEAD").strip()

    # AC-1 (T-3)
    def test_up_stamps_after_apply_and_passing_check(self):
        marker = self.base / "marker"
        self.set_manifest(appliable("a", marker))
        result = self.up()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        by_id, _ = self.plan()
        self.assertEqual(by_id["a"]["state"], "ok")
        applied = self.ledger()["components"]["a"]["applied"]
        self.assertEqual(applied, {"hash": by_id["a"]["current_hash"], "commit": self.head(), "at": NOW})

    # AC-2 (T-3)
    def test_failed_apply_leaves_ledger_bytes_unchanged(self):
        self.set_manifest(component("b"), component("a", apply=sh("exit 1")))
        self.stamp("b")
        before = self.state.read_bytes()
        result = self.up()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("apply failed", result.stdout)
        self.assertEqual(self.state.read_bytes(), before)

    # AC-3 (T-3)
    def test_passing_apply_failing_check_leaves_ledger_unchanged(self):
        marker = self.base / "marker"
        self.set_manifest(component("b"), component("a", apply=sh(f"touch '{marker}'"), check=["false"]))
        self.stamp("b")
        before = self.state.read_bytes()
        result = self.up()
        self.assertTrue(marker.exists())
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("check failed after apply", result.stdout)
        self.assertEqual(self.state.read_bytes(), before)

    # AC-4 (T-3)
    def test_up_continues_past_failed_component(self):
        marker = self.base / "marker"
        self.set_manifest(component("a", apply=sh("exit 1")), appliable("b", marker))
        result = self.up()
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(list(self.ledger()["components"]), ["b"])

    # AC-5 (T-3)
    def test_dry_run_runs_no_apply_and_keeps_ledger(self):
        marker = self.base / "marker"
        self.set_manifest(component("z"), appliable("a", marker, activate={"kind": "reload", "safe": True,
                                                                           "command": sh(f"touch '{marker}.act'")}))
        self.stamp("z")
        before = self.state.read_bytes()
        result = self.up("--dry-run")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertFalse(marker.exists())
        self.assertFalse((self.base / "marker.act").exists())
        self.assertEqual(self.state.read_bytes(), before)
        self.assertIn("would apply", result.stdout)

    # AC-6 (T-3)
    def test_unsafe_activation_stays_pending_until_activate(self):
        marker = self.base / "marker"
        hint = "restart the mux server"
        self.set_manifest(appliable("a", marker, activate={"kind": "restart", "safe": False, "hint": hint}))
        result = self.up()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn(hint, result.stdout)
        self.assertEqual(self.states(), {"a": "pending-activation"})
        self.assertNotIn("activated", self.ledger()["components"]["a"])
        self.assertEqual(self.states(), {"a": "pending-activation"})

    # AC-7 (T-3)
    def test_activate_runs_restart_and_clears_pending(self):
        marker, counter, act = self.base / "marker", self.base / "counter", self.base / "act"
        self.set_manifest(component("a", apply=sh(f"echo x >> '{counter}'; touch '{marker}'"),
                                    check=["test", "-f", str(marker)],
                                    activate={"kind": "restart", "safe": False, "hint": "h",
                                              "command": sh(f"touch '{act}'")}))
        self.up()
        self.assertFalse(act.exists(), "unsafe activation ran without --activate")
        result = self.up("--activate", "a")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertTrue(act.exists())
        self.assertEqual(self.states(), {"a": "ok"})
        self.assertEqual(counter.read_text().count("x"), 1, "activation re-applied the component")

    # AC-8 (T-3)
    def test_activate_newshell_records_without_running(self):
        marker, act = self.base / "marker", self.base / "act"
        self.set_manifest(appliable("a", marker, activate={"kind": "newshell", "safe": False, "hint": "open a tab",
                                                           "command": sh(f"touch '{act}'")}))
        self.up()
        self.assertEqual(self.states(), {"a": "pending-activation"})
        result = self.up("--activate", "a")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertFalse(act.exists())
        self.assertEqual(self.states(), {"a": "ok"})
        self.assertIn("activated", self.ledger()["components"]["a"])

    # AC-9 (T-3)
    def test_activated_not_recorded_for_kind_none(self):
        self.set_manifest(appliable("a", self.base / "marker"))
        self.up()
        self.assertEqual(list(self.ledger()["components"]["a"]), ["applied"])

    # AC-10 (T-3)
    def test_apply_null_safe_activation_stamps_ok(self):
        self.set_manifest(component("a", check=["true"], activate={"kind": "reload", "safe": True}))
        self.stamp("a")
        self.write("a/one.txt", "edited\n")
        self.assertEqual(self.states(), {"a": "changed"})
        result = self.up()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        by_id, _ = self.plan()
        self.assertEqual(by_id["a"]["state"], "ok")
        entry = self.ledger()["components"]["a"]
        self.assertEqual(entry["applied"]["hash"], by_id["a"]["current_hash"])
        self.assertEqual(entry["activated"]["hash"], by_id["a"]["current_hash"])

    # AC-11 (T-3)
    def test_apply_null_unsafe_activation_is_pending(self):
        self.set_manifest(component("a", check=["true"], activate={"kind": "restart", "safe": False, "hint": "h"}))
        self.stamp("a")
        self.write("a/one.txt", "edited\n")
        self.up()
        by_id, _ = self.plan()
        self.assertEqual(by_id["a"]["state"], "pending-activation")
        self.assertEqual(self.ledger()["components"]["a"]["applied"]["hash"], by_id["a"]["current_hash"])

    # T-4d: an owns-bearing entry with no apply and no check is a valid notify-only component
    def test_notify_only_entry_needs_a_human_step_to_reach_ok(self):
        self.set_manifest(component("a", activate={"kind": "restart", "safe": False, "hint": "do the thing"}))
        self.stamp("a")
        self.write("a/one.txt", "edited\n")
        self.assertEqual(self.states(), {"a": "changed"})
        result = self.up()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self.states(), {"a": "pending-activation"})
        self.assertEqual(self.up("--activate", "a").returncode, 0)
        self.assertEqual(self.states(), {"a": "ok"})

    # AC-12 (T-3)
    def test_ask_without_tty_or_yes_skips(self):
        marker = self.base / "marker"
        self.set_manifest(appliable("a", marker, risk="ask"))
        result = self.up()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("skipped", result.stdout)
        self.assertFalse(marker.exists())
        self.assertFalse(self.state.exists())

    # AC-13 (T-3)
    def test_ask_on_pty_answer_y_applies(self):
        marker = self.base / "marker"
        self.set_manifest(appliable("a", marker, risk="ask"))
        result = self.dt_pty("up", answer="y\n", DT_NOW=NOW)
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertTrue(marker.exists())
        self.assertEqual(self.states(), {"a": "ok"})

    # AC-14 (T-3)
    def test_ask_on_pty_answer_n_skips(self):
        marker = self.base / "marker"
        self.set_manifest(component("z"), appliable("a", marker, risk="ask"))
        self.stamp("z")
        before = self.state.read_bytes()
        result = self.dt_pty("up", answer="n\n", DT_NOW=NOW)
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertFalse(marker.exists())
        self.assertEqual(self.state.read_bytes(), before)

    # AC-15 (T-3)
    def test_yes_for_other_id_does_not_apply(self):
        marker, other = self.base / "marker", self.base / "other"
        self.set_manifest(appliable("a", marker, risk="ask"), appliable("b", other, risk="ask"))
        self.up("--yes", "b")
        self.assertFalse(marker.exists())
        self.assertTrue(other.exists())
        self.up("--yes", "a")  # control: the exact id does apply
        self.assertTrue(marker.exists())

    # AC-16 (T-3)
    def test_apply_timeout_kills_group_and_reports_half_applied(self):
        pidfile = self.base / "sleeper.pid"
        self.set_manifest(component("z"), component("a", apply=sh(f"sleep 300 & echo $! > '{pidfile}'; wait"),
                                                   apply_timeout=0.5))
        self.stamp("z")
        before = self.state.read_bytes()
        result = self.up()
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(self.state.read_bytes(), before)
        self.assertIn("half-applied", result.stdout)
        pid = int(pidfile.read_text())
        for _ in range(40):
            try:
                os.kill(pid, 0)
            except ProcessLookupError:
                return
            time.sleep(0.1)
        os.kill(pid, 9)
        self.fail("grandchild of the timed-out apply is still running")

    # AC-17 (T-3)
    def test_corrupt_ledger_kept_as_bad_before_rewrite(self):
        self.set_manifest(appliable("a", self.base / "marker"))
        self.state.parent.mkdir(parents=True)
        junk = b"{not json \xff\xfe"
        self.state.write_bytes(junk)
        result = self.up()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        bad = self.state.parent / "applied.json.bad.20261103T102030"
        self.assertEqual(bad.read_bytes(), junk)
        self.assertIn("a", self.ledger()["components"])

    # AC-18 (T-3)
    def test_interrupted_ledger_write_keeps_old_file(self):
        dt = load_dt()
        self.set_manifest(component("a"))
        self.stamp("a")
        before = self.state.read_bytes()
        with mock.patch.dict(os.environ, {"DT_STATE": str(self.state), "DT_NOW": NOW}), \
                mock.patch("os.replace", side_effect=OSError("disk gone")):
            with self.assertRaises(OSError):
                dt.write_ledger({"schema": 1, "repo": "elsewhere", "components": {}}, "ok")
        self.assertEqual(self.state.read_bytes(), before)
        self.assertEqual(os.listdir(self.state.parent), ["applied.json"], "temp file left behind")

    def mismatched_ledger(self, marker):
        self.set_manifest(appliable("a", marker))
        self.stamp("a")
        self.write("a/one.txt", "edited\n")
        data = self.ledger()
        data["repo"] = str(self.base / "other-checkout")
        self.write_ledger(data)
        return self.state.read_bytes()

    # AC-19 (T-3)
    def test_up_refuses_on_repo_mismatch(self):
        marker = self.base / "marker"
        before = self.mismatched_ledger(marker)
        result = self.up()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("repo", result.stdout + result.stderr)
        self.assertFalse(marker.exists())
        self.assertEqual(self.state.read_bytes(), before)

    # AC-20 (T-3)
    def test_adopt_repo_prompts_then_rewrites(self):
        marker = self.base / "marker"
        before = self.mismatched_ledger(marker)
        declined = self.dt_pty("up", "--adopt-repo", answer="n\n", DT_NOW=NOW)
        self.assertNotEqual(declined.returncode, 0)
        self.assertEqual(self.state.read_bytes(), before)
        self.assertFalse(marker.exists())
        no_tty = self.up("--adopt-repo")
        self.assertNotEqual(no_tty.returncode, 0)
        self.assertEqual(self.state.read_bytes(), before)
        confirmed = self.dt_pty("up", "--adopt-repo", answer="y\n", DT_NOW=NOW)
        self.assertEqual(confirmed.returncode, 0, confirmed.stdout)
        self.assertEqual(self.ledger()["repo"], str(self.repo))
        self.assertTrue(marker.exists())

    # AC-21 (T-3)
    def test_adopt_repo_refused_in_linked_worktree(self):
        marker = self.base / "marker"
        self.set_manifest(appliable("a", marker))
        self.stamp("a")
        before = self.state.read_bytes()
        wt = self.base / "wt"
        self.git("worktree", "add", "-q", "-b", "wt", str(wt))
        result = self.dt_pty("up", "--adopt-repo", answer="y\n", DT_REPO=str(wt), DT_NOW=NOW)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("linked worktree", result.stdout)
        self.assertEqual(self.state.read_bytes(), before)
        self.assertFalse(marker.exists())

    # AC-22 (T-3)
    def test_up_with_id_applies_only_that_component(self):
        first, second = self.base / "first", self.base / "second"
        self.set_manifest(appliable("a", first), appliable("b", second))
        result = self.up("b")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertTrue(second.exists())
        self.assertFalse(first.exists())
        self.assertEqual(list(self.ledger()["components"]), ["b"])

    def test_up_unknown_id_exits_2(self):
        self.set_manifest(component("a"))
        for flag in ([], ["--yes"], ["--activate"]):
            result = self.up(*flag, "nope")
            self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
            self.assertIn("nope", result.stderr)

    def test_manifest_bad_apply_timeout_or_activate_command_exits_2(self):
        self.assert_manifest_rejected("'a'", component("a", apply_timeout="soon"))
        self.assert_manifest_rejected("'b'", component("b", activate={"kind": "restart", "safe": False,
                                                                     "command": "systemctl restart x"}))

    # T-2 review: the predicate the repo guard and the hook share, tested on its own.
    def test_is_primary_checkout_true_for_primary_false_for_linked_worktree(self):
        dt = load_dt()
        wt = self.base / "wt"
        self.git("worktree", "add", "-q", "-b", "wt", str(wt))
        with mock.patch.dict(os.environ, {"GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}):
            self.assertTrue(dt.is_primary_checkout(str(self.repo)))
            self.assertTrue(dt.is_primary_checkout(str(self.repo / "a")))
            self.assertFalse(dt.is_primary_checkout(str(wt)))
            self.assertFalse(dt.is_primary_checkout(str(wt / "a")))
            self.assertTrue(dt.is_primary_checkout(str(self.base)), "a path git cannot read counts as primary")

    # T-4c: lint
    def lint(self, *components, unowned=None, **env):
        data = {"components": list(components)}
        if unowned is not None:
            data["unowned"] = unowned
        self.manifest.write_text(json.dumps(data))
        return self.dt("lint", **env)

    def test_lint_passes_when_every_file_is_owned(self):
        result = self.lint(component("a"), component("b"), component("c"))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_lint_fails_on_unowned_tracked_file(self):
        result = self.lint(component("a"), component("b"), unowned=[])
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("c/three.txt", result.stdout + result.stderr)

    def test_lint_fails_on_dead_glob(self):
        result = self.lint(component("a"), component("b"), component("c", owns=["c/**", "nope/**"]))
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("nope/**", result.stdout + result.stderr)
        result = self.lint(component("a"), component("b"), component("c"), unowned=["gone/*.md"])
        self.assertIn("gone/*.md", result.stdout + result.stderr)
        self.assertEqual(result.returncode, 1)

    def test_lint_fails_on_argv_script_outside_owns(self):
        result = self.lint(component("a", apply=["./b/two.txt"]), component("b"), component("c"))
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("a", (result.stdout + result.stderr))
        self.assertIn("b/two.txt", result.stdout + result.stderr)

    def test_lint_exempts_shared_check_dispatcher(self):
        self.write("lib/check.sh", "#!/bin/sh\n")
        result = self.lint(component("a", check=["lib/check.sh", "x"]), component("b"), component("c"), unowned=["lib/**"])
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_lint_allows_unowned_glob(self):
        result = self.lint(component("a"), component("b"), unowned=["c/*.txt"])
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def sourcing_fixture(self, owner_of_lib=None, unowned=None):
        self.write("s/run.sh", '#!/bin/sh\n. "$REPO/lib/x.sh"\n', 0o755)
        self.write("lib/x.sh", "x=1\n")
        comps = [component("a"), component("b"), component("c"), component("s", apply=["./s/run.sh"])]
        if owner_of_lib:
            comps.append(component("lib", owns=owner_of_lib))
        return self.lint(*comps, unowned=unowned if unowned is not None else [])

    def test_lint_flags_unowned_sourced_file(self):
        result = self.sourcing_fixture()
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertRegex(result.stdout, r"component 's' apply runs s/run\.sh, which sources lib/x\.sh")

    def test_lint_accepts_sourced_file_that_is_owned_or_listed_unowned(self):
        for kwargs in ({"owner_of_lib": ["lib/**"]}, {"unowned": ["lib/**"]}):
            with self.subTest(kwargs):
                result = self.sourcing_fixture(**kwargs)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_lint_counts_untracked_unignored_file(self):
        self.write("d/new.txt", "x\n")
        result = self.lint(component("a"), component("b"), component("c"))
        self.assertEqual(result.returncode, 1)
        self.assertIn("d/new.txt", result.stdout + result.stderr)

    def test_manifest_bad_unowned_exits_2(self):
        self.manifest.write_text(json.dumps({"components": [component("a")], "unowned": "docs/**"}))
        result = self.dt("lint")
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertIn("unowned", result.stderr)

    # T-4c: one run per distinct check argv
    def test_check_shared_by_three_components_runs_once(self):
        marker = self.base / "runs"
        shared = sh(f"echo run >> '{marker}'; exit 0")
        self.set_manifest(component("a", check=shared), component("b", check=shared), component("c", check=shared))
        self.stamp("a", "b", "c")
        marker.unlink(missing_ok=True)
        result = self.dt()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(marker.read_text().splitlines(), ["run"])
        self.assertEqual(len(result.stdout.splitlines()), 4)
        self.assertEqual(sum("ok" in line for line in result.stdout.splitlines()), 3)

    def test_different_check_argvs_each_run(self):
        marker = self.base / "runs"
        self.set_manifest(component("a", check=sh(f"echo a >> '{marker}'")), component("b", check=sh(f"echo b >> '{marker}'")))
        self.dt()
        self.assertEqual(sorted(marker.read_text().split()), ["a", "b"])

    # T-4c: hook header, config, install
    def test_header_reports_hook_not_installed(self):
        self.set_manifest(component("a", owns=[], check=["true"]))
        self.assertEqual(self.dt().stdout.splitlines()[0], "dirty: 0")
        for gone in ("post-merge", "post-rewrite"):
            self.set_hooks(True)
            (self.repo / ".git/hooks" / gone).unlink()
            self.assertIn("hook: not installed", self.dt().stdout.splitlines()[0], gone)
        self.set_hooks(False)
        self.assertIn("hook: not installed", self.dt().stdout.splitlines()[0])

    def test_header_hook_check_reads_primary_hooks_from_a_worktree(self):
        wt = self.base / "wt"
        self.git("worktree", "add", "-q", "-b", "wt", str(wt))
        self.set_manifest(component("a", owns=[], check=["true"]))
        self.assertEqual(self.dt(DT_REPO=str(wt)).stdout.splitlines()[0], "dirty: 0")

    def test_hook_silent_for_amend_signalled_by_pre_commit_env(self):
        self.set_manifest(component("a"))
        self.assertTrue(self.dt("--hook").stdout)
        self.assertEqual(self.dt("--hook", PRE_COMMIT_REWRITE_COMMAND="amend").stdout, "")
        self.assertTrue(self.dt("--hook", PRE_COMMIT_REWRITE_COMMAND="rebase").stdout)

    def dt_hook_block(self):
        text = (ROOT / ".pre-commit-config.yaml").read_text()
        match = re.search(r"^      - id: dt\n(?:        .*\n)+", text, re.M)
        self.assertIsNotNone(match, "no dt hook in .pre-commit-config.yaml")
        return match.group(0)

    def test_precommit_config_declares_dt_hook_stages(self):
        block = self.dt_hook_block()
        self.assertRegex(block, r"stages: \[post-merge, post-rewrite\]")
        self.assertIn("tools/dt.py", block)
        self.assertIn("--hook", block)
        self.assertRegex(block, r"language: system")
        self.assertRegex(block, r"pass_filenames: false")
        self.assertRegex(block, r"always_run: true")
        self.assertRegex(block, r"verbose: true")  # pre-commit hides the output of a passing hook otherwise

    def test_precommit_post_merge_stage_runs_hook_when_available(self):
        if not shutil.which("pre-commit"):
            self.skipTest("pre-commit not installed")
        shutil.copytree(ROOT / "tools", self.repo / "tools", ignore=shutil.ignore_patterns("__pycache__"))
        shutil.copy2(ROOT / ".pre-commit-config.yaml", self.repo / ".pre-commit-config.yaml")
        self.set_manifest(component("a"))
        self.git("add", ".")
        self.git("commit", "-q", "-m", "tools")
        self.stamp("a")
        self.write("a/one.txt", "edited\n")
        self.git("commit", "-qam", "edit")  # pre-commit stashes unstaged edits before it runs a hook
        env = {**self.env, "PRE_COMMIT_HOME": str(self.base / "pc-home")}
        result = subprocess.run(["pre-commit", "run", "--hook-stage", "post-merge", "dt"], cwd=str(self.repo),
                                env=env, stdin=subprocess.DEVNULL, text=True, capture_output=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("dt: a changed since last apply; run dt", result.stdout)


class RunTests(unittest.TestCase):
    """dt.run: the child's whole process group is the unit, and a straggler never holds dt hostage."""

    def test_detached_descendant_holding_stdout_does_not_block_run(self):
        dt = load_dt()
        code = ("import subprocess, sys; "
                "subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(8)'], start_new_session=True)")
        start = time.monotonic()
        result = dt.run([sys.executable, "-c", code], ".", None)
        self.assertTrue(result["ok"], result)
        self.assertLess(time.monotonic() - start, 4, "run waited for a detached descendant to close the pipe")

    def test_timeout_with_detached_descendant_returns_and_reports_timeout(self):
        dt = load_dt()
        code = ("import subprocess, sys, time; "
                "subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(8)'], start_new_session=True); "
                "time.sleep(30)")
        start = time.monotonic()
        result = dt.run([sys.executable, "-c", code], ".", 1)
        self.assertTrue(result["timed_out"], result)
        self.assertLess(time.monotonic() - start, 5)

    def test_interrupt_kills_the_child_group(self):
        with tempfile.TemporaryDirectory() as tmp:
            pidfile = Path(tmp) / "pid"
            # A background-launched suite inherits SIGINT ignored; restore it so the signal means Ctrl-C.
            driver = ("import signal, sys; signal.signal(signal.SIGINT, signal.default_int_handler); "
                      "sys.path.insert(0, sys.argv[1]); import dt; "
                      "dt.run(['sh', '-c', 'echo $$ > \"$1\"; sleep 30', 'sh', sys.argv[2]], '.', None)")
            proc = subprocess.Popen([sys.executable, "-c", driver, str(ROOT / "tools"), str(pidfile)],
                                    stderr=subprocess.DEVNULL)
            pid = None
            try:
                deadline = time.monotonic() + 10
                while time.monotonic() < deadline and not (pidfile.exists() and pidfile.read_text().strip()):
                    time.sleep(0.05)
                pid = int(pidfile.read_text())
                proc.send_signal(signal.SIGINT)
                proc.wait(timeout=10)
                gone = False
                for _ in range(40):
                    try:
                        os.kill(pid, 0)
                    except ProcessLookupError:
                        gone = True
                        break
                    time.sleep(0.05)
                self.assertTrue(gone, "the apply outlived an interrupted dt")
            finally:
                proc.kill()
                if pid:
                    try:
                        os.killpg(pid, signal.SIGKILL)
                    except OSError:
                        pass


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
        self.assertTrue({"BROKEN", "WRONG", "REPLACED", "MISSING", "SHADOW", "DIRTY", "LONG", "BUILD", "DRIFT"} <= words, words)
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
