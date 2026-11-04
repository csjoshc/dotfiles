import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from opencode_probe import assess


class TestOpenCodeProbe(unittest.TestCase):
    def test_requires_completed_control_and_distinct_plugin_denials(self):
        results = {
            'call_probe_0': {'status': 'completed', 'output': 'dt-probe-control'},
            'call_probe_1': {'status': 'error', 'error': 'BLOCKED [merge-gate]'},
            'call_probe_2': {'status': 'error', 'error': 'BLOCKED by CC Safety Net'},
        }
        self.assertEqual(assess(results), [])
        self.assertIn('merge gate did not deny', assess({**results, 'call_probe_1': {'status': 'error', 'error': 'sandbox'}}))
        self.assertIn('cc-safety-net did not deny', assess({**results, 'call_probe_2': {'status': 'completed', 'output': 'BLOCKED by CC Safety Net'}}))
        self.assertIn('allowed shell command did not run', assess({}))
