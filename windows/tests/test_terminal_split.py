"""Safety checks for the human Windows Terminal split receipt."""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import terminal_split_live as split


class SplitReceiptTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.path = Path(self.directory.name) / 'receipt.json'
        self.original = {'WT_SESSION': 'source', 'WT_PROFILE_ID': 'profile', 'tty': '/dev/pts/1'}
        self.path.write_text(json.dumps({'status': 'pending', 'original': self.original}))

    def run_probe(self, current):
        with patch.object(split, 'pane', return_value=current), \
             patch.object(sys, 'argv', ['terminal_split_live.py', '--probe', str(self.path)]), \
             patch('builtins.input', return_value='yes'):
            return split.main()

    def test_rejects_original_pane_and_keeps_receipt_pending(self):
        for current in (self.original,
                        dict(self.original, WT_SESSION='child'),
                        dict(self.original, tty='/dev/pts/2')):
            with self.subTest(current=current), self.assertRaisesRegex(SystemExit, 'new pane'):
                self.run_probe(current)
            self.assertEqual(json.loads(self.path.read_text())['status'], 'pending')

    def test_rejects_different_profile_and_keeps_receipt_pending(self):
        with self.assertRaisesRegex(SystemExit, 'different profile'):
            self.run_probe({'WT_SESSION': 'child', 'WT_PROFILE_ID': 'other', 'tty': '/dev/pts/2'})
        self.assertEqual(json.loads(self.path.read_text())['status'], 'pending')

    def test_rejects_unconfirmed_layout(self):
        child = {'WT_SESSION': 'child', 'WT_PROFILE_ID': 'profile', 'tty': '/dev/pts/2'}
        with patch.object(split, 'pane', return_value=child), \
             patch.object(sys, 'argv', ['terminal_split_live.py', '--probe', str(self.path)]), \
             patch('builtins.input', return_value='no'):
            self.assertEqual(split.main(), 1)
        self.assertEqual(json.loads(self.path.read_text())['status'], 'fail')

    def test_records_distinct_pane_after_operator_confirmation(self):
        child = {'WT_SESSION': 'child', 'WT_PROFILE_ID': 'profile', 'tty': '/dev/pts/2'}
        self.assertEqual(self.run_probe(child), 0)
        receipt = json.loads(self.path.read_text())
        self.assertEqual(receipt['status'], 'pass')
        self.assertEqual(receipt['new_pane'], child)
        self.assertTrue(receipt['operator_confirmed'])


if __name__ == '__main__':
    unittest.main()
