"""Argument preservation for the separately integrated resumed-session macro."""
import importlib.util
import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stderr
from pathlib import Path
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location('opencode_session_clone', ROOT / 'opencode_session_clone.py')
assert SPEC and SPEC.loader
CLONE = importlib.util.module_from_spec(SPEC)
sys.path.insert(0, str(ROOT))
try:
    SPEC.loader.exec_module(CLONE)
finally:
    sys.path.pop(0)


class OpenCodeSessionCloneTests(unittest.TestCase):
    def test_completed_rollback_retains_dirty_or_committed_git_work(self):
        proof = dict(argv=['opencode', '-s', 'ses_child'], pane='%3', directory='/lease')
        info = dict(title='fork', location={'directory': '/lease'})
        for state in ('dirty', 'ignored', 'committed'):
            with self.subTest(state=state):
                service = Mock()
                service.api.side_effect = lambda operation, **kwargs: ['original'] if operation == 'session.context' else info
                target = dict(proof=proof, pane='%3', session='ses_child', source_session='ses_source',
                              context=['original'], info=info, service=service, lease='/lease',
                              lease_id='identity', holder='holder', revision='allocated-revision')

                def run(arguments, *args, state=state, **kwargs):
                    if 'status' in arguments:
                        if state == 'dirty':
                            return '?? new draft.txt'
                        return '!! ignored draft.txt' if state == 'ignored' and '--ignored' in arguments else ''
                    if 'rev-parse' in arguments:
                        return 'new-user-commit' if state == 'committed' else 'allocated-revision'
                    return ''

                with patch.object(CLONE.ownership, 'verify', return_value=proof), \
                     patch.object(CLONE, 'run', side_effect=run) as calls, redirect_stderr(io.StringIO()):
                    self.assertFalse(CLONE.rollback_completed(target, {}))
                self.assertTrue(all(call.args[0][0] == 'git' for call in calls.call_args_list))
                self.assertNotIn('session.remove', [call.args[0] for call in service.api.call_args_list])

    def test_completed_allocation_retains_changed_or_adopted_work(self):
        proof = dict(argv=['opencode', '-s', 'ses_child'], pane='%3', directory='/lease')
        info = dict(title='fork', location={'directory': '/lease'})
        for changed in ('owner', 'history', 'metadata', 'source', 'none'):
            with self.subTest(changed=changed):
                service = Mock()
                service.api.side_effect = lambda operation, changed=changed, **kwargs: (
                    ['new user turn'] if changed == 'history' else ['original']) if operation == 'session.context' else (
                        dict(info, title='adopted') if changed == 'metadata' else info)
                target = dict(proof=proof, pane='%3', session='ses_child', source_session='ses_source',
                              context=['original'], info=info, service=service, lease='/lease',
                              lease_id='identity', holder='transaction-holder', revision='original-revision')
                if changed == 'source':
                    target['session'] = target['source_session']
                with patch.object(CLONE.ownership, 'verify', return_value=(
                        dict(proof, pid=999) if changed == 'owner' else proof)), \
                     patch.object(CLONE, 'run', side_effect=lambda args, *a, **kw:
                                  'original-revision' if 'rev-parse' in args else '') as run, \
                     redirect_stderr(io.StringIO()):
                    self.assertEqual(CLONE.rollback_completed(target, {}), changed == 'none')
                if changed == 'none':
                    self.assertEqual(run.call_args_list[2].args[0], ['tmux', 'kill-pane', '-t', '%3'])
                    self.assertEqual(run.call_args_list[3].args[0], [
                        'treehouse', 'return', '/lease', '--if-lease-id=identity',
                        '--if-lease-holder=transaction-holder'])
                    service.api.assert_any_call('session.remove', sessionID='ses_child')
                else:
                    run.assert_not_called()
                    self.assertNotIn('session.remove', [call.args[0] for call in service.api.call_args_list])

    def test_rewrites_session_and_directory_preserving_other_literal_arguments(self):
        lease = '/leased worktree/Ω $(literal)'
        for arguments, expected in [
            (['--session', 'ses_old'], ['--session', 'ses_new', lease]),
            (['--session=ses_old', '/source'], ['--session=ses_new', lease]),
            (['-sses_old', '--', '/source'], ['-sses_new', '--', lease]),
            (['--log-level', '-snot-a-session', '-s', 'ses_old', '--auto'],
             ['--log-level', '-snot-a-session', '-s', 'ses_new', '--auto', lease]),
        ]:
            with self.subTest(arguments=arguments):
                self.assertEqual(CLONE.target_argv(['opencode', *arguments], 'ses_new', lease),
                                 ['opencode', *expected])

    def test_unverified_modes_and_automatic_submission_refuse_before_acquiring(self):
        for arguments in [
            ['--session', 'ses_old', '--prompt', 'automatic message'],
            ['--session=ses_old', '--prompt=automatic message'],
            ['--session', 'ses_old', '--server=http://127.0.0.1:1234'],
            ['--session', 'ses_old', '--continue'],
        ]:
            with self.subTest(arguments=arguments), self.assertRaises(ValueError):
                CLONE.target_argv(['opencode', *arguments], 'ses_new', '/lease')

    def test_mini_rewrites_session_without_appending_directory_or_rewriting_option_values(self):
        arguments = ['opencode', 'mini', '-s', 'ses_old', '--no-replay', '--model', '-snot-a-session',
                     '--agent', 'build', '--replay-limit', '20']
        expected = [*arguments]
        expected[3] = 'ses_new'
        self.assertEqual(CLONE.target_argv(arguments, 'ses_new', '/leased worktree'), expected)

    def test_move_failure_returns_only_its_identity_guarded_lease_when_fork_cleanup_succeeds(self):
        for cleanup_fails in (False, True):
            with self.subTest(cleanup_fails=cleanup_fails), tempfile.TemporaryDirectory() as temporary:
                root = Path(temporary)
                source, lease, common = (root / name for name in ('source', 'lease', 'common'))
                for directory in (source, lease, common):
                    directory.mkdir()
                argv = ['opencode', '--session', 'ses_source']
                proof = {'argv': argv, 'directory': str(source)}
                calls: list[list[str]]
                holders: list[str]
                calls, holders = [], []

                def run(arguments, env, cwd=None, timeout=20, *, calls=calls, common=common, holders=holders, lease=lease, source=source):
                    calls.append(arguments)
                    if arguments[:2] == ['treehouse', 'get']:
                        holder = arguments[arguments.index('--lease-holder') + 1]
                        holders.append(holder)
                        return json.dumps({'path': str(lease), 'lease_id': 'allocation-id', 'lease_holder': holder})
                    if arguments[:2] == ['treehouse', 'return']:
                        return ''
                    if '--show-toplevel' in arguments:
                        return str(source if cwd is None else lease)
                    if '--git-common-dir' in arguments:
                        return str(common)
                    if arguments == ['git', 'branch', '--show-current']:
                        return 'main'
                    if arguments == ['git', 'rev-parse', 'HEAD']:
                        return 'source-revision'
                    self.fail('unexpected boundary invocation')

                class Service:
                    def api(self, operation, *args, cleanup_fails=cleanup_fails, source=source, **kwargs):
                        if operation == 'session.fork':
                            return {'id': 'ses_new', 'location': {'directory': str(source)}}
                        if operation == 'session.move':
                            raise ValueError('controlled move failure')
                        if operation == 'session.remove':
                            if cleanup_fails:
                                raise ValueError('controlled cleanup failure')
                            return None
                        raise AssertionError('unexpected API operation')

                with patch.object(CLONE.ownership, 'verify', return_value=proof), \
                     patch.object(CLONE.ownership, 'Service', return_value=Service()), \
                     patch.object(CLONE.os, 'getcwd', return_value=str(source)), \
                     patch.object(CLONE, 'run', run), redirect_stderr(io.StringIO()), \
                     self.assertRaisesRegex(ValueError, 'controlled move failure'):
                    CLONE.clone(argv, {'TMUX_PANE': '%7'})
                returned = [call for call in calls if call[:2] == ['treehouse', 'return']]
                expected = [] if cleanup_fails else [[
                    'treehouse', 'return', str(lease), '--if-lease-id=allocation-id',
                    '--if-lease-holder=' + holders[0]]]
                self.assertEqual(returned, expected)


if __name__ == '__main__':
    unittest.main()
