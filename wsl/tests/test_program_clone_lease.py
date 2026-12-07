"""Receipt policy complements installed Treehouse/PTY fan-out acceptance."""
import importlib.util
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import MagicMock, Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "herdr"))
SPEC = importlib.util.spec_from_file_location('program_clone_lease',
                                             Path(__file__).resolve().parents[2] / 'herdr/program_clone_lease.py')
assert SPEC and SPEC.loader
LEASE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(LEASE)


class FakeClock:
    """Stands in for the time module in clone(): sleeping advances the clock at once."""

    def __init__(self):
        self.now = 0.0

    def monotonic(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds


class ProgramLeaseTests(unittest.TestCase):
    def test_plain_directory_allocation_does_not_create_a_repository_or_hide_git_errors(self):
        with tempfile.TemporaryDirectory() as temporary:
            cwd = Path(temporary).resolve()
            env = dict(os.environ, GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM='1')
            receipt = LEASE.allocate(['codex', '--model', 'test'], env, cwd)
            self.assertEqual(receipt, {'cwd': str(cwd), 'argv': ['codex', '--model', 'test', '-C', str(cwd)]})
            self.assertEqual(list(cwd.iterdir()), [])
            (cwd / '.git').mkdir()
            with self.assertRaises((ValueError, subprocess.CalledProcessError)):
                LEASE.allocate(['codex'], env, cwd)
            (cwd / '.git' / 'HEAD').write_text('invalid git metadata')
            with self.assertRaises((ValueError, subprocess.CalledProcessError)):
                LEASE.allocate(['codex'], env, cwd)

    def test_plain_directory_rollback_checks_ownership_and_only_closes_its_new_pane(self):
        receipt = dict(pane='%2', origin='%1', target='%1', server='server',
                       proof={'pid': 7}, cwd='/shared directory')
        for changed in (False, True):
            with self.subTest(changed=changed), patch.object(LEASE, 'server', return_value='server'), \
                 patch.object(LEASE, 'snapshot', return_value={'pid': 8 if changed else 7}), \
                 patch.object(LEASE, 'run') as runner, redirect_stderr(io.StringIO()):
                self.assertEqual(LEASE.rollback(receipt, {}), not changed)
                if changed:
                    runner.assert_not_called()
                else:
                    runner.assert_called_once_with(['tmux', 'kill-pane', '-t', '%2'], {}, timeout=4)

    def test_codex_resume_refuses_before_snapshot_or_lease_for_native_and_npm_launchers(self):
        env = {'TMUX': 'server', 'TMUX_PANE': '%1'}
        with tempfile.TemporaryDirectory() as temporary:
            wrapper = Path(temporary) / '@openai/codex/bin/codex.js'
            wrapper.parent.mkdir(parents=True)
            wrapper.touch()
            for prefix in (['codex'], ['node', str(wrapper)]):
                for args in (['resume', 'source-id'], ['-C/source', 'resume', '--last'],
                             ['--model', 'model', 'resume'], ['exec', '--color', 'never', 'resume', 'source-id'],
                             ['e', '--config', 'key="resume"', 'resume', '--last']):
                    with self.subTest(prefix=prefix, args=args), patch.object(LEASE, 'snapshot') as snapshot, \
                         patch.object(LEASE, 'run') as run, self.assertRaisesRegex(ValueError, 'Codex.*resume'):
                        LEASE.clone([*prefix, *args], env)
                    snapshot.assert_not_called()
                    run.assert_not_called()

    def test_codex_resume_guard_preserves_literal_values_and_explicit_fork(self):
        for argv in (['codex', '--model', 'resume'], ['codex', '--profile', 'resume'],
                     ['codex', '--', 'resume'], ['codex', 'fork', 'parent-id'],
                     ['codex', 'exec', '--output-schema', 'resume', '--', 'resume'],
                     ['other-program', 'resume']):
            with self.subTest(argv=argv):
                LEASE.validate_session_launch(argv)

    def test_codex_gets_explicit_lease_cwd_when_its_launch_omits_the_option(self):
        for argv, expected in [
            (['codex'], ['codex', '-C', '/lease']),
            (['codex', 'fork', 'parent-id'], ['codex', 'fork', 'parent-id', '-C', '/lease']),
            (['codex', '--', '-C literal prompt'], ['codex', '-C', '/lease', '--', '-C literal prompt']),
            (['codex', '--model', '-Cliteral'], ['codex', '--model', '-Cliteral', '-C', '/lease']),
            (['codex', '--config', '--cd=/literal'], ['codex', '--config', '--cd=/literal', '-C', '/lease']),
        ]:
            with self.subTest(argv=argv):
                self.assertEqual(LEASE.rewrite(argv, '/lease'), expected)

    def test_source_branch_resolver_uses_only_exact_local_tips_without_mutation(self):
        for current, candidates, expected in [('main', '', 'main'), ('', 'zeta\nalpha', 'alpha'),
                                                ('', '', None)]:
            with self.subTest(current=current, candidates=candidates):
                calls: list[list[str]] = []

                def runner(args, env, *, calls=calls, candidates=candidates, current=current):
                    calls.append(args)
                    if args == ['git', 'branch', '--show-current']:
                        return current
                    self.assertEqual(args, ['git', 'for-each-ref', '--format=%(refname:lstrip=2)',
                                            '--points-at=HEAD', 'refs/heads/'])
                    return candidates

                if expected is None:
                    with self.assertRaisesRegex(ValueError, 'no local branch'):
                        LEASE.source_branch({}, runner)
                else:
                    self.assertEqual(LEASE.source_branch({}, runner), expected)
                self.assertEqual(len(calls), 1 if current else 2)

    def test_omp_resume_modes_refuse_before_snapshot_or_leasing(self):
        env = {'TMUX': 'server', 'TMUX_PANE': '%1'}
        for args in (['--resume', '/session.jsonl'], ['--resume=/session.jsonl'],
                     ['-r', '/session.jsonl'], ['--session', '/session.jsonl'],
                     ['--restore', '/session.jsonl'], ['--continue'], ['-c'],
                     ['--plan', '--continue']):
            with self.subTest(args=args), patch.object(LEASE, 'snapshot') as snapshot, \
                 patch.object(LEASE, 'run') as run, self.assertRaisesRegex(ValueError, 'OMP.*session'):
                LEASE.clone(['/usr/bin/omp', *args], env)
            snapshot.assert_not_called()
            run.assert_not_called()

    def test_omp_session_guard_preserves_literal_values_and_native_fork(self):
        for argv in (['omp', '--system-prompt', '--resume', '--cwd', '/source'],
                     ['omp', '--config', '--session', '--fork', '/session.jsonl'],
                     ['omp', '--system-prompt=--resume', '--fork=/session.jsonl'],
                     ['omp', '--', '--resume'], ['other-program', '--resume']):
            with self.subTest(argv=argv):
                LEASE.validate_session_launch(argv)

    def test_rewrite_preserves_literals_and_matches_existing_agent_cwd_forms(self):
        lease = '/leased Ω worktree/$(literal)'
        for argv, expected in [
            (['opencode'], ['opencode', lease]),
            (['opencode', '--prompt', '-C fake', '/source'], ['opencode', '--prompt', '-C fake', lease]),
            (['opencode', '--log-level', 'debug', '--', '/source'], ['opencode', '--log-level', 'debug', '--', lease]),
            (['opencode', 'mini', '--model', 'literal value'], ['opencode', 'mini', '--model', 'literal value']),
            (['omp', '--cwd', '/source', '--', '--cwd=/keep'], ['omp', '--cwd', lease, '--', '--cwd=/keep']),
            (['omp', '--cwd=/source'], ['omp', '--cwd=' + lease]),
            (['omp', '--system-prompt', '--cwd=/literal', '--cwd', '/source'],
             ['omp', '--system-prompt', '--cwd=/literal', '--cwd', lease]),
            (['omp', '--append-system-prompt', '--cwd', '--cwd=/source'],
             ['omp', '--append-system-prompt', '--cwd', '--cwd=' + lease]),
            (['codex', '--cd=/source', '-C', '/second'], ['codex', '--cd=' + lease, '-C', lease]),
            (['codex', '-C/source', '-C=/second', '--', '-C/keep'], ['codex', '-C' + lease, '-C=' + lease, '--', '-C/keep']),
        ]:
            with self.subTest(argv=argv):
                self.assertEqual(LEASE.rewrite(argv, lease), expected)
        with tempfile.TemporaryDirectory() as temporary:
            wrapper = Path(temporary) / '@openai/codex/bin/codex.js'
            wrapper.parent.mkdir(parents=True)
            argv = ['node', str(wrapper), '-C/source']
            self.assertEqual(LEASE.rewrite(argv, lease), argv, 'uninstalled lookalikes are not package entrypoints')
            wrapper.touch()
            self.assertEqual(LEASE.rewrite(argv, lease), ['node', str(wrapper), '-C' + lease])

    def test_changed_owner_server_git_or_source_prevents_destructive_cleanup(self):
        for state in ('owner', 'server', 'source', 'dirty', 'head', 'lease', 'holder', 'return-failure', 'clean'):
            with self.subTest(state=state):
                receipt = dict(pane='%2', origin='%1', target='%1', server='server', proof={'pid': 7},
                               lease='/lease', revision='allocated', lease_id='identity', holder='holder')
                if state == 'source':
                    receipt['pane'] = '%1'
                calls: list[list[str]] = []

                def run(args, *a, calls=calls, state=state, **kw):
                    calls.append(args)
                    if args[0] == 'git':
                        if 'status' in args:
                            self.assertIn('--ignored', args)
                            self.assertEqual(a[0]['GIT_OPTIONAL_LOCKS'], '0')
                            return '!! private draft' if state == 'dirty' else ''
                        return 'new-commit' if state == 'head' else 'allocated'
                    if args[:2] == ['treehouse', 'return'] and state == 'return-failure':
                        raise subprocess.SubprocessError('controlled conditional return failure')
                    if args[:2] == ['treehouse', 'status']:
                        return json.dumps([dict(path='/lease', lease_id='changed' if state == 'lease' else 'identity',
                                                lease_holder='adopted' if state == 'holder' else 'holder')])
                    return ''

                with patch.object(LEASE, 'server', return_value='new-server' if state == 'server' else 'server'), \
                     patch.object(LEASE, 'snapshot', return_value={'pid': 8 if state == 'owner' else 7}), \
                     patch.object(LEASE, 'run', run), redirect_stderr(io.StringIO()):
                    self.assertEqual(LEASE.rollback(receipt, {}), state == 'clean')
                mutations = [call for call in calls if call[0] != 'git' and call[:2] != ['treehouse', 'status']]
                if state in {'clean', 'return-failure'}:
                    self.assertEqual(mutations, [['tmux', 'kill-pane', '-t', '%2'],
                                                ['treehouse', 'return', '/lease', '--if-lease-id=identity',
                                                 '--if-lease-holder=holder']])
                else:
                    self.assertEqual(mutations, [])

    def test_clean_allocation_before_split_returns_without_killing_any_pane(self):
        calls = []

        def run(args, *a, **kw):
            calls.append(args)
            return 'allocated' if args == ['git', 'rev-parse', 'HEAD'] else ''

        receipt = dict(lease='/lease', revision='allocated', lease_id='identity', holder='holder')
        with patch.object(LEASE, 'run', run):
            self.assertTrue(LEASE.rollback(receipt, {}))
        self.assertFalse(any(call[0] == 'tmux' for call in calls))
        self.assertEqual(calls[-1], ['treehouse', 'return', '/lease', '--if-lease-id=identity', '--if-lease-holder=holder'])

    def test_adoption_while_reading_git_state_is_caught_before_killing_the_pane(self):
        receipt = dict(pane='%2', origin='%1', target='%1', server='server', proof={'pid': 7},
                       lease='/lease', revision='allocated', lease_id='identity', holder='holder')
        calls = []

        def run(args, *a, **kw):
            calls.append(args)
            return 'allocated' if args == ['git', 'rev-parse', 'HEAD'] else ''

        with patch.object(LEASE, 'server', return_value='server'), \
             patch.object(LEASE, 'snapshot', side_effect=[{'pid': 7}, {'pid': 8}]), \
             patch.object(LEASE, 'run', run), redirect_stderr(io.StringIO()):
            self.assertFalse(LEASE.rollback(receipt, {}))
        self.assertTrue(all(call[0] == 'git' for call in calls))

    def test_a_stable_launcher_snapshot_is_not_program_proof(self):
        # Under load the wrapper can sit in the pane long enough for two equal reads.
        program = ['/usr/bin/python3', '-c', 'import time; time.sleep(120)']
        for backend in ('herdr', 'tmux'):
            with self.subTest(backend=backend):
                wrapper = self.wrapper(backend, program)
                # pyenv's python3 is a bash script: bash holds the pane before the interpreter does.
                shim = ['/bin/bash', '/home/u/.pyenv/shims/python3', *wrapper[1:]] if backend == 'herdr' else wrapper
                stages = [shim] * 3 + [wrapper] * 3 + [program] * 2
                receipt = self.clone_through(backend, program, stages)
                self.assertEqual(receipt['proof']['argv'], program)
                self.assertLess(self.clock.now, LEASE.FOREGROUND_WAIT)

    def test_a_program_that_never_execs_fails_clearly(self):
        program = ['/usr/bin/python3', '-c', 'import time; time.sleep(120)']
        for backend, name in (('herdr', 'Herdr launch.py'), ('tmux', '/usr/bin/env')):
            with self.subTest(backend=backend):
                stages = [self.wrapper(backend, program)] * 1000
                with self.assertRaisesRegex(ValueError, 'launcher.*' + re.escape(name)):
                    self.clone_through(backend, program, stages)
                self.assertGreaterEqual(self.clock.now, LEASE.FOREGROUND_WAIT)
                self.assertLess(self.clock.now, LEASE.FOREGROUND_WAIT + 1)
                self.assertEqual(len(self.rolled_back), 1, 'the unproven pane and its allocation are reclaimed')

    def test_a_read_that_fails_after_the_launcher_left_does_not_name_the_launcher(self):
        program = ['/usr/bin/python3', '-c', 'import time; time.sleep(120)']
        for backend in ('herdr', 'tmux'):
            with self.subTest(backend=backend):
                stages = [self.wrapper(backend, program)] * 3 + [OSError('pane process gone')] * 1000
                with self.assertRaisesRegex(ValueError, 'stable foreground.*pane process gone') as caught:
                    self.clone_through(backend, program, stages)
                self.assertNotIn('launcher', str(caught.exception))

    def test_the_launcher_is_read_from_the_manifest_herdr_launched_the_pane_from(self):
        program = ['/usr/bin/python3', '-c', 'import time; time.sleep(120)']
        with tempfile.TemporaryDirectory() as root:
            command = ['python3', '-c', 'import runpy; runpy.run_path("elsewhere/launch.py")']
            (Path(root) / 'herdr-plugin.toml').write_text(
                f'[[panes]]\nid = "launch"\ncommand = {json.dumps(command)}\n')
            other = ['/usr/bin/python3', *command[1:]]
            receipt = self.clone_through('herdr', program, [other] * 3 + [program] * 2,
                                         plugin_env={'HERDR_PLUGIN_ROOT': root})
            self.assertEqual(receipt['proof']['argv'], program)

    def test_an_unreadable_launch_manifest_is_named_not_waited_out(self):
        program = ['/usr/bin/python3', '-c', 'import time; time.sleep(120)']
        with tempfile.TemporaryDirectory() as root:
            with self.assertRaisesRegex(ValueError, 'Herdr launch manifest.*herdr-plugin.toml'):
                self.clone_through('herdr', program, [program] * 3, plugin_env={'HERDR_PLUGIN_ROOT': root})
            self.assertLess(self.clock.now, 1)
            self.assertEqual(len(self.rolled_back), 1)

    @staticmethod
    def wrapper(backend, program):
        if backend == 'tmux':
            return ['/usr/bin/env', '--', *program]
        manifest = Path(__file__).resolve().parents[2] / 'herdr/herdr-plugin.toml'
        command = re.search(r'^command = (\[.*\])$', manifest.read_text(), re.M)
        assert command, 'the Herdr runtime plugin declares its launch command'
        # A macOS python3 shim re-execs the interpreter under another argv[0].
        return ['/Library/Frameworks/Python.framework/Python', *json.loads(command.group(1))[1:]]

    def clone_through(self, backend, program, stages, plugin_env=None):
        """Run clone() against scripted pane snapshots: the target's, then the new pane's in order. A stage
        that is an exception is raised by that read; plugin_env is the new pane's environment.

        Leaves the fake clock and the receipts clone() rolled back on self.
        """
        clock = FakeClock()
        rolled_back: list[dict] = []
        self.clock, self.rolled_back = clock, rolled_back
        if backend == 'herdr':
            env, target, pane = {'HERDR_SOCKET_PATH': '/herdr.sock', 'HERDR_PANE_ID': 'w1:p1'}, 'w1:p1', 'w1:p2'
        else:
            env, target, pane = {'TMUX': 'server', 'TMUX_PANE': '%1'}, '%1', '%2'
        before = dict(pane=target, argv=['zsh'], directory='/source', server='server')
        remaining = iter(stages)

        def snapshot(which, _env):
            if which == target:
                return before
            stage = next(remaining)
            if isinstance(stage, Exception):
                raise stage
            return dict(pane=pane, pid=42, start='start', argv=stage, directory='/', server='server')

        client = MagicMock()
        client.return_value.spawn.return_value = pane
        with patch.object(LEASE, 'snapshot', snapshot), patch.object(LEASE, 'server', return_value='server'), \
             patch.object(LEASE, 'allocate', return_value={'cwd': '/', 'argv': list(program)}), \
             patch.object(LEASE, 'run', return_value=pane), patch.object(LEASE, 'HerdrClient', client), \
             patch.object(LEASE, 'pane_pid', return_value=42), \
             patch.object(LEASE, 'process', return_value=Mock(start='start')), \
             patch.object(LEASE, 'rollback', lambda receipt, _env: rolled_back.append(receipt)), \
             patch.object(LEASE.procinfo, 'environ', lambda _pid, _keys: dict(plugin_env or {})), \
             patch.object(LEASE, 'time', clock):
            return LEASE.clone(program, env)

    def test_invalid_source_or_layout_refuses_before_external_calls(self):
        for argv, env in [([], {}), (['program'], {}), (['program'], {'TMUX': 'server', 'TMUX_PANE': '%1',
                                                                 'BOOTSTRAP_CLONE_PERCENT': '100'})]:
            with self.subTest(env=env), patch.object(LEASE, 'run') as run, self.assertRaises(ValueError):
                LEASE.clone(argv, env)
            run.assert_not_called()


class SweepTests(unittest.TestCase):
    """Idle clone leases go back to the pool; anything that could lose work or a live program stays."""

    def test_sweep_returns_only_idle_clean_branch_backed_clone_leases(self):
        expired = datetime.now(UTC) - LEASE.SWEEP_GRACE - timedelta(seconds=1)
        old, young = expired.isoformat(), (datetime.now(UTC) - timedelta(seconds=30)).isoformat()
        # Go writes a shorter fraction when the nanoseconds end in zeros.
        short_fraction = expired.strftime('%Y-%m-%dT%H:%M:%S.%f')[:-1] + '+00:00'
        leased = dict(status='leased', lease_holder='bootstrap-fanout-a', lease_id='id-a', leased_at=old, processes=[])
        listing = [
            dict(leased, path='/pool/available', status='available'),
            dict(leased, path='/pool/manual', lease_holder=''),
            dict(leased, path='/pool/foreign', lease_holder='someone-else'),
            dict(leased, path='/pool/busy', processes=[dict(pid=4, command='claude')]),
            dict(leased, path='/pool/young', leased_at=young),
            dict(leased, path='/pool/no-timestamp', leased_at=None),
            dict(leased, path='/pool/bad-timestamp', leased_at='yesterday'),
            dict(leased, path='/pool/naive-timestamp', leased_at=old[:19]),
            dict(leased, path='/pool/gone'),
            dict(leased, path='/pool/dirty'),
            dict(leased, path='/pool/unbranched'),
            dict(leased, path='/pool/done', lease_id='id-done', lease_holder='bootstrap-fanout-done'),
            dict(leased, path='/pool/done-short-fraction', leased_at=short_fraction),
            dict(leased, path='/pool/fbs', lease_id='id-fbs', lease_holder='freebuff'),
            dict(leased, path='/pool/fbs-busy', lease_holder='freebuff', processes=[dict(pid=5, command='freebuff')]),
        ]
        calls: list[tuple[list[str], str | None]] = []

        def runner(args, env, cwd=None, **kw):
            calls.append((args, cwd))
            if args[:2] == ['treehouse', 'status']:
                return json.dumps(listing)
            if args[:2] == ['git', 'status']:
                self.assertEqual(env['GIT_OPTIONAL_LOCKS'], '0')
                self.assertNotIn('--ignored', args, 'ignored build output never blocks a return')
                if cwd == '/pool/gone':
                    raise FileNotFoundError(cwd)
                return ' M edited' if cwd == '/pool/dirty' else ''
            if args[:2] == ['git', 'for-each-ref']:
                return '' if cwd == '/pool/unbranched' else 'refs/heads/main'
            self.assertEqual(args[:2], ['treehouse', 'return'])
            return ''

        returned = LEASE.sweep({'PATH': '/bin'}, '/repo', runner)
        self.assertEqual(returned, ['/pool/done', '/pool/done-short-fraction', '/pool/fbs'])
        inspected = {cwd for args, cwd in calls if args[0] == 'git'}
        self.assertEqual(inspected, {'/pool/gone', '/pool/dirty', '/pool/unbranched', '/pool/done',
                                     '/pool/done-short-fraction', '/pool/fbs'})
        self.assertEqual([args for args, _ in calls if args[:2] == ['treehouse', 'return']], [
            ['treehouse', 'return', '/pool/done', '--if-lease-id=id-done', '--if-lease-holder=bootstrap-fanout-done'],
            ['treehouse', 'return', '/pool/done-short-fraction', '--if-lease-id=id-a',
             '--if-lease-holder=bootstrap-fanout-a'],
            ['treehouse', 'return', '/pool/fbs', '--if-lease-id=id-fbs', '--if-lease-holder=freebuff'],
        ])
        self.assertTrue(all(cwd == '/repo' for args, cwd in calls if args[0] == 'treehouse'),
                        'treehouse resolves the pool from the source repository')

    def test_sweep_rejects_an_invalid_listing_and_survives_a_contested_return(self):
        with self.assertRaisesRegex(ValueError, 'listing is invalid'):
            LEASE.sweep({}, '/repo', lambda *a, **kw: json.dumps([dict(no_path=True)]))
        old = (datetime.now(UTC) - LEASE.SWEEP_GRACE).isoformat()
        listing = [dict(status='leased', lease_holder='bootstrap-fanout-' + name, lease_id=name, leased_at=old,
                        processes=[], path='/pool/' + name) for name in ('taken', 'free')]

        def runner(args, env, cwd=None, **kw):
            if args[:2] == ['treehouse', 'status']:
                return json.dumps(listing)
            if args[:2] == ['git', 'for-each-ref']:
                return 'refs/heads/main'
            if args[:3] == ['treehouse', 'return', '/pool/taken']:
                raise subprocess.CalledProcessError(1, args, stderr='lease holder does not match')
            return ''

        self.assertEqual(LEASE.sweep({}, '/repo', runner), ['/pool/free'])

    def test_sweep_later_detaches_a_background_sweep_only_inside_a_repository(self):
        with patch.object(LEASE, 'repository_root', return_value=None), patch.object(LEASE.subprocess, 'Popen') as popen:
            LEASE.sweep_later({'PATH': '/bin'}, '/notes')
        popen.assert_not_called()
        with patch.object(LEASE, 'repository_root', return_value=Path('/repo')), \
             patch.object(LEASE.subprocess, 'Popen') as popen:
            LEASE.sweep_later({'PATH': '/bin'}, '/repo/src')
        popen.assert_called_once()
        args, kwargs = popen.call_args
        self.assertEqual(args[0], [sys.executable, LEASE.__file__, '--sweep', '/repo/src'])
        self.assertTrue(kwargs['start_new_session'], 'the launch that triggered it may exit first')
        self.assertEqual({kwargs['stdin'], kwargs['stdout'], kwargs['stderr']}, {subprocess.DEVNULL})
        with patch.object(LEASE, 'repository_root', side_effect=subprocess.CalledProcessError(128, 'git')), \
             patch.object(LEASE.subprocess, 'Popen') as popen:
            LEASE.sweep_later({'PATH': '/bin'}, '/broken')
        popen.assert_not_called()

    def test_sweep_command_reclaims_a_real_idle_slot_but_keeps_dirty_or_unbranched_work(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary).resolve()
            env = dict(os.environ, GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM='1',
                       GIT_AUTHOR_NAME='t', GIT_AUTHOR_EMAIL='t@example.invalid',
                       GIT_COMMITTER_NAME='t', GIT_COMMITTER_EMAIL='t@example.invalid')
            repo = root / 'repo'

            def git(*args, cwd=repo):
                return subprocess.run(['git', *args], cwd=cwd, env=env, check=True, capture_output=True,
                                      text=True).stdout.strip()

            git('init', '-q', '-b', 'main', str(repo), cwd=root)
            git('commit', '-q', '--allow-empty', '-m', 'initial')
            slots = {}
            for name in ('done', 'dirty', 'unbranched'):
                slots[name] = root / 'pool' / name / 'repo'
                git('worktree', 'add', '-q', '--detach', str(slots[name]))
            (slots['dirty'] / 'draft.txt').write_text('unsaved\n')
            git('commit', '-q', '--allow-empty', '-m', 'only here', cwd=slots['unbranched'])
            old = (datetime.now(UTC) - LEASE.SWEEP_GRACE).isoformat()
            listing = [dict(name=name, path=str(path), status='leased', lease_id='id-' + name,
                            lease_holder='bootstrap-fanout-' + name, leased_at=old, processes=[])
                       for name, path in slots.items()]
            (root / 'status.json').write_text(json.dumps(listing))
            fake = root / 'bin' / 'treehouse'
            fake.parent.mkdir()
            fake.write_text('#!/bin/sh\nprintf "%s\\n" "$*" >> "$TREEHOUSE_LOG"\n'
                            'case "$1" in status) cat "$TREEHOUSE_STATUS";; esac\n')
            fake.chmod(0o755)
            log = root / 'treehouse.log'
            env.update(PATH=f"{fake.parent}{os.pathsep}{env['PATH']}", TREEHOUSE_LOG=str(log),
                       TREEHOUSE_STATUS=str(root / 'status.json'))
            result = subprocess.run([sys.executable, str(LEASE.__file__), '--sweep', str(repo)], env=env,
                                    capture_output=True, text=True, timeout=30)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout.split(), [str(slots['done'])])
            self.assertEqual(log.read_text().splitlines(), [
                'status --json',
                f"return {slots['done']} --if-lease-id=id-done --if-lease-holder=bootstrap-fanout-done",
            ])
            self.assertTrue((repo / '.git' / 'bootstrap-lease-sweep.lock').is_file())
            self.assertTrue((slots['dirty'] / 'draft.txt').exists())


