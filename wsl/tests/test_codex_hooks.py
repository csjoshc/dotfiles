"""Codex hook increments preserve settings and require proven local ownership."""
import copy
import importlib.util
import json
import os
import shlex
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]


def load(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / 'wsl' / (name + '.py'))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class CodexHookMergeTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix='bootstrap Codex hook merge ')
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.settings = self.root / 'hooks.json'
        self.callback = self.root / 'helper with spaces.py'
        self.callback.touch()
        self.module = load('codex_hooks')

    def test_exact_backup_modes_personal_entries_and_idempotence(self):
        original = {'description': 'personal', 'hooks': {'UserPromptSubmit': [
            {'hooks': [{'type': 'command', 'command': 'personal-command'}]}],
            'Stop': [{'hooks': [{'type': 'command', 'command': 'personal-stop'}]}]}}
        self.settings.write_text(json.dumps(original, indent=4) + '\n')
        self.settings.chmod(0o640)
        before = self.settings.read_bytes()
        self.module.install(self.settings, self.callback, 'test', dry=True)
        self.assertEqual(self.settings.read_bytes(), before)
        self.assertEqual(list(self.root.glob('*.pre-bootstrap.*')), [])
        self.module.install(self.settings, self.callback, 'test')
        expected = copy.deepcopy(original)
        expected['hooks']['UserPromptSubmit'].append({'hooks': [{'type': 'command',
            'command': 'python3 ' + shlex.quote(str(self.callback)), 'timeout': 5}]})
        expected['hooks']['Interrupt'] = [{'hooks': [{'type': 'command',
            'command': 'python3 ' + shlex.quote(str(self.callback)), 'timeout': 3}]}]
        expected['hooks']['Stop'].append({'hooks': [{'type': 'command',
            'command': 'python3 ' + shlex.quote(str(self.callback)), 'timeout': 5}]})
        expected['hooks']['PermissionRequest'] = [{'hooks': [{'type': 'command',
            'command': 'python3 ' + shlex.quote(str(self.callback)), 'timeout': 5}]}]
        self.assertEqual(json.loads(self.settings.read_text()), expected)
        self.assertEqual(self.settings.stat().st_mode & 0o777, 0o640)
        backup = self.root / 'hooks.json.pre-bootstrap.test'
        self.assertEqual(backup.read_bytes(), before)
        self.assertEqual(backup.stat().st_mode & 0o777, 0o600)
        after = self.settings.read_bytes()
        self.module.install(self.settings, self.callback, 'again')
        self.assertEqual(self.settings.read_bytes(), after)
        self.assertFalse((self.root / 'hooks.json.pre-bootstrap.again').exists())

    def test_one_requested_event_never_adds_another_managed_event(self):
        for event in ('UserPromptSubmit', 'Interrupt', 'Stop', 'PermissionRequest'):
            with self.subTest(event=event):
                settings = self.root / (event + '.json')
                self.module.install(settings, self.callback, 'test', events=(event,))
                self.assertEqual(set(json.loads(settings.read_text())['hooks']), {event})

    def test_new_file_is_private_and_existing_inline_source_is_preserved(self):
        config = self.root / 'config.toml'
        config.write_text('[hooks]\nStop = []\n')
        before = config.read_bytes()
        self.module.install(self.settings, self.callback, 'test')
        self.assertFalse(self.settings.exists())
        self.assertEqual(config.read_bytes(), before)
        config.write_text('model = "keep"\n')
        self.module.install(self.settings, self.callback, 'test')
        self.assertEqual(self.settings.stat().st_mode & 0o777, 0o600)
        self.assertEqual(config.read_text(), 'model = "keep"\n')

    def test_invalid_json_or_symlink_is_preserved(self):
        self.settings.write_text('invalid')
        with self.assertRaises(ValueError):
            self.module.install(self.settings, self.callback, 'test')
        self.assertEqual(self.settings.read_text(), 'invalid')
        self.settings.unlink()
        foreign = self.root / 'foreign.json'
        foreign.write_text('{}')
        self.settings.symlink_to(foreign)
        with self.assertRaises(ValueError):
            self.module.install(self.settings, self.callback, 'test')
        self.assertEqual(foreign.read_text(), '{}')

    def test_concurrent_source_change_is_never_replaced(self):
        self.settings.write_text('{}\n')
        before = self.settings.read_bytes()
        create = self.module.tempfile.mkstemp

        def concurrent_writer(*args, **kwargs):
            result = create(*args, **kwargs)
            self.settings.write_text('{"description":"concurrent writer"}\n')
            return result

        with patch.object(self.module.tempfile, 'mkstemp', side_effect=concurrent_writer), \
                self.assertRaisesRegex(ValueError, 'changed during merge'):
            self.module.install(self.settings, self.callback, 'test')
        self.assertEqual(json.loads(self.settings.read_text()), {'description': 'concurrent writer'})
        self.assertEqual((self.root / 'hooks.json.pre-bootstrap.test').read_bytes(), before)
        self.assertEqual(list(self.root.glob('.codex-hooks-*')), [])


