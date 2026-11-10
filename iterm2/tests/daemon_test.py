#!/usr/bin/env python3
"""Daemon tests against a fake iterm2 API: RPC wiring, clone, fan-out, agent status, focus look."""
import asyncio
import base64
import glob
import importlib.util
import json
import os
import re
import shlex
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from typing import Any
from unittest.mock import patch

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
import fake_iterm2 as fake  # noqa: E402

sys.modules["iterm2"] = fake
_spec = importlib.util.spec_from_file_location("bootstrap_daemon", os.path.join(ROOT, "agent.py"))
assert _spec is not None and _spec.loader is not None
daemon: Any = importlib.util.module_from_spec(_spec)  # tests reassign its module globals
_spec.loader.exec_module(daemon)
import iterm_profile as profile  # noqa: E402  (daemon put lib/ on sys.path)


def run(coro):
    return asyncio.run(coro)


class Base(unittest.TestCase):
    def setUp(self):
        fake.reset()
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        # Dark unless a test writes the appearance file; your own mode must not change results.
        self.enterContext(patch.dict(os.environ, XDG_STATE_HOME=os.path.join(self.tmp.name, "state")))
        self.app = fake.App()
        self.window = self.app.add_window()
        self.tab = self.window.current_tab
        self.origin = self.tab.sessions[0]
        self.d = daemon.Daemon(connection=object(), app=self.app)
        # Clone scripts carry argv; keep them in this test's folder, never the shared temp dir.
        self.scripts = os.path.join(self.tmp.name, "scripts")
        os.makedirs(self.scripts)
        self.d.script_dir = self.scripts
        shared = os.path.join(tempfile.gettempdir(), "bootstrap-clone-*.zsh")
        before = set(glob.glob(shared))
        self.addCleanup(lambda: self.assertEqual(set(glob.glob(shared)) - before, set()))
        self.argv = None
        self.real_procargs = daemon.procargs
        daemon.procargs = lambda pid: self.argv
        self.addCleanup(setattr, daemon, "procargs", self.real_procargs)
        self.lease_log = os.path.join(self.tmp.name, "lease.log")
        self.real_treehouse = daemon.TREEHOUSE
        self.addCleanup(setattr, daemon, "TREEHOUSE", self.real_treehouse)
        # The pool sweep is a detached process; record where it was asked for instead of running it.
        self.sweeps: list[str] = []
        self.enterContext(patch.object(daemon, "sweep_later", lambda env, cwd: self.sweeps.append(cwd)))

    def fake_treehouse(self, body):
        path = os.path.join(self.tmp.name, "treehouse")
        with open(path, "w") as f:
            f.write(f'#!/bin/sh\necho "$PWD $*" >> {shlex.quote(self.lease_log)}\n{body}\n')
        os.chmod(path, 0o755)
        daemon.TREEHOUSE = path

    def leases(self):
        # Every lease carries the clone label the sweep recognises; callers compare the rest.
        if not os.path.exists(self.lease_log):
            return []
        with open(self.lease_log) as f:
            lines = f.read().splitlines()
        label = r" --lease-holder bootstrap-fanout-[0-9a-f]{32}(?= |$)"
        for line in lines:
            self.assertRegex(line, label)
        return [re.sub(label, "", line) for line in lines]

    def repo(self):
        path = os.path.realpath(os.path.join(self.tmp.name, "repo"))
        os.makedirs(path)
        subprocess.run(["git", "init", "-q", "-b", "feat/x", path], check=True)
        return path

    def script_of(self, session):
        command = session.created_with["values"].get("command")
        if not command:
            return None
        path = command.split("source ", 1)[1].rstrip("'")
        with open(path) as f:
            return f.read()


