"""Receipt policy complements installed Treehouse/PTY fan-out acceptance."""
import importlib.util
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
SPEC = importlib.util.spec_from_file_location('program_clone_lease',
                                             Path(__file__).resolve().parents[1] / 'program_clone_lease.py')
assert SPEC and SPEC.loader
LEASE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(LEASE)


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

    def test_invalid_source_or_layout_refuses_before_external_calls(self):
        for argv, env in [([], {}), (['program'], {}), (['program'], {'TMUX': 'server', 'TMUX_PANE': '%1',
                                                                 'BOOTSTRAP_CLONE_PERCENT': '100'})]:
            with self.subTest(env=env), patch.object(LEASE, 'run') as run, self.assertRaises(ValueError):
                LEASE.clone(argv, env)
            run.assert_not_called()


if __name__ == '__main__':
    unittest.main()
