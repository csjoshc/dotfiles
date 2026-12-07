"""Exercise the Linux side of native WezTerm against real processes and files."""

import json
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from typing import IO, cast

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "wezterm" / "tests"))  # link-ok: the acceptance helper lives with the WezTerm suite it exercises
BRIDGE = REPO / "wezterm/wsl_bridge.py"  # link-ok: the bridge under test lives in wezterm/
HOOK = REPO / "wezterm/wsl.zsh"  # link-ok: the zsh hook under test lives in wezterm/


class WslBridgeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="wezterm-wsl-")
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.env = dict(os.environ, WEZTERM_AGENT_STATUS_DIR=str(self.root / "status"), WEZTERM_PANE="9321",
                        XDG_STATE_HOME=str(self.root / 'state'))

    def invoke(self, *args, check=True):
        return subprocess.run(
            [sys.executable, str(BRIDGE), *args], env=self.env,
            capture_output=True, text=True, check=check, timeout=15,
        )

    def test_control_checker_separates_normal_and_copy_mode_bindings(self):
        # Native show-keys --lua includes named tables after the global keys.
        # Contract: https://wezterm.org/cli/general.html (pinned native nightly).
        from types import SimpleNamespace
        from unittest.mock import patch

        import windows_wsl_test as acceptance  # link-ok: the acceptance helper lives with the WezTerm suite it exercises

        copy_only = """local act = wezterm.action
return {
  keys = {
    { key = 'c', mods = 'CTRL', action = act.DisableDefaultAssignment },
  },
  key_tables = {
    copy_mode = {
      { key = 'c', mods = 'CTRL', action = act.CopyMode 'Close' },
    },
  },
}
"""
        with patch.object(acceptance.subprocess, 'run', return_value=SimpleNamespace(
                returncode=0, stderr='', stdout=copy_only)):
            self.assertEqual(acceptance.ctrl_failures(Path('/wezterm'), Path('/config'), {}), [])
        global_capture = copy_only.replace('act.DisableDefaultAssignment', "act.SendString 'intercept'")
        with patch.object(acceptance.subprocess, 'run', return_value=SimpleNamespace(
                returncode=0, stderr='', stdout=global_capture)):
            self.assertEqual(len(acceptance.ctrl_failures(Path('/wezterm'), Path('/config'), {})), 1)

    def test_appearance_path_uses_wsl_state_directory(self):
        result = self.invoke('appearance-path')
        self.assertEqual(result.stdout.strip(), str(self.root / 'state/dotfiles/appearance'))

    def test_appearance_path_honors_shell_configured_state_directory(self):
        home = self.root / 'home'
        home.mkdir()
        (home / '.zshrc').write_text('export XDG_STATE_HOME="$HOME/custom-state"\n')
        self.env['HOME'] = str(home)
        self.env.pop('XDG_STATE_HOME', None)
        result = self.invoke('appearance-path')
        self.assertEqual(result.stdout.strip(), str(home / 'custom-state/dotfiles/appearance'))

    def fake_tmux(self, tmux_dir):
        """An installed-then-system pair: wsl appearance asks the server for WEZTERM_TMUX_DIR."""
        installed = self.root / '.local/bin/tmux'
        installed.parent.mkdir(parents=True)
        installed.write_text('#!/bin/sh\n'
                             'printf "%s\\n" "$*" >> "$FAKE_TMUX_LOG"\n'
                             'case "$*" in *show-environment*) printf "WEZTERM_TMUX_DIR=%s\\n" "$FAKE_TMUX_DIR";; esac\n')
        installed.chmod(0o755)
        system = self.root / 'bin/tmux'
        system.parent.mkdir(exist_ok=True)
        system.write_text('#!/bin/sh\necho "incompatible tmux" >&2\nexit 1\n')
        system.chmod(0o755)
        return dict(os.environ, HOME=str(self.root), PATH=str(system.parent) + ':/usr/bin:/bin',
                    XDG_STATE_HOME=str(self.root / 'state'),
                    WEZTERM_AGENT_STATUS_DIR=str(self.root / 'status'),
                    FAKE_TMUX_LOG=str(self.root / 'tmux.log'), FAKE_TMUX_DIR=str(tmux_dir))

    def test_appearance_apply_finds_installed_tmux_without_a_login_path(self):
        tmux_dir = self.root / 'tmux-themes'
        env = self.fake_tmux(tmux_dir)
        state = self.root / 'state/dotfiles/appearance'
        state.parent.mkdir(parents=True)
        for mode in ('dark', 'light'):
            state.write_text(mode + '\n')
            result = subprocess.run([sys.executable, str(BRIDGE), 'appearance-apply', 'gui-server'],
                                    env=env, capture_output=True, text=True, timeout=10, check=False)
            self.assertEqual(result.returncode, 0, result.stderr)
            log = self.root / 'tmux.log'
            self.assertTrue(log.exists(), 'installed tmux was not called')
            self.assertIn(f'-L gui-server source-file {tmux_dir}/theme-{mode}.conf', log.read_text())

    def test_appearance_toggle_updates_state_and_sources_the_server_theme_dir(self):
        tmux_dir = self.root / 'tmux-themes'
        env = self.fake_tmux(tmux_dir)
        env.pop('TMUX', None)
        result = subprocess.run([sys.executable, str(BRIDGE), 'appearance-toggle', 'custom-server'],
                                env=env, capture_output=True, text=True, timeout=10, check=True)
        self.assertEqual(result.stdout.strip(), 'light')
        self.assertEqual((self.root / 'state/dotfiles/appearance').read_text(), 'light\n')
        self.assertIn(f'-L custom-server source-file {tmux_dir}/theme-light.conf',
                      (self.root / 'tmux.log').read_text())

    def test_real_child_keeps_arguments_and_working_directory(self):
        cwd = self.root / "project O'Brien [notes]"
        cwd.mkdir()
        args = ["", "don't change ‘smart’ quotes", '"quoted"', "$HOME $(exit 7) `literal`", "trailing\\"]
        code = "import os,sys,json; print(json.dumps([os.getcwd(),sys.argv[1:]]))"
        result = self.invoke("run", str(cwd), sys.executable, "-c", code, *args)
        self.assertEqual(json.loads(result.stdout), [str(cwd), args])

    def test_real_child_failure_propagates(self):
        result = self.invoke("run", str(self.root), sys.executable, "-c", "raise SystemExit(17)", check=False)
        self.assertEqual(result.returncode, 17)

    def test_status_round_trip_and_clear_without_a_tty(self):
        for verb in ("waiting", "error", "done"):
            self.invoke("notify", verb, "9321")
            record = (self.root / "status" / "9321").read_text()
            self.assertRegex(record, rf"^{verb}:\d+\n$")
        self.invoke("notify", "clear", "9321")
        self.assertFalse((self.root / "status" / "9321").exists())

    def test_shared_agent_hook_reaches_the_wezterm_frontend(self):
        env = dict(self.env, WEZTERM_WSL_BRIDGE=str(BRIDGE), TMUX='', TMUX_PANE='')
        hook = BRIDGE.parents[1] / 'bin/agent-notify.sh'
        for state, attention in [('waiting', 'waiting'), ('processing', None), ('done', 'done'),
                                 ('error', 'error'), ('idle', None)]:
            result = subprocess.run(['bash', str(hook), state], env=env,
                                    capture_output=True, text=True, timeout=10)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout, '')
            record = self.root / 'status/9321'
            if attention:
                self.assertRegex(record.read_text(), rf'^{attention}:\d+\n$')
            else:
                self.assertFalse(record.exists())

    def test_non_numeric_pane_cannot_escape_status_directory(self):
        result = self.invoke("notify", "done", "../outside", check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("pane id must be numeric", result.stderr)
        self.assertFalse((self.root / "outside").exists())

    def test_processing_hook_uses_tab_title_on_the_verified_pty(self):
        import fcntl
        import pty
        import select
        import termios

        master, slave = pty.openpty()
        owner = None
        server = f'bridge-appearance-{os.getpid()}'
        try:
            subprocess.run(['tmux', '-L', server, 'new-session', '-d'], check=True)
            # appearance.py asks the server for its theme dir; tmux.conf publishes it the same way.
            subprocess.run(['tmux', '-L', server, 'set-environment', '-g', 'WEZTERM_TMUX_DIR',
                            str(BRIDGE.parent / 'tmux')], check=True)
            owner = subprocess.Popen(
                [sys.executable, '-c', 'import time; print("ready",flush=True); time.sleep(30)'],
                stdin=slave, stdout=subprocess.PIPE, stderr=subprocess.PIPE, start_new_session=True,
                preexec_fn=lambda: fcntl.ioctl(0, termios.TIOCSCTTY, 0))
            self.assertTrue(select.select([cast(IO[bytes], owner.stdout)], [], [], 5)[0], 'PTY owner did not start')
            self.assertEqual(cast(IO[bytes], owner.stdout).readline(), b'ready\n')
            start = Path(f'/proc/{owner.pid}/stat').read_text().rpartition(')')[2].split()[19]
            self.write_record(os.ttyname(slave), owner.pid, start)
            self.env['BOOTSTRAP_AGENT_NAME'] = 'UAT'
            appearance = self.root / 'state/dotfiles/appearance'
            appearance.parent.mkdir(parents=True)
            appearance.write_text('light\n')
            for mode, state, color in [('light', 'processing', b'\x1b]111\x1b\\'),
                                       ('light', 'waiting', b'\x1b]11;#f8e0c8\x1b\\'),
                                       ('light', 'error', b'\x1b]11;#f6d3dc\x1b\\'),
                                       ('light', 'done', b'\x1b]11;#d6eed3\x1b\\'),
                                       ('dark', 'error', b'\x1b]11;#4a2430\x1b\\'),
                                       ('dark', 'done', b'\x1b]11;#24392a\x1b\\')]:
                appearance.write_text(mode + '\n')
                result = self.invoke('notify', state, '9321')
                self.assertEqual(result.stdout, '', 'controls belong on the owned PTY, not hook stdout')
                output = b''
                deadline = time.monotonic() + 3
                while color not in output and time.monotonic() < deadline:
                    if select.select([master], [], [], .1)[0]:
                        output += os.read(master, 4096)
                self.assertTrue(output.startswith(f'\x1b]1;[{state}] UAT '.encode()), output)
                self.assertIn(color, output)
            self.invoke('notify', 'waiting', '9321')
            while select.select([master], [], [], .1)[0]:
                os.read(master, 4096)
            appearance.write_text('light\n')
            self.invoke('appearance-apply', server)
            bar = subprocess.check_output(['tmux', '-L', server, 'show-options', '-gv', '@th_bar'], text=True)
            self.assertEqual(bar.strip(), '#e6e9ef')
            self.assertTrue(select.select([master], [], [], 3)[0])
            self.assertIn(b'\x1b]11;#f8e0c8\x1b\\', os.read(master, 4096))
        finally:
            subprocess.run(['tmux', '-L', server, 'kill-server'], capture_output=True, check=False)
            if owner is not None:
                owner.terminate()
                owner.communicate(timeout=5)
            os.close(master)
            os.close(slave)

    def hook(self, script):
        env = dict(self.env, WEZTERM_WSL_BRIDGE=str(BRIDGE))
        return subprocess.run(
            ["zsh", "-fc", f"source {HOOK!s}; {script}"], env=env,
            capture_output=True, text=True, check=True, timeout=15,
        )

    def test_hook_records_cwd_on_start_and_cd_and_forgets_on_exit(self):
        cwd = self.root / 'a space é "q" \\'
        cwd.mkdir()
        record = self.root / "status" / "pane-9321.json"
        # The trailing `:` stops zsh exec-ing cat as its last command, which would skip zshexit.
        result = self.hook(f"cd {shlex.quote(str(cwd))}; cat {shlex.quote(str(record))}; :")
        state = json.loads(result.stdout.split("\x1b\\")[-1])
        self.assertEqual(state["cwd"], str(cwd))
        self.assertIn("a%20space%20%C3%A9%20%22q%22%20%5C", result.stdout)
        self.assertFalse(record.exists())

    def test_hook_marks_busy_around_commands(self):
        record = shlex.quote(str(self.root / "status" / "pane-9321.json"))
        # -c is how clone and fan-out start a program: busy before any preexec has fired.
        steps = f"cat {record}; echo; _wezterm_wsl_precmd; cat {record}; echo; _wezterm_wsl_preexec; cat {record}; :"
        lines = self.hook(steps).stdout.split("\x1b\\")[-1].split("\n")
        self.assertEqual([json.loads(line)["busy"] for line in lines if line], [True, False, True])

    def test_foreground_rejects_a_record_from_a_dead_shell(self):
        self.write_record("/dev/pts/0", 999999999, "1")
        self.assertEqual(self.invoke("foreground", "9321").stdout.strip(), "null")

    def test_live_pid_cannot_redirect_status_to_a_different_tty(self):
        import pty
        master, slave = pty.openpty()
        self.addCleanup(os.close, master)
        self.addCleanup(os.close, slave)
        # A live matching PID/start alone cannot authorize a tty named in JSON.
        stat = Path(f"/proc/{os.getpid()}/stat").read_text()
        self.write_record(os.ttyname(slave), os.getpid(), stat.rsplit(")", 1)[1].split()[19])
        self.invoke('notify', 'waiting', '9321')
        import select
        self.assertFalse(select.select([master], [], [], .1)[0], 'forged tty received an escape')
        self.assertEqual(self.invoke('foreground', '9321').stdout.strip(), 'null')

    def write_record(self, tty, pid, start):
        (self.root / "status").mkdir(exist_ok=True)
        record = {"cwd": str(self.root), "tty": tty, "pid": pid, "start": start}
        (self.root / "status" / "pane-9321.json").write_text(json.dumps(record))

    def live_program(self, directory, argv):
        """Start argv as pane 9321's foreground program on its own tty and record it for the bridge."""
        import fcntl
        import pty
        import termios

        master, slave = pty.openpty()
        self.addCleanup(os.close, master)
        self.addCleanup(os.close, slave)
        proc = subprocess.Popen(argv, cwd=directory, stdin=slave, stdout=slave, stderr=slave,
                                start_new_session=True,
                                preexec_fn=lambda: fcntl.ioctl(0, termios.TIOCSCTTY, 0))
        self.addCleanup(proc.wait)
        self.addCleanup(proc.terminate)
        start = Path(f'/proc/{proc.pid}/stat').read_text().rsplit(')', 1)[1].split()[19]
        self.write_record(os.ttyname(slave), proc.pid, start)
        return proc

    def test_clone_outside_git_preserves_the_live_program_directory_without_a_lease(self):
        root = self.root.resolve()
        # The bridge rejects an enclosing .git marker even when Git cannot open it.
        if any(os.path.lexists(parent / ".git") for parent in root.parents):
            fallback = tempfile.TemporaryDirectory(prefix="wezterm-plain-", dir="/var/tmp")
            self.addCleanup(fallback.cleanup)
            root = Path(fallback.name)
        directory = root / "plain O'Brien directory"
        directory.mkdir()
        argv = [sys.executable, '-c', 'import time; time.sleep(30)', "literal Ω O'Brien"]
        proc = self.live_program(directory, argv)
        receipt = json.loads(self.invoke('clone', '9321').stdout)
        self.assertEqual(receipt, {'cwd': str(directory), 'argv': argv})
        self.assertEqual(list(directory.iterdir()), [])
        self.assertIsNone(proc.poll())

    def test_sweep_starts_one_detached_pool_sweep_from_the_source_pane_repository(self):
        repo = self.root / "repo O'Brien"
        repo.mkdir()
        subprocess.run(['git', 'init', '-q', str(repo)], check=True, env=self.env)
        proc = self.live_program(repo, [sys.executable, '-c', 'import time; time.sleep(30)'])
        self.assertEqual(self.invoke('sweep', '9321').stdout, '')
        # The sweep is detached; its lock file in the repository is the first thing it creates.
        lock = repo / '.git' / 'bootstrap-lease-sweep.lock'
        deadline = time.monotonic() + 10
        while not lock.exists() and time.monotonic() < deadline:
            time.sleep(.05)
        self.assertTrue(lock.exists(), 'the detached sweep never reached the repository')
        self.assertIsNone(proc.poll())
        self.write_record("/dev/pts/0", 999999999, "1")
        self.assertEqual(self.invoke('sweep', '9321').stdout, '', 'a dead source pane sweeps nothing')

    @unittest.skipUnless(
        shutil.which("treehouse", path=f"{Path.home() / '.local/bin'}{os.pathsep}{os.environ.get('PATH', '')}"),
        "treehouse not installed",
    )
    def test_clone_leases_a_real_isolated_git_worktree(self):
        original_home = Path.home()
        self.env["PATH"] = str(original_home / ".local/bin") + os.pathsep + self.env["PATH"]
        self.env["HOME"] = str(self.root / "home")
        self.env["TREEHOUSE_ROOT"] = str(self.root / "pool")
        Path(self.env["HOME"]).mkdir()
        repo = self.root / "repo O'Brien"
        repo.mkdir()

        def git(*args):
            return subprocess.run(
                ["git", "-C", str(repo), *args], capture_output=True, text=True,
                check=True, timeout=15, env=self.env,
            ).stdout.strip()

        git("init", "--initial-branch=main")
        (repo / "tracked.txt").write_text("committed\n")
        nested = repo / "src" / "nested"
        nested.mkdir(parents=True)
        (nested / "source.txt").write_text("nested\n")
        git("add", "tracked.txt", "src/nested/source.txt")
        git("-c", "user.name=Test", "-c", "user.email=test@example.invalid", "commit", "-m", "fixture")
        (repo / "private-uncommitted.txt").write_text("do not copy")
        import fcntl
        import pty
        import termios
        master, slave = pty.openpty()
        self.addCleanup(os.close, master)
        self.addCleanup(os.close, slave)
        argv = [sys.executable, '-c', 'import time; time.sleep(30)', "literal Ω O'Brien"]
        proc = subprocess.Popen(argv, cwd=nested, stdin=slave, stdout=slave, stderr=slave,
                                start_new_session=True,
                                preexec_fn=lambda: fcntl.ioctl(0, termios.TIOCSCTTY, 0))
        self.addCleanup(proc.wait)
        self.addCleanup(proc.terminate)
        start = Path(f'/proc/{proc.pid}/stat').read_text().rsplit(')', 1)[1].split()[19]
        self.write_record(os.ttyname(slave), proc.pid, start)
        receipt = json.loads(self.invoke('clone', '9321').stdout)
        lease_root = Path(receipt['lease'])
        lease = Path(receipt['cwd'])
        self.assertEqual(receipt['argv'], argv)
        self.assertRegex(receipt['lease_id'], r'^[A-Za-z0-9_-]+$')
        self.assertTrue(receipt['holder'].startswith('bootstrap-'))
        self.assertTrue(lease_root.is_relative_to(self.root / "pool"))
        self.assertEqual(lease, lease_root / "src" / "nested")
        self.assertEqual((lease / "source.txt").read_text(), "nested\n")
        self.assertFalse((lease_root / "private-uncommitted.txt").exists())
        leased_head = subprocess.run(
            ["git", "-C", str(lease), "rev-parse", "HEAD"],
            capture_output=True, text=True, check=True, timeout=15,
        ).stdout.strip()
        self.assertEqual(leased_head, git("rev-parse", "HEAD"))
        self.invoke('return', json.dumps(receipt))
        forged = self.invoke('return', json.dumps(dict(receipt, pane='%1')), check=False)
        self.assertNotEqual(forged.returncode, 0)
        self.assertIn('cannot name a tmux pane', forged.stderr)


    def test_clone_refuses_unidentified_source_before_allocating(self):
        result = self.invoke('clone', '9321', check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('Cannot identify', result.stderr)

    def test_foreground_finds_real_process_argv_in_proc(self):
        import fcntl
        import pty
        import termios

        master, slave = pty.openpty()
        self.addCleanup(os.close, master)
        self.addCleanup(os.close, slave)
        def claim_terminal():
            fcntl.ioctl(0, termios.TIOCSCTTY, 0)

        argv = [sys.executable, "-c", "import time; time.sleep(30)", "O'Brien", "a b"]
        proc = subprocess.Popen(
            argv,
            stdin=slave, stdout=slave, stderr=slave, start_new_session=True,
            preexec_fn=claim_terminal,
        )
        self.addCleanup(proc.wait)
        self.addCleanup(proc.terminate)
        stat = Path(f"/proc/{proc.pid}/stat").read_text()
        self.write_record(os.ttyname(slave), proc.pid, stat.rsplit(")", 1)[1].split()[19])
        result = self.invoke("foreground", "9321")
        self.assertEqual(json.loads(result.stdout), argv)


if __name__ == "__main__":
    unittest.main()
