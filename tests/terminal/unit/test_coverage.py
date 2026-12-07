"""Validate supported desktop adapters and fresh acceptance evidence."""
import hashlib
import importlib.util
import json
import runpy
import sys
import tempfile
import unittest
from contextlib import redirect_stderr
from io import StringIO
from pathlib import Path
from typing import Any
from unittest.mock import patch

try:
    import pytest
except ImportError:  # the unittest discover command in tests/terminal/README.md runs this module
    pytest = None

pure = pytest.mark.pure if pytest else (lambda cls: cls)

SPEC = importlib.util.spec_from_file_location('terminal_acceptance', Path(__file__).resolve().parents[1] / 'coverage.py')
assert SPEC is not None and SPEC.loader is not None
coverage = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(coverage)


@pure
class CoverageTests(unittest.TestCase):
    def test_desktop_suite_matrix_accepts_only_the_wezterm_frontend(self):
        from catalog import suite_matrix

        self.assertEqual(suite_matrix('WezTerm', 'Appearance'),
                         [dict(frontend='WezTerm', suite='Appearance')])
        self.assertEqual(suite_matrix('WezTerm', 'All'),
                         [dict(frontend='WezTerm', suite=suite) for suite in ('Native', 'Macros', 'Appearance')])
        for frontend in ('Terminal', 'Both'):
            with self.subTest(frontend=frontend), self.assertRaisesRegex(ValueError, 'Unknown frontend'):
                suite_matrix(frontend, 'Native')
        with self.assertRaisesRegex(ValueError, 'Unknown frontend'):
            coverage.required_sources('Terminal', 'Native')
        catalog = Path(__file__).resolve().parents[1] / 'catalog.py'
        argv = [str(catalog), '--matrix', '--frontend', 'Terminal', '--suite', 'Native']
        error_output = StringIO()
        with (patch.object(sys, 'argv', argv), redirect_stderr(error_output),
              self.assertRaises(SystemExit) as invalid):
            runpy.run_path(str(catalog), run_name='__main__')
        self.assertEqual(invalid.exception.code, 2)
        self.assertIn("invalid choice: 'Terminal'", error_output.getvalue())


