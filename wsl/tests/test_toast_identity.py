"""Interop failures must not silently disable notification acceptance."""
import json
import subprocess
import unittest
from pathlib import Path
from unittest.mock import patch

from toast_identity import notification_identity


class ToastIdentity(unittest.TestCase):
    def test_failed_probe_is_an_error_instead_of_a_missing_prerequisite(self):
        for failure_at in (0, 1):
            with self.subTest(failure_at=failure_at):
                replies = [subprocess.CompletedProcess([], 0, json.dumps('C:/private/identity.lnk'), '')] * failure_at
                replies.append(subprocess.CompletedProcess([], 1, '', 'interop unavailable'))
                with patch('toast_identity.shutil.which', return_value='/installed/tool'), \
                        patch('toast_identity.subprocess.run', side_effect=replies):
                    with self.assertRaisesRegex(RuntimeError, 'interop unavailable'):
                        notification_identity()

    def test_each_probe_has_a_deadline(self):
        with patch('toast_identity.shutil.which', return_value='/installed/tool'), \
                patch('toast_identity.subprocess.run', side_effect=[
                    subprocess.CompletedProcess([], 0, json.dumps('C:/private/identity.lnk'), ''),
                    subprocess.CompletedProcess([], 0, '/private/identity.lnk\n', '')]) as run:
            notification_identity()
        self.assertEqual(len(run.call_args_list), 2)
        for call in run.call_args_list:
            self.assertGreater(call.kwargs['timeout'], 0)
            self.assertLessEqual(call.kwargs['timeout'], 10)

    def test_missing_binary_is_a_prerequisite_skip(self):
        with patch('toast_identity.shutil.which', return_value=None), \
                patch('toast_identity.subprocess.run') as run:
            self.assertIsNone(notification_identity())
        run.assert_not_called()

    def test_native_identity_does_not_require_linux_filesystem_visibility(self):
        with patch('toast_identity.shutil.which', return_value='/installed/tool'), \
                patch('toast_identity.subprocess.run', side_effect=[
                    subprocess.CompletedProcess([], 0, json.dumps('C:/private/identity.lnk'), ''),
                    subprocess.CompletedProcess([], 0, '/not-mounted/identity.lnk\n', '')]):
            self.assertEqual(notification_identity(), Path('/not-mounted/identity.lnk'))

    def test_missing_native_shortcut_is_a_prerequisite_skip(self):
        with patch('toast_identity.shutil.which', return_value='/installed/tool'), \
                patch('toast_identity.subprocess.run', return_value=
                      subprocess.CompletedProcess([], 0, 'null\n', '')) as run:
            self.assertIsNone(notification_identity())
        self.assertEqual(run.call_count, 1)


if __name__ == '__main__':
    unittest.main()
