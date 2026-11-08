"""Fan-out acceptance uses real tmux layouts, Git worktrees and argv execution."""
import json
import os
import subprocess
import sys
import time
import unittest
from pathlib import Path

import pytest
import test_shell as support


class FanoutTests(unittest.TestCase):
    root: Path
    pane: str
    env: dict[str, str]
    setUp = support.TmuxTests.setUp
    tmux = support.TmuxTests.tmux
    helper = support.TmuxTests.helper

    def prepare(self):
        self.repo = self.root / 'source repo'
        subprocess.run(['git', 'init', '-q', str(self.repo)], check=True)
        subprocess.run(['git', '-C', str(self.repo), '-c', 'user.name=Test', '-c',
                        'user.email=test@example.invalid', 'commit', '-qm', 'initial', '--allow-empty'], check=True)
        for index in range(1, 8):
            subprocess.run(['git', '-C', str(self.repo), 'worktree', 'add', '-qb',
                            f'lease{index}', str(self.root / f'lease{index}')], check=True)
        treehouse = self.root / 'treehouse'
        treehouse.write_text('#!/usr/bin/python3\nimport json,os,sys\nfrom pathlib import Path\n'
                             'a=sys.argv[1:]\n'
                             'if a[0]=="return":\n'
                             ' with open(os.environ["COUNTER"]+".returns","a") as f: f.write(json.dumps(a)+"\\n")\n'
                             ' sys.exit(0)\n'
                             # Rollback re-reads the pool to prove it still owns a lease before returning it.
                             'leases=Path(os.environ["COUNTER"]+".leases")\n'
                             'if a[0]=="status":\n'
                             ' rows=leases.read_text().splitlines() if leases.exists() else []\n'
                             ' print(json.dumps([json.loads(r) for r in rows])); sys.exit(0)\n'
                             'p=Path(os.environ["COUNTER"])\nn=int(p.read_text())+1 if p.exists() else 1\n'
                             'p.write_text(str(n))\n'
                             'if str(n)==os.environ.get("FAIL_LEASE_AT"): sys.exit(2)\n'
                             'lease=str(Path(os.environ["LEASE_ROOT"])/("lease"+str(n)))\n'
                             'row=dict(path=lease,lease_id="lease-"+str(n),lease_holder=a[a.index("--lease-holder")+1])\n'
                             'with open(leases,"a") as f: f.write(json.dumps(row)+"\\n")\n'
                             'print(json.dumps(row) if "--json" in a else lease)\n')
        treehouse.chmod(0o755)
        self.records = self.root / 'records'
        self.records.mkdir()
        recorder = self.root / 'record.py'
        recorder.write_text('import json,os,pathlib,sys,time\n'
                            'p=pathlib.Path(__file__).parent/"records"/(os.environ["TMUX_PANE"]+".json")\n'
                            'p.write_text(json.dumps([os.getcwd(),sys.argv[1:]]))\ntime.sleep(60)\n')
        self.env.update(PATH=str(self.root) + ':' + os.environ['PATH'],
                        COUNTER=str(self.root / 'counter'), LEASE_ROOT=str(self.root), RECORDS=str(self.records))
        self.argv = [sys.executable, str(recorder), 'space value', '$(touch injected)', "a'b; c"]

    def geometry(self, pane):
        return self.tmux('display-message', '-p', '-t', pane,
                         '#{pane_left},#{pane_top},#{pane_width},#{pane_height}').stdout.strip()

    @pytest.mark.slow
    def test_plain_directory_clone_and_fanout_preserve_program_arguments_without_leases(self):
        directory = self.root / "plain O'Brien folder"
        directory.mkdir()
        record = self.root / 'record.py'
        record.write_text('import json,os,sys,time\nfrom pathlib import Path\n'
                          'Path(__file__).with_name(os.environ["TMUX_PANE"]+".json").write_text('
                          'json.dumps([os.getcwd(),sys.argv[1:]]))\ntime.sleep(60)\n')
        args = ['space value', '$(touch injected)', "a'b; c"]
        self.tmux('resize-window', '-x', '160', '-y', '60')
        for helper in ('clone.sh', 'fanout.sh'):
            with self.subTest(helper=helper):
                result = self.helper(helper, sys.executable, str(record), *args, cwd=directory)
                self.assertEqual(result.returncode, 0, result.stderr)
        deadline = time.monotonic() + 5
        while len(list(self.root.glob('%*.json'))) < 2 and time.monotonic() < deadline:
            time.sleep(.02)
        records = [json.loads(path.read_text()) for path in self.root.glob('%*.json')]
        self.assertEqual(len(records), 2)
        self.assertEqual(records, [[str(directory.resolve()), args]] * 2)
        self.assertEqual(list(directory.iterdir()), [])

    @pytest.mark.slow
    def test_grid_caps_at_eight_and_every_clone_uses_a_different_worktree(self):
        self.prepare()
        self.tmux('resize-window', '-x', '400', '-y', '100')
        result = self.helper('fanout.sh', *self.argv, cwd=self.repo)
        self.assertEqual(result.returncode, 0, result.stderr)
        deadline = time.monotonic() + 5
        while len(list(self.records.glob('*.json'))) < 7 and time.monotonic() < deadline:
            time.sleep(.02)
        records = [json.loads(path.read_text()) for path in self.records.glob('*.json')]
        self.assertEqual(len(records), 7)
        self.assertEqual(len({record[0] for record in records}), 7)
        for cwd, argv in records:
            self.assertNotEqual(cwd, str(self.repo))
            self.assertEqual(argv, self.argv[2:])
            self.assertFalse((Path(cwd) / 'injected').exists())
        panes = [line.split(',') for line in self.tmux('list-panes', '-F',
                 '#{pane_left},#{pane_top},#{pane_width},#{pane_height}').stdout.splitlines()]
        self.assertEqual(len(panes), 8)
        self.assertEqual(len({p[0] for p in panes}), 4)
        self.assertEqual(len({p[1] for p in panes}), 2)
        self.assertLessEqual(max(int(p[2]) for p in panes) - min(int(p[2]) for p in panes), 3)

    def test_existing_neighbor_geometry_is_preserved(self):
        self.prepare()
        self.tmux('resize-window', '-x', '320', '-y', '100')
        neighbor = self.tmux('split-window', '-h', '-d', '-P', '-F', '#{pane_id}',
                             '-t', self.pane, 'sleep 120').stdout.strip()
        before = self.geometry(neighbor)
        result = self.helper('fanout.sh', *self.argv, cwd=self.repo)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.geometry(neighbor), before)
        self.assertEqual(len(self.tmux('list-panes', '-F', '#{pane_id}').stdout.splitlines()), 5)

    def test_small_pane_does_not_lease_or_split(self):
        self.prepare()
        self.tmux('resize-window', '-x', '74', '-y', '21')
        result = self.helper('fanout.sh', *self.argv, cwd=self.repo)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse((self.root / 'counter').exists())
        self.assertEqual(len(self.tmux('list-panes', '-F', '#{pane_id}').stdout.splitlines()), 1)

    def test_lease_failure_rolls_back_new_panes_only(self):
        self.prepare()
        self.tmux('resize-window', '-x', '320', '-y', '100')
        result = self.helper('fanout.sh', *self.argv, cwd=self.repo,
                             env=dict(self.env, FAIL_LEASE_AT='2'))
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(self.tmux('list-panes', '-F', '#{pane_id}').stdout.strip(), self.pane)
        returned = [json.loads(line) for line in (self.root / 'counter.returns').read_text().splitlines()]
        self.assertEqual(len(returned), 1)
        self.assertEqual(returned[0][1:3], [str(self.root / 'lease1'), '--if-lease-id=lease-1'])
        self.assertTrue(returned[0][3].startswith('--if-lease-holder=bootstrap-fanout-'))

    def test_without_argv_clones_the_real_foreground_program_and_cwd(self):
        self.prepare()
        source = self.tmux('new-window', '-d', '-P', '-F', '#{pane_id}', '-c', str(self.repo),
                           *self.argv).stdout.strip()
        self.tmux('resize-window', '-t', source, '-x', '160', '-y', '60')
        result = self.helper('fanout.sh', cwd=self.root, env=dict(self.env, TMUX_PANE=source))
        self.assertEqual(result.returncode, 0, result.stderr)
        deadline = time.monotonic() + 5
        while len(list(self.records.glob('*.json'))) < 4 and time.monotonic() < deadline:
            time.sleep(.02)
        records = [json.loads(path.read_text()) for path in self.records.glob('*.json') if path.stem != source]
        self.assertEqual(len(records), 3)
        for cwd, argv in records:
            self.assertNotEqual(cwd, str(self.repo))
            self.assertEqual(argv, self.argv[2:])

    def test_bare_shell_grid_never_acquires_program_leases(self):
        self.prepare()
        home = self.root / 'private home'
        home.mkdir()
        self.tmux('set-option', '-g', 'default-shell', '/bin/bash')
        self.tmux('set-environment', '-g', 'HOME', str(home))
        source = self.tmux('new-window', '-d', '-P', '-F', '#{pane_id}', '-c', str(self.repo),
                           '/bin/bash', '--noprofile', '--norc').stdout.strip()
        self.tmux('resize-window', '-t', source, '-x', '160', '-y', '60')
        result = self.helper('fanout.sh', cwd=self.root, env=dict(self.env, TMUX_PANE=source, HOME=str(home)))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse((self.root / 'counter').exists())
        panes = self.tmux('list-panes', '-t', source, '-F', '#{pane_current_path}').stdout.splitlines()
        self.assertEqual(panes, [str(self.repo)] * 4)


if __name__ == '__main__':
    unittest.main()