@pure
class EvidenceGateTests(unittest.TestCase):
    def setUp(self):
        # These tests exercise aggregation; PNG decoding has its own image boundary.
        self.capture = patch('assertions.review.screenshot_visible',
                             side_effect=lambda path: path.is_file() and path.read_bytes() == b'visible')
        self.capture.start()
        self.addCleanup(self.capture.stop)

    def test_required_manifest_covers_production_and_rejects_unknown_dimensions(self):
        sources = coverage.required_sources('WezTerm', 'Macros')
        self.assertIn('wezterm/wezterm.lua', sources)
        self.assertIn('herdr/clone.sh', sources)
        self.assertIn('bin/notify-tmux.sh', sources)
        self.assertIn('wsl/inline-image.py', sources)
        self.assertIn('tests/terminal/suites.py', sources)
        native = coverage.required_sources('WezTerm', 'Native')
        self.assertIn('herdr/open-image.py', native)  # link-ok: the open-* helpers live with quick-select in herdr/
        self.assertIn('wezterm/wsl_bridge.py', native)
        self.assertIn('herdr/open-file.py', native)  # link-ok: the open-* helpers live with quick-select in herdr/
        self.assertIn('wezterm/lib/look.lua', coverage.required_sources('WezTerm', 'Appearance'))
        self.assertTrue(all((coverage.ROOT / name).is_file() for name in sources))
        with self.assertRaises(ValueError):
            coverage.required_sources('Unknown', 'Native')

    def test_matrix_needs_explicit_whole_runs(self):
        self.assertTrue(coverage.acceptance_errors([], coverage.ROOT))
        self.assertEqual(coverage.MATRIX, {('WezTerm', suite) for suite in ('Native', 'Macros', 'Appearance')})

    def test_fresh_review_requires_all_three_image_frames(self):

        from assertions.review import review_report
        report = dict(frontend='WezTerm', suite='Macros', nonce='test', profile='p',
                      cases=[dict(id='macro-image-redraw', evidence=dict(image=dict(returncode=0), same_worker=True),
                                  screenshot='macro-image-redraw.png')])
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            names = ('macro-image-before.png', 'macro-image-zoomed.png', 'macro-image-redraw.png')
            for name in names:
                (directory / name).write_bytes(b'visible')
            with patch('assertions.review.check_image_pixels',
                       side_effect=lambda path: path.is_file() and path.read_bytes() == b'visible') as pixels:
                summary = review_report(report, directory)
                self.assertEqual(next(row for row in summary['results'] if row['id'] == 'macro-image-redraw')['status'], 'pass')
                self.assertEqual([call.args[0].name for call in pixels.call_args_list], list(names))
                (directory / 'macro-image-redraw.png').write_bytes(b'blank')
                summary = review_report(report, directory)
                self.assertEqual(next(row for row in summary['results'] if row['id'] == 'macro-image-redraw')['status'], 'fail')
                (directory / 'macro-image-zoomed.png').unlink()
                (directory / 'macro-image-redraw.png').write_bytes(b'visible')
                self.assertEqual(next(row for row in review_report(report, directory)['results']
                                      if row['id'] == 'macro-image-redraw')['status'], 'fail')

    def test_background_status_review_requires_each_captured_focus_state(self):

        from assertions import review

        receipt = dict(nonce='test', label='moved', profile='profile', pane_session='12',
                       tty='/dev/pts/1', pid=12, cwd='/home/test',
                       agent_status=dict(state='waiting', returncode=0),
                       notification_route={'WEZTERM_PANE': '12', 'WEZTERM_AGENT_STATUS_DIR': '/tmp/status'})
        clear = dict(receipt, agent_status=dict(state='clear', returncode=0))
        rectangle = dict(x=0, y=0, w=100, h=100)
        evidence: dict[str, Any] = dict(receipt=receipt, clear_receipt=clear, target_tab='10',
                        foreground_tab='11', focused_tab='10', status_visible=True,
                        cleared_after_focus=True, cleared_after_signal=True,
                        background_window=rectangle, focused_window=rectangle, clear_window=rectangle,
                        background_capture=rectangle, focused_capture=rectangle, clear_capture=rectangle,
                        screenshots=['agent-waiting-focused.png', 'agent-waiting-cleared.png'])
        report = dict(frontend='WezTerm', suite='Native', nonce='test', profile='profile',
                      performance=dict(operation='ctrl-c', samples_ms=[10, 20, 30, 40, 50]),
                      cases=[dict(id='agent-waiting', evidence=evidence, screenshot='agent-waiting.png')])
        # Only the background capture carries the waiting tab color.
        tab_color = patch('assertions.review.screenshot_color_in_tab_strip',
                          side_effect=lambda path, window, capture: path.name == 'agent-waiting.png')
        with tempfile.TemporaryDirectory() as temp, patch.dict(review.SUITES, {'Native': ('agent-waiting',)}, clear=True), \
                patch('assertions.review.screenshot_visible', side_effect=lambda path: path.is_file()), tab_color:
            directory = Path(temp)
            for name in ('agent-waiting.png', *evidence['screenshots']):
                (directory / name).write_bytes(b'visible')
            self.assertTrue(review.review_report(report, directory)['complete'])
            (directory / 'agent-waiting-cleared.png').unlink()
            self.assertFalse(review.review_report(report, directory)['complete'])

    def make_reports(self, directory):
        """Small real receipt cases isolate run selection from scenario implementation."""
        root = directory / 'repo'
        root.mkdir()
        reports = []
        source_digests: dict[str, str] = {}
        for frontend, suite in sorted(coverage.MATRIX):
            run = directory / (frontend + suite)
            run.mkdir()
            hashes = {}
            for name in coverage.required_sources(frontend, suite):
                if name not in source_digests:
                    path = root / name
                    path.parent.mkdir(parents=True, exist_ok=True)
                    data = ('fixture production source: ' + name).encode()
                    path.write_bytes(data)
                    source_digests[name] = hashlib.sha256(data).hexdigest()
                hashes[name] = source_digests[name]
            (run / 'case.png').write_bytes(b'visible')
            settings = {'wezterm-config': 'a' * 64, 'wezterm-local': 'absent'}
            case, evidence = {
                'Native': ('ctrl-c', dict(hex='03')),
                'Macros': ('shell-delete-line', dict(actual='')),
                'Appearance': ('font-fallback', dict(
                    requested_family='JetBrains Mono', text='Ag\u03b1\u2713\u26a0\uf0fc',
                    resolved=[dict(char=char, glyph=index + 1,
                                  family='Symbols Nerd Font Mono' if index == 5 else 'JetBrains Mono')
                              for index, char in enumerate('Ag\u03b1\u2713\u26a0\uf0fc')],
                    rendered_text='Ag\u03b1\u2713\u26a0\uf0fc', config_hash='a' * 64))
            }[suite]
            report = dict(schema=3, commit='1' * 40, frontend=frontend, suite=suite, nonce=run.name,
                          profile='font-fallback' if suite == 'Appearance' else 'profile',
                          started_at='2026-10-26T12:00:00Z', completed_at='2026-10-26T12:01:00Z',
                          source_hashes=hashes, source_hashes_end=hashes.copy(), settings_hashes=settings,
                          settings_hashes_end=settings.copy(), clipboard_restored=True,
                          performance=dict(operation='ctrl-c', samples_ms=[10,20,30,40,50]),
                          cases=[dict(id=case, evidence=evidence, screenshot='case.png')])
            (run / 'report.json').write_text(json.dumps(report), encoding='utf-8')
            (run / 'review.json').write_text('{"complete":true}', encoding='utf-8')
            reports.append(run)
        return root, reports

    def test_missing_or_invalid_tested_commit_is_rejected(self):
        with tempfile.TemporaryDirectory() as temp:
            root, runs = self.make_reports(Path(temp))
            report = json.loads((runs[0] / 'report.json').read_text(encoding='utf-8'))
            self.assertEqual(coverage.provenance_errors(report, root), [])
            for commit in (None, '', 'HEAD', 'a' * 39, 'g' * 40):
                with self.subTest(commit=commit):
                    report['commit'] = commit
                    self.assertIn('Missing or invalid tested commit', coverage.provenance_errors(report, root))

    def test_explicit_matrix_uses_current_evidence_and_rejects_cherry_picking(self):
        with tempfile.TemporaryDirectory() as temp:
            root, runs = self.make_reports(Path(temp))
            with patch.dict(coverage.SUITES, {'Native': ('ctrl-c',), 'Macros': ('shell-delete-line',),
                                               'Appearance': ('font-fallback',)}, clear=True):
                self.assertEqual(coverage.acceptance_errors(runs, root), [])
                self.assertTrue(coverage.acceptance_errors(runs[:-1], root))
                self.assertEqual(coverage.acceptance_errors(runs[:1], root, require_matrix=False), [])
                captured = json.loads((runs[0] / 'report.json').read_text(encoding='utf-8'))
                source = root / next(iter(captured['source_hashes']))
                original = source.read_bytes()
                source.write_text('changed between child runs', encoding='utf-8')
                selected_errors = coverage.acceptance_errors(runs, root, require_matrix=False)
                self.assertTrue(any('source changed' in error for error in selected_errors))
                source.write_bytes(original)
                self.assertTrue(coverage.acceptance_errors(runs + [runs[0]], root))
                path = runs[0] / 'report.json'
                report = json.loads(path.read_text(encoding='utf-8'))
                report['cases'] = []
                path.write_text(json.dumps(report), encoding='utf-8')
                self.assertTrue(coverage.acceptance_errors(runs, root))
                self.assertEqual((runs[0] / 'review.json').read_text(), '{"complete":true}')

    def test_current_provenance_rejects_schema2_missing_changed_and_escaped_sources(self):
        import copy
        with tempfile.TemporaryDirectory() as temp:
            root, runs = self.make_reports(Path(temp))
            report = json.loads((runs[0] / 'report.json').read_text(encoding='utf-8'))
            self.assertEqual(coverage.provenance_errors(report, root), [])
            for field, value in (('schema', 2), ('source_hashes', {}), ('source_hashes_end', {}),
                                 ('settings_hashes_end', {}), ('completed_at', None),
                                 ('settings_hashes', {'C:/arbitrary/user/file': 'a' * 64})):
                with self.subTest(field=field):
                    self.assertTrue(coverage.provenance_errors(dict(report, **{field: value}), root))
            terminal = {'terminal-stable': 'a' * 64}
            self.assertTrue(coverage.provenance_errors(
                dict(report, settings_hashes=terminal, settings_hashes_end=terminal), root))
            tampered = copy.deepcopy(report)
            tampered['source_hashes']['../escaped.py'] = 'a' * 64
            self.assertTrue(coverage.provenance_errors(tampered, root))
            name = next(iter(report['source_hashes']))
            (root / name).write_text('changed after capture', encoding='utf-8')
            self.assertTrue(coverage.provenance_errors(report, root))
            (root / name).unlink()
            self.assertTrue(coverage.provenance_errors(report, root))

    def test_missing_blank_artifacts_bad_performance_and_restore_errors_fail_closed(self):

        with tempfile.TemporaryDirectory() as temp:
            root, runs = self.make_reports(Path(temp))
            run = next(run for run in runs if run.name == 'WezTermNative')
            report = json.loads((run / 'report.json').read_text(encoding='utf-8'))
            with patch.dict(coverage.SUITES, {'Native': ('ctrl-c',), 'Macros': ('shell-delete-line',),
                                               'Appearance': ('font-fallback',)}, clear=True):
                self.assertTrue(coverage.review_report(report, run)['complete'])
                for field, value in (('driver_error', 'aborted'), ('clipboard_restore_error', 'failed'),
                                     ('settings_restore_error', 'changed'), ('clipboard_restored', False),
                                     ('performance', dict(operation='ctrl-c', samples_ms=[1001] * 5))):
                    with self.subTest(field=field):
                        self.assertFalse(coverage.review_report(dict(report, **{field: value}), run)['complete'])
                macro_run = next(candidate for candidate in runs if candidate.name == 'WezTermMacros')
                macro_report = json.loads((macro_run / 'report.json').read_text(encoding='utf-8'))
                macro_report['performance'] = dict(operation='ctrl-c', samples_ms=[1001] * 5)
                self.assertFalse(coverage.review_report(macro_report, macro_run)['complete'])
                (run / 'case.png').write_bytes(b'blank')
                self.assertFalse(coverage.review_report(report, run)['complete'])
                (run / 'case.png').unlink()
                self.assertFalse(coverage.review_report(report, run)['complete'])

    def test_catalog_keeps_registered_cases_and_rejects_malformed_members(self):
        self.assertEqual({suite: len(cases) for suite, cases in coverage.SUITES.items()},
                         {'Native':44, 'Macros':23, 'Appearance':1})
        self.assertEqual(coverage.catalog_errors(), [])
        with patch.dict(coverage.SUITES, {'Native': ('ctrl-c', 'ctrl-c', 'planned/future')}):
            self.assertTrue(coverage.catalog_errors())

    def test_optional_overlay_presence_and_hash_are_required(self):
        with tempfile.TemporaryDirectory() as temp:
            root, runs = self.make_reports(Path(temp))
            run = next(run for run in runs if run.name == 'WezTermNative')
            report = json.loads((run / 'report.json').read_text(encoding='utf-8'))
            self.assertEqual(coverage.provenance_errors(report, root), [])
            overlay = root / 'wezterm/local.lua'
            overlay.write_text('-- added after capture', encoding='utf-8')
            self.assertTrue(coverage.provenance_errors(report, root))
            digest = hashlib.sha256(overlay.read_bytes()).hexdigest()
            report['settings_hashes']['wezterm-local'] = digest
            report['settings_hashes_end']['wezterm-local'] = digest
            self.assertEqual(coverage.provenance_errors(report, root), [])
            overlay.unlink()
            report['settings_hashes']['wezterm-local'] = 'absent'
            report['settings_hashes_end']['wezterm-local'] = 'b' * 64
            self.assertTrue(coverage.provenance_errors(report, root))
            report['settings_hashes_end']['wezterm-local'] = 'absent'
            del report['settings_hashes']['wezterm-local']
            del report['settings_hashes_end']['wezterm-local']
            self.assertTrue(coverage.provenance_errors(report, root))