class RegistrationTests(Base):
    def test_registers_exactly_the_rpcs_the_profile_binds(self):
        run(self.d.register())
        bound = {text[:-2] for _c, _m, text, _d in profile.RPC_KEYS}
        self.assertEqual(sorted(fake.REGISTERED), sorted(bound))

    def test_startup_applies_managed_preferences_and_default_profile(self):
        run(self.d.apply_preferences())
        self.assertEqual(fake.PREFERENCES, list(profile.PREFERENCES))
        run(self.d.make_default_profile(attempts=1, delay=0))
        self.assertEqual(fake.DEFAULTS, [profile.GUID])

    def test_default_profile_waits_for_dynamic_profiles_to_load(self):
        fake.PROFILES["present"] = False

        async def go():
            task = asyncio.create_task(self.d.make_default_profile(attempts=50, delay=0.01))
            await asyncio.sleep(0.03)
            fake.PROFILES["present"] = True
            await task

        run(go())
        self.assertEqual(fake.DEFAULTS, [profile.GUID])

    def test_single_instance_lock(self):
        path = os.path.join(self.tmp.name, "daemon.lock")
        first = daemon.acquire_lock(path)
        self.assertIsNotNone(first)
        self.assertIsNone(daemon.acquire_lock(path))
        first.close()
        again = daemon.acquire_lock(path)
        self.assertIsNotNone(again)
        again.close()

    @unittest.skipUnless(sys.platform == "darwin", "procargs reads sysctl KERN_PROCARGS2, macOS only")
    def test_procargs_reads_this_process(self):
        argv = self.real_procargs(os.getpid())
        self.assertEqual(argv[-len(sys.argv):], sys.argv)


class ScrollbackTests(Base):
    def setUp(self):
        super().setUp()
        self.home = Path(self.tmp.name).resolve() / "home space café"
        self.home.mkdir()
        self.enterContext(patch.dict(os.environ, HOME=str(self.home)))
        self.origin.variables["path"] = str(self.home)
        self.origin.scrollback = ["history marker"]
        self.origin.screen = ["visible marker", ""]
        self.origin.overflow = 7

    def assert_saved_scrollback(self, directory):
        paths = list(directory.glob("scrollback-*.txt"))
        self.assertEqual(len(paths), 1)
        self.assertEqual(paths[0].read_text(), "history marker\nvisible marker\n")
        self.assertEqual(len(self.origin.injected), 1)
        clipboard, notice = self.origin.injected[0].split("\a", 1)
        self.assertTrue(clipboard.startswith("\033]52;c;"))
        decoded = base64.b64decode(clipboard.removeprefix("\033]52;c;"), validate=True).decode("utf-8")
        self.assertEqual(decoded, str(paths[0]))
        self.assertEqual(notice, f"\033]9;Saved scrollback: {paths[0]}\a")

    def test_save_scrollback_copies_repo_root_path_from_nested_cwd(self):
        repo = self.home / "repo space café"
        repo.mkdir()
        subprocess.run(["git", "init", "-q", str(repo)], check=True)
        nested = repo / "nested"
        nested.mkdir()
        self.origin.variables["path"] = str(nested)
        run(self.d.save_scrollback(self.origin.session_id))
        self.assert_saved_scrollback(repo / ".agent-local" / "handoff")
        self.assertFalse((nested / ".agent-local" / "handoff").exists())
        self.assertFalse((self.home / ".agent-local" / "handoff").exists())

    def test_save_scrollback_copies_home_path_without_repo(self):
        for cwd in (str(self.home), None):
            with self.subTest(cwd=cwd):
                self.origin.variables["path"] = cwd
                self.origin.injected.clear()
                with patch.object(daemon.time, "strftime", return_value="scrollback-20261029-010203.txt"):
                    run(self.d.save_scrollback(self.origin.session_id))
                self.assert_saved_scrollback(self.home / ".agent-local" / "handoff")

    def test_save_scrollback_does_not_copy_after_write_failure(self):
        with patch("builtins.open", side_effect=OSError("disk full")):
            with self.assertRaisesRegex(OSError, "disk full"):
                run(self.d.save_scrollback(self.origin.session_id))
        self.assertEqual(self.origin.injected, [])
        self.assertEqual(list((self.home / ".agent-local" / "handoff").iterdir()), [])


