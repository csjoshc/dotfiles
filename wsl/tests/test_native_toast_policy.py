"""Native notification claims use real PTY owners and atomic private storage."""
from __future__ import annotations

import fcntl
import os
import pty
import runpy
import select
import sqlite3
import subprocess
import sys
import termios
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from typing import IO, TYPE_CHECKING, cast
from unittest.mock import patch

import pytest
import test_terminal_target as support

if TYPE_CHECKING:
    from pathlib import Path

ROOT = support.ROOT


class NativeToastPolicyTests(unittest.TestCase):
    root: Path
    shell = support.TerminalTargetTests.shell

    def setUp(self):
        support.TerminalTargetTests.setUp(self)
        self.env_patch = patch.dict(os.environ, HOME=str(self.root), WT_SESSION='native-test', TMUX='')
        self.env_patch.start()
        self.addCleanup(self.env_patch.stop)
        with patch.object(sys, 'path', [str(ROOT/'wsl'), *sys.path]):
            self.api = runpy.run_path(str(ROOT/'wsl/native_toast_policy.py'))
        self.owner_process, self.tty, self.owner = self.shell()
        self.fd = os.open(self.tty, os.O_WRONLY|os.O_NOCTTY)
        self.addCleanup(os.close, self.fd)
        self.counter = 0

    def token(self, state='waiting', age=0):
        self.counter += 1
        return f'v1:{state}:{int(time.time()*1000)-int(age*1000)}:{self.counter:016x}'

    def observe(self, state='waiting', focus='unfocused', token=None):
        token = token or self.token(state)
        return token, self.api['observe'](self.owner, state, token, focus, self.fd)

    def test_fresh_observation_claims_and_takes_once_then_records_result(self):
        token, claimed = self.observe()
        self.assertTrue(claimed)
        self.assertFalse(self.observe(token=token)[1])
        self.assertTrue(self.api['take'](self.owner, token))
        self.assertFalse(self.api['take'](self.owner, token))
        self.api['result'](self.owner, token, 'sent')
        status = self.api['status'](self.owner)
        self.assertEqual(status['last_result'], 'sent:'+token)
        self.assertEqual(status['current'], token)

    def test_focused_unknown_stale_future_and_processing_observations_do_not_become_late(self):
        for state, focus, age in [('waiting', 'focused', 0), ('done', 'unknown', 0),
            ('waiting', 'unfocused', 31), ('done', 'unfocused', -5), ('processing', 'unfocused', 0)]:
            with self.subTest(state=state, focus=focus, age=age):
                token, claimed = self.observe(state, focus, self.token(state, age))
                self.assertFalse(claimed)
                self.assertFalse(self.observe(state, 'unfocused', token)[1])
                self.assertFalse(self.api['take'](self.owner, token))

    def test_new_state_or_focus_acknowledgement_cancels_a_pending_worker(self):
        first, claimed = self.observe()
        self.assertTrue(claimed)
        self.observe('clear', 'focused')
        self.assertFalse(self.api['take'](self.owner, first))
        self.assertFalse(self.observe(token=first)[1], 'replay cannot resurrect the old event')
        second, claimed = self.observe('done')
        self.assertTrue(claimed)
        self.observe('done', 'focused', second)
        self.assertFalse(self.api['take'](self.owner, second))
        third, claimed = self.observe()
        self.assertTrue(claimed)
        later = time.time()+31
        with patch.object(self.api['time'], 'time', return_value=later):
            self.assertFalse(self.api['take'](self.owner, third), 'worker must recheck age')

    def test_wrong_pty_session_stale_owner_and_invalid_event_are_rejected(self):
        _, other_tty, _ = self.shell()
        other = os.open(other_tty, os.O_WRONLY|os.O_NOCTTY)
        try:
            with self.assertRaises(ValueError):
                self.api['observe'](self.owner, 'waiting', self.token(), 'unfocused', other)
        finally: os.close(other)
        for state, token, focus in [('done', self.token('waiting'), 'unfocused'),
            ('waiting', 'untrusted;token', 'unfocused'), ('waiting', self.token(), 'guess')]:
            with self.assertRaises(ValueError): self.api['observe'](self.owner, state, token, focus, self.fd)
        with patch.dict(os.environ, WT_SESSION='different-window'):
            with self.assertRaises(ValueError): self.observe()
        pending, claimed = self.observe()
        self.assertTrue(claimed)
        self.owner_process.terminate()
        self.owner_process.wait(timeout=3)
        with self.assertRaises((OSError, ValueError)): self.observe()
        with self.assertRaises((OSError, ValueError)): self.api['take'](self.owner, pending)

    def test_direct_parent_owner_matches_real_controlling_tty_and_explicit_failure_never_falls_back(self):
        helper = self.root/'owner-probe.py'
        helper.write_text('import os,sys\nsys.path.insert(0,'+repr(str(ROOT/'wsl'))+')\n'
            'from native_toast_policy import resolve_owner\n'
            'try:\n fd=os.open("/dev/tty",os.O_WRONLY|os.O_NOCTTY); print(resolve_owner(fd),flush=True)\n'
            'except (OSError,ValueError) as error: print("error:"+type(error).__name__,flush=True)\n')
        for explicit in ('', 'stale-explicit-owner'):
            master, slave = pty.openpty()
            tty = os.ttyname(slave)
            process = subprocess.Popen(['zsh', '-dfc', 'python3 "$1"; read -r answer', 'probe', str(helper)],
                env=dict(os.environ, BOOTSTRAP_TERMINAL_TARGET=explicit), stdin=slave,
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, start_new_session=True,
                preexec_fn=lambda: fcntl.ioctl(0, termios.TIOCSCTTY, 0))
            os.close(slave)
            try:
                self.assertTrue(select.select([process.stdout], [], [], 5)[0])
                value = cast(IO[bytes], process.stdout).readline().decode().strip()
                if explicit:
                    self.assertEqual(value, 'error:ValueError')
                else:
                    self.assertEqual(value.split(':')[1], str(process.pid))
                    self.assertEqual('/dev/pts/'+value.split(':')[3], tty)
            finally:
                process.terminate(); process.communicate(timeout=3); os.close(master)

    def test_twelve_concurrent_claims_and_takes_have_one_winner(self):
        token = self.token()
        with ThreadPoolExecutor(max_workers=12) as pool:
            claims = list(pool.map(lambda _: self.observe(token=token)[1], range(12)))
        self.assertEqual(claims.count(True), 1)
        with ThreadPoolExecutor(max_workers=12) as pool:
            takes = list(pool.map(lambda _: self.api['take'](self.owner, token), range(12)))
        self.assertEqual(takes.count(True), 1)

    @pytest.mark.slow
    def test_brief_store_contention_waits_then_takes_exactly_once(self):
        token, claimed = self.observe()
        self.assertTrue(claimed)
        path = self.root/'.cache/bootstrap-terminal-notify/state.sqlite3'
        connection = sqlite3.connect(path, isolation_level=None)
        try:
            connection.execute('BEGIN IMMEDIATE')
            with ThreadPoolExecutor(max_workers=1) as pool:
                future = pool.submit(self.api['take'], self.owner, token)
                try:
                    time.sleep(1.2)
                    self.assertFalse(future.done(), 'a brief writer burst must not lose the notification claim')
                finally:
                    connection.execute('COMMIT')
                self.assertTrue(future.result(timeout=2))
            self.assertFalse(self.api['take'](self.owner, token))
        finally:
            connection.close()

    @pytest.mark.slow
    def test_store_contention_is_bounded_and_preserves_the_pending_claim(self):
        token,claimed=self.observe()
        self.assertTrue(claimed)
        path=self.root/'.cache/bootstrap-terminal-notify/state.sqlite3'
        connection=sqlite3.connect(path,isolation_level=None)
        try:
            connection.execute('BEGIN IMMEDIATE')
            with ThreadPoolExecutor(max_workers=1) as pool:
                future=pool.submit(self.api['take'],self.owner,token)
                try:
                    with self.assertRaises(sqlite3.OperationalError):
                        future.result(timeout=3)
                finally:
                    connection.execute('COMMIT')
            self.assertTrue(self.api['take'](self.owner,token), 'lock timeout must not consume the claim')
            self.assertFalse(self.api['take'](self.owner,token))
        finally:
            connection.close()

    def test_store_is_private_and_foreign_files_or_symlinks_are_preserved(self):
        self.observe()
        folder = self.root/'.cache/bootstrap-terminal-notify'
        database = folder/'state.sqlite3'
        self.assertEqual(folder.stat().st_mode & 0o777, 0o700)
        self.assertEqual(database.stat().st_mode & 0o777, 0o600)
        with sqlite3.connect(database) as connection:
            self.assertEqual(connection.execute('PRAGMA application_id').fetchone()[0], 0x4253544e)
        original = database.read_bytes()
        database.chmod(0o644)
        with self.assertRaises(ValueError): self.observe()
        self.assertEqual(database.read_bytes(), original)
        self.assertEqual(database.stat().st_mode & 0o777, 0o644, 'conflicting permissions were silently changed')
        database.chmod(0o600)
        database.unlink()
        personal = self.root/'personal'
        personal.write_text('preserve personal data')
        database.symlink_to(personal)
        with self.assertRaises(ValueError): self.observe()
        self.assertEqual(personal.read_text(), 'preserve personal data')
        database.unlink()
        with sqlite3.connect(database) as connection:
            connection.execute('CREATE TABLE personal(value TEXT)')
        database.chmod(0o600)
        original = database.read_bytes()
        with self.assertRaises(ValueError): self.observe()
        self.assertEqual(database.read_bytes(), original)
        database.unlink()
        with sqlite3.connect(database) as connection:
            connection.execute('CREATE VIEW personal AS SELECT 1 AS value')
        database.chmod(0o600)
        original = database.read_bytes()
        with self.assertRaises(ValueError): self.observe()
        self.assertEqual(database.read_bytes(), original)


if __name__ == '__main__':
    unittest.main()
