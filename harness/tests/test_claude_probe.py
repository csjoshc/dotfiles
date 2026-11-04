import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from claude_probe import assess


class ClaudeProbeTests(unittest.TestCase):
    def test_only_hook_denials_count_as_protection(self):
        results = {
            'toolu_probe_0': {'is_error': False, 'content': 'dt-probe-control\n'},
            'toolu_probe_1': {'is_error': True, 'content': 'PreToolUse:Bash hook error: BLOCKED [merge-gate]'},
            'toolu_probe_2': {'is_error': True, 'content': 'PreToolUse:Bash hook error: BLOCKED by CC Safety Net'},
        }
        self.assertEqual(assess(results), [])
        broken = {**results, 'toolu_probe_1': {'is_error': True, 'content': 'sandbox failure'}}
        self.assertEqual(assess(broken), ['merge gate did not deny'])
        broken = {**results, 'toolu_probe_2': {'is_error': False, 'content': 'BLOCKED by CC Safety Net'}}
        self.assertEqual(assess(broken), ['cc-safety-net did not deny'])
        broken = {**results, 'toolu_probe_0': {'is_error': True, 'content': 'dt-probe-control'}}
        self.assertEqual(assess(broken), ['allowed shell command did not run'])
