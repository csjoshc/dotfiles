"""Bounded argv/discovery/explicit-connection policy; live PTY proof is opt-in."""
import importlib.util
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "herdr"))
SPEC = importlib.util.spec_from_file_location(
    'opencode_session_owner', Path(__file__).resolve().parents[2] / 'herdr/opencode_session_owner.py')
assert SPEC and SPEC.loader
OWNER = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(OWNER)


class OpenCodeSessionOwnerTests(unittest.TestCase):
    def test_herdr_receipt_accepts_moved_alias_but_rejects_changed_identity(self):
        env = dict(HERDR_SOCKET_PATH='/private/herdr.sock', HERDR_PANE_ID='wA:pB',
                   TMUX='/outer', TMUX_PANE='%7')
        before = dict(argv=['opencode', '-s', 'ses_source'], directory='/project',
                      pane='wC:pD', terminal_id='terminal', server='socket-generation')
        for changed in ('none', 'socket', 'terminal', 'move', 'process', 'extra'):
            with self.subTest(changed=changed):
                service = Mock(pid=12, start='start', identity='service')
                receipt = '/private/herdr.sock\nwA:pB\n'
                if changed == 'socket':
                    receipt = '/foreign/herdr.sock\nwA:pB\n'
                if changed == 'extra':
                    receipt += '%7\n'

                def api(operation, *args, receipt=receipt, **kwargs):
                    return {'session.get': {'id': 'ses_source', 'location': {'directory': '/project'}},
                            'session.active': [], 'shell.create': {'id': 'receipt'},
                            'shell.output': {'output': receipt}, 'shell.remove': None}[operation]

                service.api.side_effect = api
                client = Mock(identity='socket-generation')
                client.get.return_value = dict(
                    pane_id='wE:pF' if changed == 'move' else 'wC:pD',
                    terminal_id='other' if changed == 'terminal' else 'terminal')
                after = dict(before, pid=999) if changed == 'process' else before
                with patch.object(OWNER, 'snapshot', side_effect=[before, after]), \
                     patch.object(OWNER, 'Service', return_value=service), \
                     patch.object(OWNER, 'HerdrClient', return_value=client):
                    if changed == 'none':
                        proof = OWNER.verify('opencode', 'ses_source', 'wA:pB', env)
                        self.assertEqual(proof['pane'], 'wC:pD')
                    else:
                        with self.assertRaises(ValueError):
                            OWNER.verify('opencode', 'ses_source', 'wA:pB', env)
                create = next(call for call in service.api.call_args_list if call.args[0] == 'shell.create')
                self.assertEqual(create.args[1]['command'],
                                 'printf "%s\\n" "$HERDR_SOCKET_PATH" "$HERDR_PANE_ID"')
                service.api.assert_any_call('shell.remove', id='receipt', **{'location[directory]': '/project'})

    def test_explicit_session_parser_preserves_prompt_values_and_rejects_other_modes(self):
        for args in [
            ['opencode', '--session', 'ses_example'],
            ['opencode', '--session=ses_example'],
            ['opencode', '-sses_example'],
            ['opencode', 'mini', '-s', 'ses_example', '--model', '-snot-a-session'],
            ['opencode', '--prompt', '--server', '-s', 'ses_example', '/project'],
        ]:
            self.assertEqual(OWNER.explicit_session(args), 'ses_example')
        for args in [
            ['opencode', '--session', 'ses_a', '--session', 'ses_b'],
            ['opencode', '--prompt', '--session', '/project'],
            ['opencode', '--', '--session', 'ses_example'],
            ['opencode', '--session'],
            ['opencode', '--session', 'bad/id'],
            ['opencode', '--session', 'ses_example', '--standalone'],
            ['opencode', '--session', 'ses_example', '--server=http://127.0.0.1:1'],
            ['opencode', '--session', 'ses_example', '--continue'],
            ['opencode', 'mini', '--session', 'ses_example', '--fork'],
            ['opencode', 'mcp', '--session', 'ses_example'],
            ['opencode', '--log-level', 'error', 'mcp', '--session', 'ses_example'],
            ['opencode', '--session', 'ses_example', '--model=provider/model'],
            ['opencode', '--session', 'ses_example', '--', '/one', '/two'],
            ['opencode', 'mini', '--session', 'ses_example', '/project'],
        ]:
            with self.subTest(args=args), self.assertRaises(ValueError):
                OWNER.explicit_session(args)

    def test_service_requires_private_local_discovery_before_any_invocation(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / 'opencode/service.json'
            path.parent.mkdir()
            env = {'HOME': temporary, 'XDG_STATE_HOME': temporary}
            valid = {'url': 'http://127.0.0.1:12345', 'pid': os.getpid(),
                     'id': 'private-test', 'password': 'ephemeral-local-test-password'}
            for url in ['http://example.com:12345', 'https://127.0.0.1:12345',
                        'http://user@127.0.0.1:12345', 'http://127.0.0.1:12345/path',
                        'http://127.0.0.1:12345?query', 'http://127.0.0.1:12345#fragment']:
                path.write_text(json.dumps({**valid, 'url': url}))
                path.chmod(0o600)
                with patch.object(OWNER.subprocess, 'run') as run, self.assertRaises(ValueError):
                    OWNER.Service('/usr/bin/true', env)
                run.assert_not_called()
            path.write_text(json.dumps(valid))
            path.chmod(0o644)
            with self.assertRaises(ValueError):
                OWNER.Service('/usr/bin/true', env)
            path.unlink()
            with patch.object(OWNER.subprocess, 'run') as run, self.assertRaises(FileNotFoundError):
                OWNER.Service('/usr/bin/true', env)
            run.assert_not_called()

    def test_api_targets_existing_service_and_keeps_password_out_of_arguments(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            path = root / 'opencode/service.json'
            path.parent.mkdir()
            data = {'url': 'http://127.0.0.1:12345', 'pid': os.getpid(),
                    'id': 'private-test', 'password': 'ephemeral-local-test-password'}
            path.write_text(json.dumps(data))
            path.chmod(0o600)
            fields = OWNER.procinfo.Stat(uid=os.getuid(), ppid=1, tty='0', tpgid=0, start='123')
            env = {'HOME': temporary, 'XDG_STATE_HOME': temporary}
            with patch.object(OWNER, 'process', return_value=fields), \
                    patch.object(OWNER.procinfo, 'argv', return_value=['opencode', 'serve', '--service']), \
                    patch.object(OWNER.procinfo, 'executable', return_value='/usr/bin/true'):
                service = OWNER.Service('/usr/bin/true', env)
                result = SimpleNamespace(returncode=0, stdout='{"data":{}}')
                with patch.object(OWNER.subprocess, 'run', return_value=result) as run:
                    self.assertEqual(service.api('session.active'), {})
                args = run.call_args.args[0]
                self.assertEqual(args[1:4], ['api', '--server', data['url']])
                self.assertNotIn(data['password'], repr(args))
                self.assertEqual(run.call_args.kwargs['env']['OPENCODE_PASSWORD'], data['password'])
                path.write_text(json.dumps({**data, 'id': 'changed-service'}))
                with patch.object(OWNER.subprocess, 'run') as run, self.assertRaises(ValueError):
                    service.api('session.active')
                run.assert_not_called()


if __name__ == '__main__':
    unittest.main()
