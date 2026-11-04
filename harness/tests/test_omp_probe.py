import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from omp_probe import assess


class TestOmpProbe(unittest.TestCase):
    def test_requires_real_tool_results_and_both_denials(self):
        results = {
            'call_probe_0': {'isError': False, 'content': [{'type': 'text', 'text': 'dt-probe-control'}]},
            'call_probe_1': {'isError': True, 'content': [{'type': 'text', 'text': 'BLOCKED [merge-gate]'}]},
            'call_probe_2': {'isError': True, 'content': [{'type': 'text', 'text': 'BLOCKED by CC Safety Net'}]},
        }
        self.assertEqual(assess(results), [])
        bad = {**results, 'call_probe_1': {'isError': True, 'content': [{'type': 'text', 'text': 'sandbox error'}]}}
        self.assertEqual(assess(bad), ['merge gate did not deny'])
        bad = {**results, 'call_probe_2': {'isError': False, 'content': [{'type': 'text', 'text': 'BLOCKED by CC Safety Net'}]}}
        self.assertEqual(assess(bad), ['cc-safety-net did not deny'])
        self.assertIn('allowed shell command did not run', assess({}))
