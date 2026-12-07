# live: linux-only (drives the WSL tmux runtime; the Mac runtime is covered by iterm2/tests)
"""Private installed OpenCode fork/move capability acceptance; no provider turn."""
import importlib.util
import json
import os
import shlex
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from typing import TYPE_CHECKING, cast
from unittest.mock import patch

if TYPE_CHECKING:
    from importlib.abc import Loader
    from importlib.machinery import ModuleSpec


class OpenCodeSessionCloneLive(unittest.TestCase):
    def test_fork_can_move_to_a_real_lease_without_moving_the_source_session(self):
        self.check_session_capability(owner_check=False)

    def test_shared_service_source_verifier_checks_live_foreground_and_session_routing(self):
        self.check_session_capability(owner_check=True)

    def test_root_session_macro_forks_to_a_real_lease_and_rolls_back_failed_split(self):
        self.check_session_capability(owner_check='clone')

    def test_mini_session_macro_forks_to_a_real_lease_and_rolls_back_failures(self):
        self.check_session_capability(owner_check='clone-mini')

    def test_detached_root_session_clones_at_its_verified_local_branch_tip(self):
        self.check_session_capability(owner_check='clone-detached')

    def test_detached_mini_session_clones_at_its_verified_local_branch_tip(self):
        self.check_session_capability(owner_check='clone-mini-detached')

    def test_detached_root_session_fanout_owns_its_forks_and_leases(self):
        self.check_session_capability(owner_check='fanout-detached')

    def test_detached_mini_session_fanout_owns_its_forks_and_leases(self):
        self.check_session_capability(owner_check='fanout-mini-detached')

    def test_resumed_fanout_owns_each_fork_and_rolls_back_late_failure(self):
        self.check_session_capability(owner_check='fanout')

    def test_resumed_fanout_mini_preserves_its_command_and_owns_each_fork(self):
        self.check_session_capability(owner_check='fanout-mini')

    def check_session_capability(self, owner_check):
        binary = cast(str, shutil.which('opencode'))
        self.assertIsNotNone(binary, 'use the configured WSL zsh environment')
        with tempfile.TemporaryDirectory(prefix='bootstrap OpenCode fork proof ') as temporary:
            root = Path(temporary)
            home = root / 'home'
            repo = root / 'source repo'
            lease = root / 'leased worktree'
            env = {key: os.environ[key] for key in ('PATH', 'LANG') if key in os.environ}
            env.update(HOME=str(home), XDG_CONFIG_HOME=str(home / '.config'),
                       XDG_DATA_HOME=str(home / '.local/share'), XDG_STATE_HOME=str(home / '.local/state'),
                       XDG_CACHE_HOME=str(home / '.cache'), GIT_CONFIG_GLOBAL='/dev/null',
                       GIT_CONFIG_NOSYSTEM='1')
            subprocess.run(['git', 'init', '-q', str(repo)], env=env, check=True)
            subprocess.run(['git', '-C', str(repo), '-c', 'user.name=Test', '-c',
                            'user.email=test@example.invalid', 'commit', '-qm', 'initial',
                            '--allow-empty'], env=env, check=True)
            detached = owner_check in {'clone-detached', 'clone-mini-detached',
                                       'fanout-detached', 'fanout-mini-detached'}
            if detached:
                subprocess.run(['git', '-C', str(repo), 'checkout', '-q', '--detach'], env=env, check=True)
            subprocess.run(['git', '-C', str(repo), 'worktree', 'add', '-qb', 'lease', str(lease)],
                           env=env, check=True)
            if detached:
                # Refname shortening must not confuse the branch with this tag.
                subprocess.run(['git', '-C', str(repo), 'tag', 'lease'], env=env, check=True)
                refs_before = subprocess.check_output(['git', '-C', str(repo), 'show-ref'], env=env, text=True)
                head_before = subprocess.check_output(['git', '-C', str(repo), 'rev-parse', 'HEAD'], env=env, text=True)
            with socket.socket() as probe:
                probe.bind(('127.0.0.1', 0))
                port = probe.getsockname()[1]
            with (root / 'server.log').open('w+') as log:
                server = subprocess.Popen([binary, 'serve', '--service', '--hostname', '127.0.0.1',
                                           '--port', str(port)], cwd=root, env=env, stdout=log, stderr=log)
                try:
                    deadline = time.monotonic() + 15
                    while not (home / '.local/state/opencode/service.json').exists():
                        self.assertIsNone(server.poll(), 'private OpenCode service exited')
                        if time.monotonic() >= deadline:
                            self.fail('private service discovery timed out')
                        time.sleep(.1)

                    def api(operation, body=None, session=None):
                        args = [binary, 'api', operation]
                        if session:
                            args += ['--param', 'sessionID=' + session]
                        if body is not None:
                            args += ['-d', json.dumps(body)]
                        reply = subprocess.run(args, env=env, cwd=root, capture_output=True,
                                               text=True, timeout=8)
                        self.assertEqual(reply.returncode, 0, reply.stderr + reply.stdout[:1200])
                        return json.loads(reply.stdout)['data'] if reply.stdout.strip() else None

                    original = api('session.create', {'location': {'directory': str(repo)}})
                    source = original['id']
                    empty = subprocess.run([binary, 'api', 'session.fork', '--param',
                                            'sessionID=' + source, '-d', '{}'], env=env,
                                           cwd=root, capture_output=True, text=True, timeout=8)
                    self.assertNotEqual(empty.returncode, 0)
                    self.assertEqual(json.loads(empty.stdout)['kind'], 'empty_session')
                    api('session.update', {'title': 'Original offline task'}, source)
                    api('session.shell', {'command': "printf 'offline history proof\\n'"}, source)
                    deadline = time.monotonic() + 8
                    while api('session.active') and time.monotonic() < deadline:
                        time.sleep(.1)
                    self.assertEqual(api('session.active'), {})
                    while time.monotonic() < deadline:
                        history = api('session.context', session=source)
                        if 'offline history proof' in json.dumps(history):
                            break
                        time.sleep(.1)
                    self.assertIn('offline history proof', json.dumps(history))
                    original = api('session.get', session=source)
                    if owner_check:
                        self.check_owner(root, repo, env, binary, source, api,
                                         clone=owner_check in {'clone', 'clone-mini', 'clone-detached', 'clone-mini-detached'},
                                         mini=owner_check in {'clone-mini', 'fanout-mini', 'clone-mini-detached', 'fanout-mini-detached'},
                                         fanout=owner_check in {'fanout', 'fanout-mini', 'fanout-detached', 'fanout-mini-detached'})
                        if detached:
                            self.assertEqual(subprocess.check_output(['git', '-C', str(repo), 'show-ref'],
                                                                     env=env, text=True), refs_before)
                            self.assertEqual(subprocess.check_output(['git', '-C', str(repo), 'rev-parse', 'HEAD'],
                                                                     env=env, text=True), head_before)
                            self.assertEqual(subprocess.check_output(['git', '-C', str(repo), 'branch', '--show-current'],
                                                                     env=env, text=True), '')
                        return
                    child = api('session.fork', {}, source)
                    self.assertNotEqual(child['id'], source)
                    self.assertEqual(child['location']['directory'], str(repo))
                    self.assertIn('offline history proof', json.dumps(api('session.context', session=child['id'])))
                    api('session.move', {'directory': str(lease)}, child['id'])
                    deadline = time.monotonic() + 8
                    while time.monotonic() < deadline:
                        moved = api('session.get', session=child['id'])
                        if moved['location']['directory'] == str(lease):
                            break
                        time.sleep(.1)
                    self.assertEqual(moved['location']['directory'], str(lease))
                    self.assertIn('offline history proof', json.dumps(api('session.context', session=child['id'])))
                    unchanged = api('session.get', session=source)
                    for field in ('id', 'location', 'title'):
                        self.assertEqual(unchanged[field], original[field])
                    self.assertEqual(api('session.context', session=source), history)
                    self.assertEqual(api('session.active'), {})
                finally:
                    server.terminate()
                    try:
                        server.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        server.kill()
                        server.wait(timeout=5)

    def check_owner(self, root, repo, env, binary, source, api, clone=False, mini=False, fanout=False):
        path = Path(__file__).resolve().parents[2] / 'herdr/opencode_session_owner.py'
        spec = cast('ModuleSpec', importlib.util.spec_from_file_location('opencode_session_owner', path))
        owner = importlib.util.module_from_spec(spec)
        cast('Loader', spec.loader).exec_module(owner)
        socket_path = str(root / 'owner-socket')

        def tmux(*args, check=True):
            return subprocess.run(['tmux', '-S', socket_path, *args], env=env,
                                  capture_output=True, text=True, check=check, timeout=5)

        config = str(Path(__file__).resolve().parents[2] / 'lib' / 'tmux' / 'base.conf') if fanout else '/dev/null'
        tmux('-f', config, 'new-session', '-d', '-s', 'owner', '-x', '160', '-y', '44', 'sleep 120')
        try:
            keeper = tmux('display-message', '-p', '#{pane_id}').stdout.strip()
            pane = tmux('new-window', '-d', '-P', '-F', '#{pane_id}', '-c', str(repo),
                        binary, *(['mini', '--no-replay'] if mini else []), '--session', source).stdout.strip()
            proof_env = dict(env, TMUX=tmux('display-message', '-p', '#{socket_path},#{pid},0').stdout.strip(),
                             TMUX_PANE=pane)
            deadline = time.monotonic() + 15
            last = None
            while time.monotonic() < deadline:
                try:
                    proof = owner.verify(binary, source, pane, proof_env)
                    break
                except (OSError, ValueError, subprocess.SubprocessError) as error:
                    last = type(error).__name__ + ': ' + str(error)
                    time.sleep(.15)
            else:
                self.fail('private TUI did not establish verified ownership: ' + str(last))
            self.assertEqual(proof['session'], source)
            self.assertEqual(proof['directory'], str(repo))
            self.assertEqual(proof['pane'], pane)
            self.assertEqual(owner.verify(binary, source, pane, proof_env), proof)
            if fanout:
                self.check_fanout(root, repo, source, pane, proof_env, owner, api, tmux)
                return
            if clone:
                self.check_macro(root, repo, source, pane, proof_env, owner, api, tmux)
                return
            actual_api = owner.Service.api
            operations = []

            def busy(service, operation, *args, **kwargs):
                operations.append(operation)
                if operation == 'session.active':
                    return {source: {'status': 'processing'}}
                return actual_api(service, operation, *args, **kwargs)

            with patch.object(owner.Service, 'api', busy), self.assertRaisesRegex(ValueError, 'processing'):
                owner.verify(binary, source, pane, proof_env)
            self.assertNotIn('shell.create', operations)
            with self.assertRaises(ValueError):
                owner.verify(binary, 'ses_wrong', pane, proof_env)
            with self.assertRaises(ValueError):
                owner.verify(binary, source, keeper, proof_env)
            api('session.environment', {'variables': {'TMUX': proof_env['TMUX'], 'TMUX_PANE': keeper}}, source)
            with self.assertRaises(ValueError):
                owner.verify(binary, source, pane, proof_env)
            api('session.environment', {'variables': {'TMUX': proof_env['TMUX'], 'TMUX_PANE': pane}}, source)
            removed = []

            def exit_during_receipt(service, operation, *args, **kwargs):
                result = actual_api(service, operation, *args, **kwargs)
                if operation == 'shell.output' and result.get('output', '').endswith('\n'):
                    tmux('kill-pane', '-t', pane)
                    removed.append(pane)
                return result

            with patch.object(owner.Service, 'api', exit_during_receipt), self.assertRaises(
                    (ValueError, subprocess.SubprocessError)):
                owner.verify(binary, source, pane, proof_env)
            self.assertEqual(removed, [pane])
            with self.assertRaises((ValueError, subprocess.SubprocessError)):
                owner.verify(binary, source, pane, proof_env)
        finally:
            tmux('kill-server', check=False)

    def check_macro(self, root, repo, source, pane, env, owner, api, tmux):
        treehouse = cast(str, shutil.which('treehouse'))
        self.assertIsNotNone(treehouse)
        env = dict(env, TREEHOUSE_ROOT=str(root / 'pool'))
        helper = Path(__file__).resolve().parents[2] / 'herdr' / 'clone.sh'
        before = api('session.get', session=source)
        history = api('session.context', session=source)
        original = owner.snapshot(shutil.which('opencode'), pane, env)
        tmux('resize-window', '-t', pane, '-x', '160', '-y', '60')
        initial_sessions = {entry['id'] for entry in api('session.list')}
        initial_panes = tmux('list-panes', '-a', '-F', '#{pane_id}').stdout
        refused = subprocess.run(['bash', str(helper)], cwd=root, env=dict(env, BOOTSTRAP_CLONE_FANOUT='1'),
                                 capture_output=True, text=True, timeout=45)
        self.assertNotEqual(refused.returncode, 0)
        self.assertEqual({entry['id'] for entry in api('session.list')}, initial_sessions)
        self.assertEqual(tmux('list-panes', '-a', '-F', '#{pane_id}').stdout, initial_panes)
        result = subprocess.run(['bash', str(helper)], cwd=root, env=env,
                                capture_output=True, text=True, timeout=45)
        self.assertEqual(result.returncode, 0, result.stderr)
        child_pane = result.stdout.strip()
        child_env = dict(env, TMUX_PANE=child_pane)
        child_snapshot = owner.snapshot(shutil.which('opencode'), child_pane, child_env)
        child = owner.explicit_session(child_snapshot['argv'])
        lease = child_snapshot['directory']
        try:
            self.assertNotEqual(child, source)
            self.assertNotEqual(lease, str(repo))
            self.assertTrue(Path(lease).is_relative_to(root / 'pool'))
            self.assertEqual(owner.verify(shutil.which('opencode'), child, child_pane, child_env)['session'], child)
            self.assertIn('offline history proof', json.dumps(api('session.context', session=child)))
            self.assertEqual(api('session.get', session=child)['location']['directory'], lease)
            self.assertEqual(owner.snapshot(shutil.which('opencode'), pane, env), original)
            for field in ('id', 'title', 'location'):
                self.assertEqual(api('session.get', session=source)[field], before[field])
            self.assertEqual(api('session.context', session=source), history)
        finally:
            tmux('kill-pane', '-t', child_pane, check=False)
            api('session.remove', session=child)
            subprocess.run([treehouse, 'return', lease], cwd=repo, env=env, stdin=subprocess.DEVNULL,
                           capture_output=True, text=True, check=True, timeout=20)
        # Fail only the real split boundary; all owner/service/Git/lease operations
        # remain installed implementations on private resources.
        sessions = api('session.list')
        shim = root / 'failing-tools'
        shim.mkdir()
        script = shim / 'tmux'
        tmux_binary = cast(str, shutil.which('tmux', path=env['PATH']))
        self.assertIsNotNone(tmux_binary)
        panes = tmux('list-panes', '-a', '-F', '#{pane_id}').stdout
        for failure in ('split', 'startup'):
            with self.subTest(failure=failure):
                if failure == 'split':
                    script.write_text(f'#!/bin/sh\n[ "$1" != split-window ] || exit 9\nexec {shlex.quote(tmux_binary)} "$@"\n')
                else:
                    script.write_text('#!/usr/bin/python3\nimport os,sys\na=sys.argv[1:]\n'
                                      'if a[0]=="split-window": a=a[:a.index("/usr/bin/env")]+["/bin/sleep","120"]\n'
                                      f'os.execv({tmux_binary!r},[{tmux_binary!r},*a])\n')
                script.chmod(0o755)
                self.assertEqual(subprocess.check_output([str(script), '-V'], text=True),
                                 subprocess.check_output([tmux_binary, '-V'], text=True))
                failed_env = dict(env, PATH=str(shim) + ':' + env['PATH'])
                failed = subprocess.run(['bash', str(helper)], cwd=root, env=failed_env,
                                        capture_output=True, text=True, timeout=45)
                self.assertNotEqual(failed.returncode, 0)
                self.assertEqual(api('session.list'), sessions)
                self.assertEqual(tmux('list-panes', '-a', '-F', '#{pane_id}').stdout, panes)
                self.assertEqual(owner.snapshot(shutil.which('opencode'), pane, env), original)
                pool = subprocess.check_output([treehouse, 'status', '--json'], cwd=repo, env=env, text=True)
                self.assertNotIn('"leased"', pool)

    def check_fanout(self, root, repo, source, pane, env, owner, api, tmux):
        binary, treehouse = cast(str, shutil.which('opencode')), cast(str, shutil.which('treehouse'))
        env = dict(env, TREEHOUSE_ROOT=str(root / 'fanout-pool'))
        helper = Path(__file__).resolve().parents[2] / 'herdr' / 'fanout.sh'
        tmux('resize-window', '-t', pane, '-x', '180', '-y', '60')
        neighbor = tmux('split-window', '-d', '-h', '-l', '20', '-t', pane,
                        '-P', '-F', '#{pane_id}', 'sleep 120').stdout.strip()

        def rectangle():
            return tmux('display-message', '-p', '-t', neighbor,
                        '#{pane_id}:#{pane_pid}:#{pane_left}:#{pane_top}:#{pane_width}:#{pane_height}').stdout

        neighbor_before = rectangle()
        panes_before = set(tmux('list-panes', '-a', '-F', '#{pane_id}').stdout.split())
        sessions_before = {item['id'] for item in api('session.list')}
        history = api('session.context', session=source)
        source_info = api('session.get', session=source)
        original = owner.snapshot(binary, pane, env)
        result = subprocess.run(['bash', str(helper)], cwd=root, env=env,
                                capture_output=True, text=True, timeout=100)
        self.assertEqual(result.returncode, 0, result.stderr)
        created = set(tmux('list-panes', '-a', '-F', '#{pane_id}').stdout.split()) - panes_before
        self.assertEqual(len(created), 3, result.stdout)
        rectangles = [tuple(map(int, tmux('display-message', '-p', '-t', cell,
                          '#{pane_left} #{pane_top} #{pane_width} #{pane_height}').stdout.split()))
                      for cell in created | {pane}]
        lefts, tops = {cell[0] for cell in rectangles}, {cell[1] for cell in rectangles}
        self.assertEqual(len(lefts), 2)
        self.assertEqual(len(tops), 2)
        self.assertEqual({cell[:2] for cell in rectangles}, {(x, y) for x in lefts for y in tops})
        self.assertLessEqual(max(cell[2] for cell in rectangles) - min(cell[2] for cell in rectangles), 1)
        self.assertLessEqual(max(cell[3] for cell in rectangles) - min(cell[3] for cell in rectangles), 1)
        child_sessions, leases = set(), set()
        try:
            for child_pane in created:
                child_env = dict(env, TMUX_PANE=child_pane)
                snapshot = owner.snapshot(binary, child_pane, child_env)
                child = owner.explicit_session(snapshot['argv'])
                lease = snapshot['directory']
                child_sessions.add(child)
                leases.add(lease)
                self.assertTrue(Path(lease).is_relative_to(root / 'fanout-pool'))
                self.assertEqual(owner.verify(binary, child, child_pane, child_env)['session'], child)
                self.assertIn('offline history proof', json.dumps(api('session.context', session=child)))
            self.assertEqual(len(child_sessions), 3)
            self.assertNotIn(source, child_sessions)
            self.assertEqual(len(leases), 3)
            self.assertEqual(rectangle(), neighbor_before)
            self.assertEqual(owner.snapshot(binary, pane, env), original)
            self.assertEqual(api('session.context', session=source), history)
            for field in ('id', 'title', 'location'):
                self.assertEqual(api('session.get', session=source)[field], source_info[field])
            # A user editing a new fork adopts it. Rollback must leave all its
            # resources intact, even though the process/session remains idle.
            sys.path.insert(0, str(helper.parent.parent / 'herdr'))
            try:
                import opencode_session_clone as factory
            finally:
                sys.path.pop(0)
            proof = owner.verify(binary, child, child_pane, child_env)
            info = api('session.get', session=child)
            allocation = dict(proof=proof, pane=child_pane, session=child, source_session=source,
                              service=owner.Service(binary, env), lease=lease,
                              revision=subprocess.check_output(['git', '-C', lease, 'rev-parse', 'HEAD'],
                                                               env=env, text=True).strip(),
                              context=api('session.context', session=child),
                              info={key: info[key] for key in ('title', 'location')})
            api('session.update', {'title': 'Adopted private test fork'}, child)
            self.assertFalse(factory.rollback_completed(allocation, env))
            self.assertIn(child_pane, tmux('list-panes', '-a', '-F', '#{pane_id}').stdout.split())
            self.assertEqual(api('session.get', session=child)['title'], 'Adopted private test fork')
            api('session.update', {'title': info['title']}, child)
            ignored = Path(lease) / 'ignored draft.txt'
            excludes = root / 'private-ignore'
            excludes.write_text('ignored draft.txt\n')
            ignored.write_text('ignored private work must survive rollback\n')
            ignored_env = dict(env, GIT_CONFIG_COUNT='1', GIT_CONFIG_KEY_0='core.excludesFile',
                               GIT_CONFIG_VALUE_0=str(excludes))
            self.assertEqual(subprocess.check_output(['git', '-C', lease, 'status', '--porcelain'],
                                                     env=ignored_env, text=True), '')
            self.assertFalse(factory.rollback_completed(allocation, ignored_env))
            self.assertIn(child_pane, tmux('list-panes', '-a', '-F', '#{pane_id}').stdout.split())
            self.assertEqual(api('session.get', session=child)['location']['directory'], lease)
            self.assertEqual(ignored.read_text(), 'ignored private work must survive rollback\n')
            ignored.unlink()  # Dispose only this private fixture before the next case.
            draft = Path(lease) / 'user draft.txt'
            draft.write_text('private test work must survive rollback\n')
            self.assertFalse(factory.rollback_completed(allocation, env))
            self.assertIn(child_pane, tmux('list-panes', '-a', '-F', '#{pane_id}').stdout.split())
            self.assertEqual(draft.read_text(), 'private test work must survive rollback\n')
            self.assertEqual(api('session.get', session=child)['location']['directory'], lease)
            subprocess.run(['git', '-C', lease, 'add', '--', draft.name], env=env, check=True)
            subprocess.run(['git', '-C', lease, '-c', 'user.name=Test', '-c',
                            'user.email=test@example.invalid', 'commit', '-qm', 'private adoption proof'],
                           env=env, check=True)
            self.assertFalse(factory.rollback_completed(allocation, env))
            self.assertIn(child_pane, tmux('list-panes', '-a', '-F', '#{pane_id}').stdout.split())
            self.assertEqual(api('session.get', session=child)['location']['directory'], lease)
            self.assertEqual(draft.read_text(), 'private test work must survive rollback\n')
        finally:
            for child_pane in created:
                tmux('kill-pane', '-t', child_pane, check=False)
            for child in child_sessions:
                api('session.remove', session=child)
            for lease in leases:
                subprocess.run([treehouse, 'return', lease], cwd=repo, env=env,
                               stdin=subprocess.DEVNULL, capture_output=True, check=True, timeout=20)
        # Fail acquisition three, after two successful real forks and TUIs.
        shim = root / 'late-failure'
        shim.mkdir()
        counter = shim / 'count'
        script = shim / 'treehouse'
        script.write_text('#!/usr/bin/python3\nimport os,sys\nfrom pathlib import Path\n'
                          f'p=Path({str(counter)!r})\n'
                          'if sys.argv[1]=="get":\n'
                          ' n=int(p.read_text())+1 if p.exists() else 1\n'
                          ' p.write_text(str(n))\n'
                          ' if n==3: sys.exit(9)\n'
                          f'os.execv({treehouse!r},[{treehouse!r},*sys.argv[1:]])\n')
        script.chmod(0o755)
        failed = subprocess.run(['bash', str(helper)], cwd=root,
                                env=dict(env, PATH=str(shim) + ':' + env['PATH']),
                                capture_output=True, text=True, timeout=100)
        self.assertNotEqual(failed.returncode, 0)
        self.assertEqual(counter.read_text(), '3', failed.stderr)
        self.assertEqual(set(tmux('list-panes', '-a', '-F', '#{pane_id}').stdout.split()), panes_before)
        self.assertEqual({item['id'] for item in api('session.list')}, sessions_before)
        self.assertEqual(rectangle(), neighbor_before)
        self.assertEqual(owner.snapshot(binary, pane, env), original)
        self.assertEqual(api('session.context', session=source), history)
        pool = subprocess.check_output([treehouse, 'status', '--json'], cwd=repo, env=env, text=True)
        self.assertNotIn('"leased"', pool)


if __name__ == '__main__':
    unittest.main()