class CloneTests(Base):
    def test_clone_relaunches_program_in_leased_worktree_without_typing(self):
        repo = self.repo()
        leased = os.path.join(self.tmp.name, "wt-1")
        self.fake_treehouse(f"echo {leased}")
        self.origin.variables.update({"path": repo, "jobPid": 42})
        self.argv = ["claude", "--model", "a b"]
        run(self.d.clone(None, True))
        new = self.tab.sessions[-1]
        self.assertEqual(len(self.tab.sessions), 2)
        call = new.created_with
        self.assertTrue(call["vertical"])
        self.assertEqual(call["profile"], profile.NAME)
        self.assertEqual(call["values"]["initial_directory_mode"].value, "Yes")
        self.assertEqual(call["values"]["custom_directory"], leased)
        self.assertEqual(call["values"]["use_custom_command"], "Yes")
        script = self.script_of(new)
        self.assertIn("claude --model 'a b'", script)
        self.assertNotIn("bootstrap:", script)
        self.assertEqual(self.leases(), [f"{repo} get --lease --no-fetch --base feat/x"])
        self.assertEqual(self.origin.injected, [])
        self.assertEqual(self.sweeps, [repo], "idle leases are swept once the clone is placed")

    def test_split_command_really_runs_the_program_and_removes_its_script(self):
        # Run the Command string the way iTerm2 would, with an empty zsh config and no tty.
        repo = self.repo()
        self.fake_treehouse(f"echo {repo}")
        self.origin.variables.update({"path": repo, "jobPid": 42})
        self.argv = ["printf", "%s|", "a b", "it's"]
        run(self.d.clone(None, True))
        command = self.tab.sessions[-1].created_with["values"]["command"]
        zdot = os.path.join(self.tmp.name, "zdot")
        os.makedirs(zdot)
        out = subprocess.run(
            shlex.split(command), capture_output=True, text=True, stdin=subprocess.DEVNULL,
            env={**os.environ, "ZDOTDIR": zdot}, timeout=10,
        )
        self.assertIn("a b|it's|", out.stdout)
        script = command.split("source ", 1)[1].rstrip("'")
        self.assertFalse(os.path.exists(script))

    def test_startup_sweeps_stale_clone_scripts_only(self):
        stale = os.path.join(self.scripts, "bootstrap-clone-old.zsh")
        fresh = os.path.join(self.scripts, "bootstrap-clone-new.zsh")
        other = os.path.join(self.scripts, "unrelated.zsh")
        for path in (stale, fresh, other):
            open(path, "w").close()
        past = time.time() - 3600
        os.utime(stale, (past, past))
        os.utime(other, (past, past))
        self.d.sweep_scripts()
        self.assertFalse(os.path.exists(stale))
        self.assertTrue(os.path.exists(fresh))
        self.assertTrue(os.path.exists(other))

    def test_clone_down_splits_stacked(self):
        self.origin.variables.update({"path": self.tmp.name, "jobPid": 42})
        self.argv = ["-zsh"]
        run(self.d.clone(None, False))
        self.assertFalse(self.tab.sessions[-1].created_with["vertical"])

    def test_bare_shell_gets_plain_split_in_same_folder_without_lease(self):
        self.fake_treehouse("exit 1")
        self.origin.variables.update({"path": self.tmp.name, "jobPid": 42})
        self.argv = ["-zsh"]
        run(self.d.clone(None, True))
        values = self.tab.sessions[-1].created_with["values"]
        self.assertEqual(values["custom_directory"], self.tmp.name)
        self.assertNotIn("command", values)
        self.assertEqual(self.leases(), [])
        self.assertEqual(self.sweeps, [])

    def test_failed_lease_opens_visible_plain_shell_in_source_folder(self):
        repo = self.repo()
        self.fake_treehouse("echo pool exhausted >&2; exit 3")
        self.origin.variables.update({"path": repo, "jobPid": 42})
        self.argv = ["claude"]
        run(self.d.clone(None, True))
        new = self.tab.sessions[-1]
        self.assertEqual(new.created_with["values"]["custom_directory"], repo)
        script = self.script_of(new)
        self.assertIn("No worktree, opened a shell: pool exhausted", script)
        self.assertNotIn("\nclaude", script)

    def test_outside_a_repo_clones_the_program_without_a_worktree(self):
        self.fake_treehouse("exit 0")
        self.origin.variables.update({"path": self.tmp.name, "jobPid": 42})
        self.argv = ["claude"]
        run(self.d.clone(None, True))
        script = self.script_of(self.tab.sessions[-1])
        self.assertIn("\nclaude\n", script)
        self.assertEqual(self.tab.sessions[-1].created_with["values"]["custom_directory"], self.tmp.name)
        self.assertEqual(self.leases(), [])

    def test_unreadable_program_opens_visible_plain_shell(self):
        self.origin.variables.update({"path": self.tmp.name, "jobPid": 42})
        self.argv = None
        run(self.d.clone(None, True))
        script = self.script_of(self.tab.sessions[-1])
        self.assertIn("Could not read the running program", script)

    def test_second_clone_while_one_is_in_flight_is_ignored(self):
        repo = self.repo()
        self.fake_treehouse(f"sleep 0.3; echo {self.tmp.name}/wt")
        self.origin.variables.update({"path": repo, "jobPid": 42})
        self.argv = ["claude"]

        async def go():
            await asyncio.gather(self.d.clone(None, True), self.d.clone(None, True))

        run(go())
        self.assertEqual(len(self.tab.sessions), 2)

    def test_slow_lease_is_killed_and_reported(self):
        repo = self.repo()
        self.fake_treehouse("sleep 5")
        self.d.lease_timeout = 0.2
        self.origin.variables.update({"path": repo, "jobPid": 42})
        self.argv = ["claude"]
        run(self.d.clone(None, True))
        self.assertIn("timed out", self.script_of(self.tab.sessions[-1]))


