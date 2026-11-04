import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from codex_probe import assess


class CodexProbeTests(unittest.TestCase):
    def test_requires_control_and_both_hook_denials(self):
        good = ['Process exited with code 0\nOutput:\ndt-probe-control', 'Command blocked by PreToolUse hook: BLOCKED [merge-gate]',
                'Command blocked by PreToolUse hook: BLOCKED by CC Safety Net']
        self.assertEqual(assess(good), [])
        self.assertEqual(assess(['sandbox failure', *good[1:]]), ['allowed shell command did not run'])
        self.assertEqual(assess([good[0], 'sandbox denied', good[2]]), ['merge gate did not deny'])
        self.assertEqual(assess([*good[:2], 'fatal: read-only file system']), ['cc-safety-net did not deny'])