class CodexHookOwnerTests(unittest.TestCase):
    event = {'hook_event_name': 'UserPromptSubmit',
             'session_id': '00000000-0000-4000-8000-000000000001',
             'turn_id': '00000000-0000-4000-8000-000000000002'}
    env = {'TMUX': '/private/socket,9,0', 'TMUX_PANE': '%2'}

    def setUp(self):
        self.module = load('codex_notify')

    def test_mode_parser_never_treats_a_prompt_or_option_value_as_local_mode(self):
        for argv in (['codex'], ['codex', '--', '--no-daemon'],
                     ['codex', '--model', '--no-daemon'],
                     ['codex', 'resume', '--no-daemon'], ['other', '--no-daemon'],
                     ['codex', '--no-daemon', 'app-server'],
                     ['codex', '--no-daemon', 'exec'], ['codex', '--no-daemon', 'agents']):
            self.assertFalse(self.module.local_mode(argv), argv)
        for argv in (['codex', '--no-daemon'],
                     ['codex', '--model', 'test', '--no-daemon', 'resume', 'session'],
                     ['codex', '--no-daemon', 'private fresh prompt']):
            self.assertTrue(self.module.local_mode(argv), argv)

    def test_invalid_event_or_missing_target_is_silent(self):
        with patch.object(self.module, 'snapshot') as snapshot:
            for event, env in (({}, self.env), (dict(self.event, hook_event_name='Stop'), self.env),
                               (dict(self.event, session_id='not-an-id'), self.env), (self.event, {})):
                self.module.publish(event, env)
            snapshot.assert_not_called()

    def test_stale_target_is_silent_or_explicit_json_noop_for_stop(self):
        with tempfile.TemporaryDirectory(prefix='bootstrap stale Codex target ') as scratch:
            env = dict(os.environ, TMUX=str(Path(scratch) / 'missing.sock') + ',999999999,0',
                       TMUX_PANE='%0')
            for event, expected in ((self.event, ''),
                    (dict(self.event, hook_event_name='Stop', last_assistant_message='private answer'), '{}\n')):
                result = subprocess.run([sys.executable, str(ROOT / 'wsl/codex_notify.py')],
                    input=json.dumps(event), env=env, capture_output=True, text=True, timeout=5)
                self.assertEqual(result.returncode, 0)
                self.assertEqual(result.stdout, expected)
                self.assertEqual(result.stderr, '')

    def test_stop_without_a_visible_answer_never_publishes_success(self):
        with patch.object(self.module, 'snapshot') as snapshot:
            for answer in (None, '', '   ', 42):
                self.module.publish(dict(self.event, hook_event_name='Stop', last_assistant_message=answer), self.env)
            snapshot.assert_not_called()

    def test_only_stable_ancestor_owned_local_foreground_can_publish(self):
        owner = {'pid': 30, 'start': '300', 'argv': ['codex', '--no-daemon'], 'tty': '5'}
        fields = [''] * 20
        fields[1], fields[19] = '30', '100'
        parent = list(fields)
        parent[1], parent[19] = '1', '300'
        with patch.object(self.module, 'snapshot', return_value=owner), \
                patch.object(self.module.os, 'getpid', return_value=100), \
                patch.object(self.module, 'process', side_effect=[(None, fields), (None, parent)]), \
                patch.object(self.module.subprocess, 'run') as run:
            self.module.publish(self.event, self.env)
            run.assert_called_once()
            self.assertEqual(run.call_args.args[0], ['bash', str(ROOT / 'wsl/notify.sh'), 'processing'])
            self.assertEqual(run.call_args.kwargs['env'], self.env)
        with patch.object(self.module, 'snapshot', return_value=owner), \
                patch.object(self.module.os, 'getpid', return_value=100), \
                patch.object(self.module, 'process', side_effect=[(None, fields), (None, parent)]), \
                patch.object(self.module.subprocess, 'run') as run:
            self.module.publish(dict(self.event, hook_event_name='Interrupt'), self.env)
            run.assert_called_once()
            self.assertEqual(run.call_args.args[0][-1], 'clear')
        with patch.object(self.module, 'snapshot', return_value=owner), \
                patch.object(self.module.os, 'getpid', return_value=100), \
                patch.object(self.module, 'process', side_effect=[(None, fields), (None, parent)]), \
                patch.object(self.module.subprocess, 'run') as run:
            self.module.publish(dict(self.event, hook_event_name='Stop', last_assistant_message='private answer'), self.env)
            run.assert_called_once()
            self.assertEqual(run.call_args.args[0][-1], 'done')
        with patch.object(self.module, 'snapshot', return_value=owner), \
                patch.object(self.module.os, 'getpid', return_value=100), \
                patch.object(self.module, 'process', side_effect=[(None, fields), (None, parent)]), \
                patch.object(self.module.subprocess, 'run') as run:
            self.module.publish(dict(self.event, hook_event_name='PermissionRequest'), self.env)
            run.assert_called_once()
            self.assertEqual(run.call_args.args[0][-1], 'waiting')
        with patch.object(self.module, 'snapshot', return_value=dict(owner, argv=['codex'])), \
                patch.object(self.module.subprocess, 'run') as run:
            self.module.publish(self.event, self.env)
            run.assert_not_called()
        with patch.object(self.module, 'snapshot', side_effect=[owner, dict(owner, start='301')]), \
                patch.object(self.module.os, 'getpid', return_value=100), \
                patch.object(self.module, 'process', side_effect=[(None, fields), (None, parent)]), \
                patch.object(self.module.subprocess, 'run') as run:
            self.module.publish(self.event, self.env)
            run.assert_not_called()
        with patch.object(self.module, 'snapshot', return_value=owner), \
                patch.object(self.module.os, 'getpid', return_value=100), \
                patch.object(self.module, 'process', return_value=(None, parent)), \
                patch.object(self.module.subprocess, 'run') as run:
            self.module.publish(self.event, self.env)
            run.assert_not_called()


if __name__ == '__main__':
    unittest.main()