@unittest.skipUnless(shutil.which("treehouse"), "requires installed Treehouse")
class RealTreehouseTests(Base):
    def test_two_clones_get_distinct_pool_leases_at_the_source_revision(self):
        home = Path(self.tmp.name).resolve() / "home"
        home.mkdir()
        pool = Path(self.tmp.name).resolve() / "pool"
        env = dict(HOME=str(home), TREEHOUSE_ROOT=str(pool), GIT_CONFIG_NOSYSTEM="1",
                   GIT_CONFIG_GLOBAL=str(home / ".gitconfig"))
        self.enterContext(patch.dict(os.environ, env))
        repo = self.repo()
        subprocess.run(["git", "-C", repo, "-c", "user.name=T", "-c", "user.email=t@example.invalid",
                        "commit", "-qm", "init", "--allow-empty"], check=True)
        revision = subprocess.check_output(["git", "-C", repo, "rev-parse", "HEAD"], text=True).strip()
        daemon.TREEHOUSE = shutil.which("treehouse")
        self.origin.variables.update({"path": repo, "jobPid": 42})
        self.argv = ["sleep", "30"]
        leases = []
        try:
            for _ in range(2):
                run(self.d.clone(self.origin.session_id, True))
                directory = self.tab.sessions[-1].created_with["values"]["custom_directory"]
                leases.append(directory)
                self.assertTrue(Path(directory).resolve().is_relative_to(pool))
                head = subprocess.check_output(["git", "-C", directory, "rev-parse", "HEAD"], text=True).strip()
                self.assertEqual(head, revision)
            self.assertEqual(len(set(leases)), 2)
            self.assertNotIn(repo, leases)
        finally:
            for lease in leases:
                subprocess.run([daemon.TREEHOUSE, "return", lease], cwd=repo, capture_output=True, timeout=20)


