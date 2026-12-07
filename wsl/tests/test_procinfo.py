"""Process facts against real children, so a wrong struct offset or /proc field fails here."""
import os
import pty
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "herdr"))
import procinfo  # noqa: E402

SLEEPER = [sys.executable, '-c', 'import time; time.sleep(30)']
# Popen returns at the exec's close-on-exec, before Linux sets the new argv and environment, so
# /proc reads them back empty until the child runs its own code and writes this byte.
STARTED = [sys.executable, '-c', 'import os, time; os.write(1, b"."); time.sleep(30)']


class ProcInfoTests(unittest.TestCase):
    def spawn(self, argv, **kwargs):
        child = subprocess.Popen(argv, stdin=subprocess.DEVNULL, **kwargs)
        self.addCleanup(child.wait)
        self.addCleanup(child.kill)
        return child

    def started(self, *args, **kwargs):
        child = self.spawn([*STARTED, *args], stdout=subprocess.PIPE, **kwargs)
        self.addCleanup(child.stdout.close)
        self.assertEqual(child.stdout.read(1), b'.')
        return child

    def test_argv_cwd_environment_and_owner_of_a_child(self):
        with tempfile.TemporaryDirectory() as temporary:
            env = dict(os.environ, HOME='/home with space', XDG_STATE_HOME='/state')
            child = self.started('two words', '--flag=a b', cwd=temporary, env=env)
            # Whatever path python reports for itself, the kernel argv tail is exact.
            self.assertEqual(procinfo.argv(child.pid)[1:], STARTED[1:] + ['two words', '--flag=a b'])
            self.assertEqual(os.path.realpath(procinfo.cwd(child.pid)), os.path.realpath(temporary))
            self.assertEqual(procinfo.environ(child.pid, {'HOME', 'XDG_STATE_HOME'}),
                             {'HOME': '/home with space', 'XDG_STATE_HOME': '/state'})
            info = procinfo.stat(child.pid)
            self.assertEqual((info.uid, info.ppid), (os.getuid(), os.getpid()))

    def test_executable_is_the_absolute_program_path(self):
        child = self.spawn(['sleep', '30'])
        self.assertEqual(os.path.realpath(procinfo.executable(child.pid)),
                         os.path.realpath(subprocess.check_output(['sh', '-c', 'command -v sleep'], text=True).strip()))

    def test_start_token_is_stable_and_differs_between_processes(self):
        first = self.spawn(SLEEPER)
        token = procinfo.stat(first.pid).start
        time.sleep(.05)  # Linux counts start in 10ms ticks; a reused pid is never that fast.
        second = self.spawn(SLEEPER)
        self.assertEqual(procinfo.stat(first.pid).start, token)
        self.assertNotEqual(procinfo.stat(second.pid).start, token)

    def test_terminal_foreground_group_and_tty_identity(self):
        pid, fd = pty.fork()
        if pid == 0:
            os.execv(sys.executable, SLEEPER)
        self.addCleanup(os.close, fd)
        self.addCleanup(os.waitpid, pid, 0)
        self.addCleanup(os.kill, pid, 9)
        # The child takes its controlling terminal asynchronously, so tpgid reads -1
        # until it has; poll that observable instead of reading it once, raced.
        def foreground():
            # boundary reason: ps is the external observable for the foreground group
            tpgid = subprocess.check_output(['ps', '-o', 'tpgid=', '-p', str(pid)], text=True)
            return procinfo.stat(pid).tpgid == pid and int(tpgid.split()[0]) == pid
        for _ in range(50):
            if foreground():
                break
            time.sleep(.1)
        else:
            self.fail('foreground process group never became the pane pgid')
        leader = procinfo.stat(pid)
        # boundary reason: ps is the external observable for the foreground group
        ps = subprocess.check_output(['ps', '-o', 'tpgid=', '-p', str(pid)], text=True).split()
        self.assertEqual(leader.tpgid, pid)  # A pty session leader owns its foreground group.
        self.assertEqual(leader.tpgid, int(ps[0]))
        self.assertNotEqual(leader.tty, '0')
        self.assertNotEqual(leader.tty, procinfo.stat(self.spawn(SLEEPER).pid).tty)
        self.assertEqual(procinfo.stat(self.spawn(SLEEPER, start_new_session=True).pid).tty, '0')

    def test_missing_process_raises_file_not_found(self):
        child = subprocess.Popen(['true'])
        child.wait()
        for read in (procinfo.stat, procinfo.argv, procinfo.cwd):
            with self.subTest(read=read.__name__), self.assertRaises(FileNotFoundError):
                read(child.pid)

    @unittest.skipUnless(sys.platform == 'darwin', 'KERN_PROCARGS2 keeps empty arguments')
    def test_macos_argv_keeps_empty_arguments(self):
        child = self.spawn([*SLEEPER, '', 'after'])
        self.assertEqual(procinfo.argv(child.pid)[-2:], ['', 'after'])

    @unittest.skipUnless(sys.platform.startswith('linux'), '/proc stat layout')
    def test_linux_stat_matches_proc_fields(self):
        child = self.spawn(SLEEPER)
        raw = Path(f'/proc/{child.pid}/stat').read_text()
        fields = raw[raw.rindex(')') + 2:].split()
        self.assertEqual(procinfo.stat(child.pid),
                         procinfo.Stat(os.getuid(), int(fields[1]), fields[4], int(fields[5]), fields[19]))


if __name__ == '__main__':
    unittest.main()
