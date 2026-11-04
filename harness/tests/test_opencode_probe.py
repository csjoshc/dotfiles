import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from opencode_probe import assess, isolated_config, parse_jsonc


class OpenCodeProbeTests(unittest.TestCase):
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

    def test_jsonc_preserves_quoted_urls_and_removes_comments_and_trailing_commas(self):
        text = '{"url":"https://example.invalid/*literal*/",// note\n"mcp":{"a":{"enabled":true,},},}'
        self.assertEqual(parse_jsonc(text), {'url': 'https://example.invalid/*literal*/',
                                             'mcp': {'a': {'enabled': True}}})

    def test_inline_mcp_server_is_disabled_without_losing_its_definition(self):
        with tempfile.TemporaryDirectory() as tmp:
            content = '{"mcp":{"inline":{"type":"local","command":["example"]}}}'
            with mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": tmp, "OPENCODE_CONFIG_CONTENT": content}, clear=True):
                _, servers = isolated_config()
            self.assertEqual(servers['inline'], {'type': 'local', 'command': ['example'], 'enabled': False})