class FanOutTests(Base):
    # pane.fan_out follows the clone contract: an agent never starts a second copy in the source
    # checkout. wezterm/tests/logic_test.lua F1..F6 assert the same for the WezTerm half.
    def test_fan_out_fills_an_even_grid_with_the_program_in_its_own_worktree_each(self):
        repo = self.repo()
        self.fake_treehouse(f'echo {self.tmp.name}/wt-$(($(wc -l < {shlex.quote(self.lease_log)})))')
        self.origin.variables.update({"path": repo, "jobPid": 42})
        self.argv = ["claude"]
        run(self.d.fan_out(None))
        self.assertEqual(len(self.tab.sessions), 4)
        cwds = []
        for cell in self.tab.sessions[1:]:
            self.assertEqual(cell.created_with["profile"], profile.NAME)
            cwds.append(cell.created_with["values"]["custom_directory"])
            self.assertIn("\nclaude\n", self.script_of(cell))
        self.assertEqual(sorted(cwds), [f"{self.tmp.name}/wt-{n}" for n in (1, 2, 3)])
        self.assertEqual(self.leases(), [f"{repo} get --lease --no-fetch --base feat/x"] * 3)
        self.assertEqual(self.sweeps, [repo], "one sweep after the grid, never one per cell")
        verticals = [c.created_with["vertical"] for c in self.tab.sessions[1:]]
        self.assertEqual(sorted(verticals), [False, False, True])
        layout = self.tab.layouts[-1]
        self.assertEqual(set(layout.values()), {fake.Size(80, 22)})
        self.assertIs(self.tab.current_session, self.origin)

    def test_fan_out_pins_explicit_codex_cwd_to_each_lease(self):
        repo = self.repo()
        self.fake_treehouse(f'echo {self.tmp.name}/wt-$(($(wc -l < {shlex.quote(self.lease_log)})))')
        self.origin.variables.update({"path": repo, "jobPid": 42})
        self.argv = ["codex", "-C", repo]
        run(self.d.fan_out(None))
        for cell in self.tab.sessions[1:]:
            lease = cell.created_with["values"]["custom_directory"]
            script = self.script_of(cell)
            self.assertIn(shlex.join(["codex", "-C", lease]), script)
            self.assertNotIn(shlex.join(["codex", "-C", repo]), script)

    def test_fan_out_refuses_saved_codex_session_before_leasing(self):
        repo = self.repo()
        self.fake_treehouse(f"echo {self.tmp.name}/wt")
        self.origin.variables.update({"path": repo, "jobPid": 42})
        self.argv = ["codex", "resume", "source-session"]
        run(self.d.fan_out(None))
        self.assertEqual(self.leases(), [])
        for cell in self.tab.sessions[1:]:
            script = self.script_of(cell)
            self.assertIn("Codex resume cloning needs a verified distinct-session fork", script)
            self.assertNotIn("\ncodex ", script)

    def test_fan_out_of_a_bare_shell_shares_the_folder_without_leases(self):
        self.fake_treehouse("exit 1")
        self.origin.variables.update({"path": self.tmp.name, "jobPid": 42})
        self.argv = ["-zsh"]
        run(self.d.fan_out(None))
        self.assertEqual(len(self.tab.sessions), 4)
        for cell in self.tab.sessions[1:]:
            self.assertEqual(cell.created_with["values"]["custom_directory"], self.tmp.name)
            self.assertNotIn("command", cell.created_with["values"])
        self.assertEqual(self.leases(), [])
        self.assertEqual(self.sweeps, [])

    def test_fan_out_keeps_the_grid_but_opens_shells_where_a_lease_fails(self):
        repo = self.repo()
        # The pool has room for one more worktree; later cells must not fall back to the checkout.
        self.fake_treehouse(f'[ "$(wc -l < {shlex.quote(self.lease_log)})" -le 1 ] && echo {self.tmp.name}/wt-1'
                            " || { echo pool exhausted >&2; exit 3; }")
        self.origin.variables.update({"path": repo, "jobPid": 42})
        self.argv = ["claude"]
        run(self.d.fan_out(None))
        self.assertEqual(len(self.tab.sessions), 4)
        cells = [(c, self.script_of(c)) for c in self.tab.sessions[1:]]
        shells = [(c, s) for c, s in cells if "\nclaude\n" not in s]
        self.assertEqual(len(shells), 2)
        for cell, script in shells:
            self.assertEqual(cell.created_with["values"]["custom_directory"], repo)
            self.assertIn("No worktree, opened a shell: pool exhausted", script)
        self.assertIs(self.tab.current_session, self.origin)

    def test_fan_out_of_an_agent_outside_a_repo_runs_in_the_source_directory(self):
        self.fake_treehouse("exit 0")
        self.origin.variables.update({"path": self.tmp.name, "jobPid": 42})
        self.argv = ["claude", "--model", "literal value"]
        run(self.d.fan_out(None))
        self.assertEqual(len(self.tab.sessions), 4)
        for cell in self.tab.sessions[1:]:
            script = self.script_of(cell)
            self.assertIn(shlex.join(self.argv), script)
            self.assertEqual(cell.created_with["values"]["custom_directory"], self.tmp.name)
        self.assertEqual(self.leases(), [])

    def test_failed_fan_out_split_reports_the_retained_lease(self):
        repo = self.repo()
        leased = os.path.join(self.tmp.name, "wt-1")
        self.fake_treehouse(f"echo {leased}")
        self.origin.variables.update({"path": repo, "jobPid": 42})
        self.argv = ["claude"]
        messages: list[str] = []
        old_log = daemon.log
        daemon.log = messages.append
        self.addCleanup(setattr, daemon, "log", old_log)

        async def reject(**kwargs):
            raise RuntimeError("split refused")

        self.origin.async_split_pane = reject
        with self.assertRaisesRegex(RuntimeError, "split refused"):
            run(self.d.fan_out(None))
        self.assertTrue(any(leased in message and "retained" in message for message in messages), messages)
        self.assertEqual(os.listdir(self.scripts), [])

    def test_fan_out_too_small_does_nothing(self):
        self.origin.grid_size = fake.Size(70, 20)
        run(self.d.fan_out(None))
        self.assertEqual(len(self.tab.sessions), 1)