# The lease script's command line and import surface, as the other folders use them
# (the caller-flag contract is tests/terminal/program_clone_lease_callers_test.py).
def lease_command(*args):
    return subprocess.run([sys.executable, str(LEASE.__file__), *args], capture_output=True, text=True,
                          timeout=30, env=dict(os.environ, GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM='1'))


def test_holder_label_uses_the_prefix():
    first, second = lease_command('--holder'), lease_command('--holder')
    assert (first.returncode, second.returncode) == (0, 0), first.stderr + second.stderr
    labels = [first.stdout.strip(), second.stdout.strip()]
    assert all(re.fullmatch(LEASE.HOLDER_PREFIX + '[0-9a-f]+', label) for label in labels), labels
    assert labels[0] != labels[1]
    with tempfile.TemporaryDirectory() as plain:
        both = lease_command('--repository-root', plain, '--holder')
    assert both.returncode == 0, both.stderr
    root, holder = both.stdout.splitlines()
    assert root == 'null' and holder.startswith(LEASE.HOLDER_PREFIX), both.stdout


def test_unknown_flag_fails_with_prefix():
    # The parser refuses before any git, tmux or treehouse call, and names what it refused.
    for args, prefix, named in ((['--bogus'], 'fanout: ', '--bogus'), (['--sweep', '/repo', '--holder'], 'sweep: ', '--holder'),
                                (['--repository-root', '/repo', 'codex'], 'fanout: ', 'codex')):
        result = lease_command(*args)
        assert result.returncode == 1, (args, result)
        assert result.stderr.startswith(prefix) and named in result.stderr and result.stdout == '', (args, result.stderr)
    # A refusal after parsing keeps its mode's prefix.
    single = lease_command('--single')
    assert single.returncode == 1 and single.stderr.startswith('clone: '), single.stderr


if __name__ == '__main__':
    unittest.main()
