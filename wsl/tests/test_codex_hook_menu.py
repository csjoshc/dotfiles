"""A stale command-detail frame must never drive event-menu navigation."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, call, patch

import codex_hooks_live as support

DETAIL = '''PermissionRequest hooks
User config - ~/.codex/hooks.json
› [x]  1  Unnamed hook
Command private-vetted-hook
Trust     Trusted
'''
MENU = '''Hooks
Event                 Installed   Active      Review      Description
› PermissionRequest   1           1           0           When permission is requested
'''


class HookMenuReadiness(unittest.TestCase):
    def fixture(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        case = support.CodexHookFixture()
        case.settings = Path(scratch.name) / 'hooks.json'
        case.settings.write_text(json.dumps({'hooks': {'PermissionRequest': [
            {'hooks': [{'command': 'private-vetted-hook'}]}]}}))
        case.allowed_commands = {'private-vetted-hook'}
        case.master = -1
        case.pump = Mock()
        return case

    def test_detail_frame_is_ignored_before_reviewing_the_selected_event(self):
        case = self.fixture()
        case.tmux = Mock(side_effect=[DETAIL, MENU, DETAIL])
        with patch.object(support.os, 'write') as write:
            case.trust_hooks('%private')
        self.assertEqual(write.call_args_list, [call(-1, b'\r'), call(-1, b'\x1b')])
        self.assertEqual(case.tmux.call_count, 3)

    def test_stuck_detail_frame_times_out_without_sending_any_key(self):
        case = self.fixture()
        case.tmux = Mock(return_value=DETAIL)
        with patch.object(support.os, 'write') as write, \
                patch.object(support.time, 'monotonic', side_effect=[0, 0, 4]):
            with self.assertRaisesRegex(AssertionError, 'event list not ready'):
                case.trust_hooks('%private')
        write.assert_not_called()


if __name__ == '__main__':
    unittest.main()