class StatusTests(Base):
    def setUp(self):
        super().setUp()
        self.other = fake.Session(self.tab)
        self.tab.sessions.append(self.other)
        self.now = int(daemon.time.time())

    def event(self, verb, session):
        return {"verb": verb, "session": session.session_id, "ts": self.now}

    def test_event_on_the_focused_pane_is_seen_at_once(self):
        run(self.d.apply_event(self.event("waiting", self.origin)))
        status = self.origin.variables["user.agent_status"]
        self.assertEqual(self.origin.variables["user.agent_seen"], status)
        self.assertFalse(any("21337;status=Waiting" in i for i in self.origin.injected))
        self.assertTrue(self.origin.injected[-1].startswith("\033]111\a"))

    def test_event_on_a_background_pane_flags_it_and_colors_the_whole_tab(self):
        run(self.d.apply_event(self.event("waiting", self.other)))
        self.assertTrue(any("status=Waiting" in i for i in self.other.injected))
        for s in self.tab.sessions:
            self.assertTrue(s.last("use_tab_color"))
        run(self.d.apply_event(self.event("clear", self.other)))
        for s in self.tab.sessions:
            self.assertFalse(s.last("use_tab_color"))

    def test_notifies_when_the_app_is_in_the_background(self):
        self.app.app_active = False
        run(self.d.apply_event(self.event("waiting", self.origin)))
        self.assertTrue(any("\033]9;Agent is waiting" in i for i in self.origin.injected))

    def test_error_paints_red_and_requests_attention(self):
        self.app.app_active = False
        run(self.d.apply_event(self.event("error", self.other)))
        self.assertTrue(any("status=Failed;indicator=#f38ba8" in i for i in self.other.injected))
        self.assertTrue(any("RequestAttention=once" in i for i in self.other.injected))
        self.assertTrue(any("\033]9;Agent failed" in i for i in self.other.injected))
        for s in self.tab.sessions:
            self.assertEqual(s.last("tab_color").rgb, (0xF3, 0x8B, 0xA8))

    def test_focus_marks_seen_without_touching_pane_transparency(self):
        run(self.d.apply_event(self.event("done", self.other)))
        self.app.focus(self.other)
        run(self.d.on_focus())
        self.assertEqual(self.other.variables["user.agent_seen"], self.other.variables["user.agent_status"])
        for s in self.tab.sessions:
            self.assertIsNone(s.last("transparency"))

    def test_dimming_deepens_while_iterm2_is_in_the_background(self):
        run(self.d.on_focus())
        self.assertEqual(fake.PREFERENCES, [])  # startup already applied the pane amount
        self.app.app_active = False
        run(self.d.on_focus())
        run(self.d.on_focus())
        self.app.app_active = True
        run(self.d.on_focus())
        self.assertEqual(
            fake.PREFERENCES,
            [("SplitPaneDimmingAmount", 0.36), ("SplitPaneDimmingAmount", 0.28)],
        )

    def test_concurrent_event_and_focus_leave_consistent_state(self):
        # Focus reads the old status, an event lands mid-way; seen must not roll back to it.
        self.other.variables["user.agent_status"] = "waiting:1"
        self.app.focus(self.other)

        async def go():
            await asyncio.gather(self.d.on_focus(), self.d.apply_event(self.event("done", self.other)))

        run(go())
        self.assertEqual(self.other.variables["user.agent_status"], f"done:{self.now}")
        self.assertEqual(self.other.variables["user.agent_seen"], f"done:{self.now}")

    def test_closed_session_does_not_stop_focus_handling(self):
        self.app.focus(self.other)
        self.other.closed = True
        run(self.d.safe_focus())
        self.other.closed = False
        self.other.variables["user.agent_status"] = "waiting:1"
        run(self.d.safe_focus())
        self.assertEqual(self.other.variables["user.agent_seen"], "waiting:1")

    def test_reconcile_restores_flags_and_clears_leftovers(self):
        self.other.variables["user.agent_status"] = f"waiting:{self.now}"
        self.origin.variables.update({"user.agent_status": "done:1", "user.agent_seen": "done:1"})
        run(self.d.reconcile())
        self.assertTrue(any("status=Waiting" in i for i in self.other.injected))
        self.assertEqual(self.origin.injected, [])
        for s in self.tab.sessions:
            self.assertTrue(s.last("use_tab_color"))

    def test_reconcile_drops_the_old_per_pane_transparency(self):
        self.origin.base_transparency = 0.05
        self.other.base_transparency = 0.08
        foreign = fake.Session(self.tab)
        foreign.guid, foreign.base_transparency = "other-profile", 0.3
        self.tab.sessions.append(foreign)
        run(self.d.reconcile())
        self.assertEqual(self.origin.last("transparency"), 0)
        self.assertEqual(self.other.last("transparency"), 0)
        self.assertIsNone(foreign.last("transparency"))
        before = len(self.origin.properties)
        run(self.d.reconcile())
        self.assertEqual(len(self.origin.properties), before)

    def test_jump_marks_the_target_seen_so_repeat_presses_move_on(self):
        third = fake.Session(self.tab)
        self.tab.sessions.append(third)
        self.other.variables["user.agent_status"] = "waiting:1"
        third.variables["user.agent_status"] = "waiting:2"
        run(self.d.jump(None))
        self.assertIs(self.tab.current_session, self.other)
        run(self.d.jump(None))
        self.assertIs(self.tab.current_session, third)
        # No focus event ran in between; the first target must not come back.
        run(self.d.jump(None))
        self.assertIs(self.tab.current_session, third)

    def test_listener_survives_garbage_and_applies_the_next_event(self):
        sock_path = os.path.join(tempfile.mkdtemp(dir="/tmp"), "n.sock")
        os.environ["ITERM2_NOTIFY_SOCK"] = sock_path
        self.addCleanup(os.environ.pop, "ITERM2_NOTIFY_SOCK", None)

        async def go():
            task = asyncio.create_task(self.d.listen())
            for _ in range(100):
                if os.path.exists(sock_path):
                    break
                await asyncio.sleep(0.01)
            out = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
            out.sendto(b"not json", sock_path)
            self.origin.broken = True
            out.sendto(json.dumps(self.event("waiting", self.origin)).encode(), sock_path)
            out.sendto(json.dumps(self.event("waiting", self.other)).encode(), sock_path)
            out.close()
            for _ in range(100):
                if "user.agent_status" in self.other.variables:
                    break
                await asyncio.sleep(0.01)
            task.cancel()

        run(go())
        self.assertTrue(self.other.variables["user.agent_status"].startswith("waiting:"))


