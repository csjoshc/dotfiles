# live: linux-only (drives the WSL tmux runtime; the Mac runtime is covered by iterm2/tests)
"""Actual installed Treehouse transactions, private HOME/repository/tmux server."""
import json
import os
import shutil
import subprocess
import tempfile
import time
import unittest
from pathlib import Path
from typing import cast

ROOT = Path(__file__).resolve().parents[2]


class ProgramFanoutLive(unittest.TestCase):
    def test_late_acquisition_failure_returns_completed_leases_and_preserves_source_neighbor(self):
        self.check_fanout('lease')

    def test_failed_split_returns_its_allocation_without_touching_source(self):
        self.check_fanout('split')

    def test_direct_single_clone_failed_split_returns_its_new_lease(self):
        self.check_fanout('single-split')

    def test_direct_single_clone_returns_a_pane_id_for_a_command_that_finishes_immediately(self):
        self.check_fanout('single-fast')

    def test_detached_source_clones_its_exact_commit_into_a_distinct_lease(self):
        self.check_fanout('single-detached')

    def test_unreferenced_detached_source_refuses_before_acquiring_a_lease(self):
        self.check_fanout('single-detached-unreferenced')

    def test_failed_startup_cleans_only_its_retained_new_pane_and_lease(self):
        self.check_fanout('startup')

    def test_dirty_ignored_committed_or_adopted_work_is_retained_during_late_failure(self):
        for state in ('dirty', 'ignored', 'head', 'adopted'):
            with self.subTest(state=state):
                self.check_fanout(state)

    def test_eight_cells_use_distinct_real_leases_and_preserve_literal_argv(self):
        self.check_fanout(None)

    def check_fanout(self, failure):
        treehouse = cast(str, shutil.which('treehouse'))
        self.assertIsNotNone(treehouse, 'run in the configured WSL environment')
        with tempfile.TemporaryDirectory(prefix='bootstrap program fanout ') as temporary:
            root = Path(temporary)
            repo, home, tools = (root / name for name in ('source repo', 'home', 'tools'))
            home.mkdir()
            tools.mkdir()
            env = {key: os.environ[key] for key in ('PATH', 'LANG') if key in os.environ}
            env.update(HOME=str(home), TREEHOUSE_ROOT=str(root / 'pool'),
                       GIT_CONFIG_GLOBAL='/dev/null', GIT_CONFIG_NOSYSTEM='1', TERM='xterm-256color')
            subprocess.run(['git', 'init', '-q', str(repo)], env=env, check=True)
            subprocess.run(['git', '-C', str(repo), '-c', 'user.name=Test', '-c',
                            'user.email=test@example.invalid', 'commit', '-qm', 'initial',
                            '--allow-empty'], env=env, check=True)
            if failure in {'single-detached', 'single-detached-unreferenced'}:
                subprocess.run(['git', '-C', str(repo), 'checkout', '-q', '--detach'], env=env, check=True)
            if failure == 'single-detached-unreferenced':
                subprocess.run(['git', '-C', str(repo), '-c', 'user.name=Test', '-c',
                                'user.email=test@example.invalid', 'commit', '-qm', 'detached source',
                                '--allow-empty'], env=env, check=True)
            source_revision = subprocess.check_output(['git', '-C', str(repo), 'rev-parse', 'HEAD'],
                                                      env=env, text=True).strip()
            source_refs = subprocess.check_output(['git', '-C', str(repo), 'for-each-ref',
                                                  '--format=%(refname) %(objectname)', 'refs/heads/'],
                                                 env=env, text=True)
            recorder = root / 'record.py'
            recorder.write_text('import json,os,pathlib,sys,time\n'
                                'pathlib.Path(__file__).with_name(os.environ["TMUX_PANE"]+".json").write_text('
                                'json.dumps([os.getcwd(),sys.argv[1:]]))\ntime.sleep(120)\n')
            socket = str(root / 'socket')

            def tmux(*args, check=True):
                return subprocess.run(['tmux', '-S', socket, *args], env=env,
                                      capture_output=True, text=True, check=check, timeout=5)

            tmux('-f', str(ROOT / 'lib/tmux/base.conf'), 'new-session', '-d', '-s', 'proof',
                 '-x', '340' if failure is None else '180', '-y', '60', '-c', str(repo), '/usr/bin/python3', str(recorder),
                 'space value', '$(literal)', 'Ω')
            try:
                source = tmux('display-message', '-p', '#{pane_id}').stdout.strip()
                neighbor = tmux('split-window', '-d', '-h', '-l', '20', '-t', source,
                                '-P', '-F', '#{pane_id}', 'sleep 120').stdout.strip()
                deadline = time.monotonic() + 5
                while not (root / (source + '.json')).exists() and time.monotonic() < deadline:
                    time.sleep(.05)
                self.assertTrue((root / (source + '.json')).exists())

                def identity(pane):
                    return tmux('display-message', '-p', '-t', pane,
                                '#{pane_id}:#{pane_pid}:#{pane_current_path}').stdout

                original = identity(source)
                neighbor_before = tmux('display-message', '-p', '-t', neighbor,
                                       '#{pane_id}:#{pane_pid}:#{pane_left}:#{pane_top}:#{pane_width}:#{pane_height}').stdout
                counter = root / 'gets'
                adopted = root / 'adopted.json'
                tmux_bin = shutil.which('tmux')
                shim = tools / 'treehouse'
                shim.write_text('#!/usr/bin/python3\nimport json,os,sys,subprocess\nfrom pathlib import Path\n'
                                f'p=Path({str(counter)!r})\n'
                                'if sys.argv[1]=="get":\n'
                                ' n=int(p.read_text())+1 if p.exists() else 1\n'
                                ' p.write_text(str(n))\n'
                                f' if n==3 and {bool(failure)!r}:\n'
                                f'  state={failure!r}\n'
                                '  if state in {"dirty","ignored","head","adopted"}:\n'
                                f'   entries=[(f,json.loads(f.read_text())) for f in Path({str(root)!r}).glob("%*.json")]\n'
                                f'   f,data=next((f,d) for f,d in entries if d[0]!={str(repo)!r})\n'
                                '   lease=data[0]\n'
                                f'   Path({str(adopted)!r}).write_text(json.dumps([f.stem,lease]))\n'
                                '   if state=="head":\n'
                                '    subprocess.run(["git","-C",lease,"-c","user.name=Test","-c",'
                                '"user.email=test@example.invalid","commit","-qm","private adoption","--allow-empty"],check=True)\n'
                                '   elif state=="adopted":\n'
                                f'    subprocess.run([{tmux_bin!r},"respawn-pane","-k","-t",f.stem,"-c",lease,"/bin/sleep","120"],check=True)\n'
                                '   else:\n'
                                '    if state=="ignored":\n'
                                '     exclude=subprocess.check_output(["git","-C",lease,"rev-parse","--path-format=absolute",'
                                '"--git-path","info/exclude"],text=True).strip()\n'
                                '     with open(exclude,"a") as stream: stream.write("\\nprivate draft.txt\\n")\n'
                                '    (Path(lease)/"private draft.txt").write_text("private test work\\n")\n'
                                '  sys.exit(9)\n'
                                f'if {failure == "single-detached"!r} and sys.argv[1]=="get":\n'
                                f' r=subprocess.run([{treehouse!r},*sys.argv[1:]],capture_output=True)\n'
                                f' Path({str(root / "acquire.stderr")!r}).write_bytes(r.stderr)\n'
                                ' os.write(1,r.stdout); os.write(2,r.stderr); sys.exit(r.returncode)\n'
                                f'os.execv({treehouse!r},[{treehouse!r},*sys.argv[1:]])\n')
                shim.chmod(0o755)
                if failure in {'split', 'startup', 'single-split'}:
                    tmux_shim = tools / 'tmux'
                    tmux_shim.write_text('#!/usr/bin/python3\nimport os,sys\na=sys.argv[1:]\n'
                                         'if a[0]=="split-window":\n' + (
                                             ' sys.exit(9)\n' if failure in {'split', 'single-split'} else
                                             ' a=a[:a.index("/usr/bin/env")]+["/bin/false"]\n') +
                                         f'os.execv({tmux_bin!r},[{tmux_bin!r},*a])\n')
                    tmux_shim.chmod(0o755)
                launch_env = dict(env, PATH=str(tools) + ':' + env['PATH'], TMUX_PANE=source,
                                  TMUX=tmux('display-message', '-p', '#{socket_path},#{pid},0').stdout.strip())
                invocation = ['bash', str(ROOT / 'herdr/fanout.sh')]
                if failure in {'single-split', 'single-fast', 'single-detached', 'single-detached-unreferenced'}:
                    invocation = ['bash', str(ROOT / 'herdr/clone.sh'), '/usr/bin/python3', str(recorder),
                                  'space value', '$(literal)', 'Ω']
                if failure == 'single-fast':
                    invocation = ['bash', str(ROOT / 'herdr/clone.sh'), '/usr/bin/python3', '-c',
                                  'import json,os,sys; from pathlib import Path; '
                                  f'Path({str(root / "quick.json")!r}).write_text(json.dumps([os.getcwd(),sys.argv[1:]]))',
                                  'space value', '$(literal)', 'Ω']
                if failure in {'single-detached', 'single-detached-unreferenced'}:
                    # Exercise foreground discovery from outside the checkout.
                    invocation = ['bash', str(ROOT / 'herdr/clone.sh')]
                result = subprocess.run(invocation, cwd=repo if failure in {'single-split', 'single-fast'} else root, env=launch_env,
                                        capture_output=True, text=True, timeout=90)
                if failure in {'single-detached', 'single-detached-unreferenced'}:
                    self.assertEqual(subprocess.check_output(['git', '-C', str(repo), 'rev-parse', 'HEAD'],
                                                             env=env, text=True).strip(), source_revision)
                    self.assertEqual(subprocess.check_output(['git', '-C', str(repo), 'for-each-ref',
                                                             '--format=%(refname) %(objectname)', 'refs/heads/'],
                                                            env=env, text=True), source_refs)
                if failure == 'single-detached-unreferenced':
                    self.assertNotEqual(result.returncode, 0)
                    self.assertIn('no local branch at the detached source commit', result.stderr)
                    self.assertFalse(counter.exists(), 'must refuse before Treehouse acquisition')
                    self.assertEqual(set(tmux('list-panes', '-F', '#{pane_id}').stdout.split()), {source, neighbor})
                    self.assertEqual(identity(source), original)
                    return
                diagnostic = result.stderr
                if (root / 'acquire.stderr').exists():
                    diagnostic += (root / 'acquire.stderr').read_text()
                self.assertEqual(result.returncode == 0, failure in {None, 'single-fast', 'single-detached'}, diagnostic)
                self.assertEqual(counter.read_text(), '7' if failure is None else (
                    '1' if failure in {'split', 'startup', 'single-split', 'single-fast', 'single-detached'} else '3'), result.stderr)
                panes = set(tmux('list-panes', '-F', '#{pane_id}').stdout.split())
                self.assertEqual(identity(source), original)
                self.assertEqual(tmux('display-message', '-p', '-t', neighbor,
                                     '#{pane_id}:#{pane_pid}:#{pane_left}:#{pane_top}:#{pane_width}:#{pane_height}').stdout,
                                 neighbor_before)
                pool = json.loads(subprocess.check_output([treehouse, 'status', '--json'], cwd=repo, env=env, text=True))
                leased = [entry for entry in pool if entry['status'] == 'leased']
                if failure in {'dirty', 'ignored', 'head', 'adopted'}:
                    self.assertTrue(adopted.exists(), 'the requested mutation must actually have happened: ' + result.stderr)
                if failure is None:
                    created = panes - {source, neighbor}
                    self.assertEqual(len(created), 7)
                    self.assertEqual(len(leased), 7)
                    records = [json.loads((root / (pane + '.json')).read_text()) for pane in created]
                    self.assertEqual({entry['path'] for entry in leased}, {record[0] for record in records})
                    self.assertEqual(len({record[0] for record in records}), 7)
                    for record in records:
                        self.assertEqual(record[1], ['space value', '$(literal)', 'Ω'])
                    cells = [tmux('display-message', '-p', '-t', cell,
                                  '#{pane_left} #{pane_top}').stdout.split() for cell in created | {source}]
                    self.assertEqual(len({cell[0] for cell in cells}), 4)
                    self.assertEqual(len({cell[1] for cell in cells}), 2)
                elif failure == 'single-detached':
                    child = result.stdout.strip()
                    self.assertRegex(child, r'^%\d+$')
                    self.assertEqual(panes, {source, neighbor, child})
                    self.assertEqual(len(leased), 1)
                    lease = leased[0]['path']
                    self.assertNotEqual(lease, str(repo))
                    self.assertEqual(subprocess.check_output(['git', '-C', lease, 'rev-parse', 'HEAD'],
                                                             env=env, text=True).strip(), source_revision)
                    self.assertEqual(subprocess.check_output(['git', '-C', str(repo), 'branch', '--show-current'],
                                                             env=env, text=True), '')
                    deadline = time.monotonic() + 5
                    while not (root / (child + '.json')).exists() and time.monotonic() < deadline:
                        time.sleep(.05)
                    self.assertEqual(json.loads((root / (child + '.json')).read_text()),
                                     [lease, ['space value', '$(literal)', 'Ω']])
                elif failure == 'single-fast':
                    self.assertRegex(result.stdout.strip(), r'^%\d+$')
                    self.assertNotIn(result.stdout.strip(), {source, neighbor})
                    self.assertEqual(len(leased), 1)
                    deadline = time.monotonic() + 5
                    while not (root / 'quick.json').exists() and time.monotonic() < deadline:
                        time.sleep(.05)
                    self.assertEqual(json.loads((root / 'quick.json').read_text()),
                                     [leased[0]['path'], ['space value', '$(literal)', 'Ω']])
                elif adopted.exists():
                    child, lease = json.loads(adopted.read_text())
                    self.assertEqual(panes, {source, neighbor, child}, result.stderr)
                    self.assertEqual([entry['path'] for entry in leased], [lease], result.stderr)
                    if failure in {'dirty', 'ignored'}:
                        self.assertEqual((Path(lease) / 'private draft.txt').read_text(), 'private test work\n')
                    if failure == 'ignored':
                        self.assertEqual(subprocess.check_output(['git', '-C', lease, 'status', '--porcelain'], env=env, text=True), '')
                else:
                    self.assertEqual(panes, {source, neighbor}, result.stderr)
                    self.assertEqual(leased, [], result.stderr)
            finally:
                tmux('kill-server', check=False)


if __name__ == '__main__':
    unittest.main()
