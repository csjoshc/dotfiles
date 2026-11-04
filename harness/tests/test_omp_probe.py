import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from omp_probe import assess, copy_settings


class OmpProbeTests(unittest.TestCase):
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

    def test_shadow_copies_settings_but_not_credentials(self):
        with tempfile.TemporaryDirectory() as tmp:
            source, target = Path(tmp) / 'source.db', Path(tmp) / 'target.db'
            with sqlite3.connect(source) as db:
                db.execute('CREATE TABLE settings (key TEXT PRIMARY KEY, value TEXT NOT NULL, updated_at INTEGER NOT NULL)')
                db.execute('INSERT INTO settings VALUES (?, ?, ?)', ('extension.enabled', 'false', 1))
                db.execute('CREATE TABLE auth_credentials (secret TEXT)')
                db.execute('INSERT INTO auth_credentials VALUES (?)', ('private',))
            copy_settings(source, target)
            with sqlite3.connect(target) as db:
                self.assertEqual(db.execute('SELECT key, value FROM settings').fetchall(), [('extension.enabled', 'false')])
                self.assertIsNone(db.execute("SELECT name FROM sqlite_master WHERE name='auth_credentials'").fetchone())