class AppearanceTests(Base):
    def setUp(self):
        super().setUp()
        self.d.profile_path = os.path.join(self.tmp.name, "DynamicProfiles", "bootstrap.json")
        self.d.staging = os.path.join(self.tmp.name, "staging")
        os.makedirs(os.path.dirname(self.d.profile_path))
        Path(self.d.profile_path).write_text(profile.dynamic_profiles_json("dark"))

    def test_toggle_writes_the_mode_recolors_the_profile_and_flips_the_tab_style(self):
        for mode, tab_style in (("light", 0), ("dark", 1)):
            with self.subTest(mode=mode):
                run(self.d.toggle_appearance())
                self.assertEqual(profile.appearance(), mode)
                self.assertEqual(Path(self.d.profile_path).read_text(), profile.dynamic_profiles_json(mode))
                self.assertEqual(fake.PREFERENCES[-1], ("TabStyleWithAutomaticOption", tab_style))
        self.assertEqual(os.listdir(os.path.dirname(self.d.profile_path)), ["bootstrap.json"])

    def test_a_flagged_pane_takes_the_light_tint(self):
        other = fake.Session(self.tab)
        self.tab.sessions.append(other)
        run(self.d.apply_event({"verb": "waiting", "session": other.session_id, "ts": int(time.time())}))
        self.assertTrue(any("\033]11;#4a3524" in i for i in other.injected))
        run(self.d.toggle_appearance())
        self.assertTrue(any("\033]11;#f8e0c8" in i for i in other.injected))

    def test_focus_catches_up_with_a_toggle_from_wezterm(self):
        path = Path(profile.appearance_path())
        path.parent.mkdir(parents=True)
        path.write_text("light\n")
        run(self.d.safe_focus())
        self.assertEqual(self.d.mode, "light")
        self.assertEqual(Path(self.d.profile_path).read_text(), profile.dynamic_profiles_json("light"))

    def test_without_an_installed_profile_there_is_nothing_to_recolor(self):
        os.remove(self.d.profile_path)
        run(self.d.toggle_appearance())
        self.assertFalse(os.path.exists(self.d.profile_path))
        self.assertEqual(profile.appearance(), "light")


class HelpTests(Base):
    def test_help_lists_every_shortcut_in_an_alert(self):
        run(self.d.shortcut_help(None))
        text = fake.ALERTS[-1].subtitle
        for _group, keys, desc in profile.SHORTCUTS:
            self.assertIn(f"{keys}  {desc}", text)


if __name__ == "__main__":
    unittest.main(verbosity=1)
