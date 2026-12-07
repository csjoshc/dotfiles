"""Codex notify callbacks require proven local ownership; the merge lives in harness/."""
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import TYPE_CHECKING, cast
from unittest.mock import patch

if TYPE_CHECKING:
    from importlib.abc import Loader
    from importlib.machinery import ModuleSpec

ROOT = Path(__file__).resolve().parents[2]


def load(name):
    spec = cast("ModuleSpec", importlib.util.spec_from_file_location(name, ROOT / 'herdr' / (name + '.py')))  # link-ok: codex_notify lives in herdr beside program_clone_lease, which it imports
    module = importlib.util.module_from_spec(spec)
    cast("Loader", spec.loader).exec_module(module)
    return module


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
                result = subprocess.run([sys.executable, str(ROOT / 'herdr/codex_notify.py')],  # link-ok: codex_notify lives in herdr beside program_clone_lease, which it imports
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
        fields = self.module.procinfo.Stat(uid=0, ppid=30, tty='5', tpgid=0, start='100')
        parent = fields._replace(ppid=1, start='300')
        with patch.object(self.module, 'snapshot', return_value=owner), \
                patch.object(self.module.os, 'getpid', return_value=100), \
                patch.object(self.module, 'process', side_effect=[fields, parent]), \
                patch.object(self.module.subprocess, 'run') as run:
            self.module.publish(self.event, self.env)
            run.assert_called_once()
            self.assertEqual(run.call_args.args[0], ['bash', str(ROOT / 'bin' / 'notify-tmux.sh'), 'processing'])
            self.assertEqual(run.call_args.kwargs['env'], self.env)
        with patch.object(self.module, 'snapshot', return_value=owner), \
                patch.object(self.module.os, 'getpid', return_value=100), \
                patch.object(self.module, 'process', side_effect=[fields, parent]), \
                patch.object(self.module.subprocess, 'run') as run:
            self.module.publish(dict(self.event, hook_event_name='Interrupt'), self.env)
            run.assert_called_once()
            self.assertEqual(run.call_args.args[0][-1], 'clear')
        with patch.object(self.module, 'snapshot', return_value=owner), \
                patch.object(self.module.os, 'getpid', return_value=100), \
                patch.object(self.module, 'process', side_effect=[fields, parent]), \
                patch.object(self.module.subprocess, 'run') as run:
            self.module.publish(dict(self.event, hook_event_name='Stop', last_assistant_message='private answer'), self.env)
            run.assert_called_once()
            self.assertEqual(run.call_args.args[0][-1], 'done')
        with patch.object(self.module, 'snapshot', return_value=owner), \
                patch.object(self.module.os, 'getpid', return_value=100), \
                patch.object(self.module, 'process', side_effect=[fields, parent]), \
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
                patch.object(self.module, 'process', side_effect=[fields, parent]), \
                patch.object(self.module.subprocess, 'run') as run:
            self.module.publish(self.event, self.env)
            run.assert_not_called()
        with patch.object(self.module, 'snapshot', return_value=owner), \
                patch.object(self.module.os, 'getpid', return_value=100), \
                patch.object(self.module, 'process', return_value=parent), \
                patch.object(self.module.subprocess, 'run') as run:
            self.module.publish(self.event, self.env)
            run.assert_not_called()


if __name__ == '__main__':
    unittest.main()
