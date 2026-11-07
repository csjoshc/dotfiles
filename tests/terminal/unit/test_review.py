"""Offline UAT evidence checks only; never opens Terminal or injects input."""
import importlib.util
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]

SPEC = importlib.util.spec_from_file_location('uat', ROOT / 'assertions/review.py')
assert SPEC is not None and SPEC.loader is not None
uat = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(uat)


class UatEvidenceTests(unittest.TestCase):
    def restart_evidence(self):
        before = dict(self.receipt('source', '1', '/dev/pts/1'), started_at='2026-10-27T10:00:00Z')
        after = dict(before, pid=13, pane_session='2', started_at='2026-10-27T10:01:00Z')
        snapshot = dict(sources={'config': 'a' * 64}, settings={'local': 'absent'})
        old = dict(pid=11, start='100', tty=before['tty'], cwd=before['cwd'], busy=True)
        new = dict(pid=14, start='200', tty=after['tty'], cwd=after['cwd'], busy=True)
        seed = {'0': 'waiting:1', '2147483647': 'done:1', 'pane-1.json': json.dumps(old)}
        return dict(before=before, after=after, old_handles=[100, 101], remaining_handles=[],
                    close_method='configured close chord on each recorded last pane',
                    workers=[dict(receipt=before, alive=False),
                             dict(receipt=dict(before, label='moved', pid=15, pane_session='3', tty='/dev/pts/2'), alive=False)],
                    old_process=50, new_process=51,
                    before_snapshot=snapshot, after_snapshot=snapshot,
                    stale_before=seed, stale_prepared=dict(seed), stale_after={'pane-2.json': json.dumps(new)},
                    old_shell=dict(old, worker_pid=12), new_shell=dict(new, worker_pid=13),
                    initial_titles=['Bootstrap-UAT-test'], new_handle=200,
                    hex='52454f50454e5f74657374')

    def test_restart_rejects_surviving_source_and_reused_identity(self):
        data = self.restart_evidence()
        self.assertTrue(uat.check('restart-close', data, 'test', '{profile}'))
        self.assertFalse(uat.check('restart-close', dict(data, workers=data['workers'][:1]), 'test', '{profile}'))
        duplicated = [data['workers'][0], dict(data['workers'][1], receipt=dict(data['workers'][1]['receipt'], pid=12))]
        self.assertFalse(uat.check('restart-close', dict(data, workers=duplicated), 'test', '{profile}'))
        self.assertFalse(uat.check('restart-close', dict(data, remaining_handles=[100]), 'test', '{profile}'))
        self.assertFalse(uat.check('restart-close', dict(data, workers=[dict(receipt=data['before'], alive=True)]), 'test', '{profile}'))
        self.assertFalse(uat.check('restart-reopen', dict(data, after=data['before']), 'test', '{profile}'))

    def test_restart_requires_fresh_identity_and_received_input(self):
        data = self.restart_evidence()
        self.assertTrue(uat.check('restart-reopen', data, 'test', '{profile}'))
        self.assertTrue(uat.check('restart-input', data, 'test', '{profile}'))
        self.assertFalse(uat.check('restart-input', dict(data, hex=''), 'test', '{profile}'))
        self.assertFalse(uat.check('restart-reopen', dict(data, after_snapshot={}), 'test', '{profile}'))
        self.assertFalse(uat.check('restart-reopen', dict(data, new_process=50), 'test', '{profile}', 'WezTerm'))

    def test_restart_rejects_stale_status_and_missing_evidence(self):
        data = self.restart_evidence()
        self.assertTrue(uat.check('restart-clean-state', data, 'test', '{profile}', 'WezTerm'))
        for key, value in [('stale_after', {'0': 'waiting:1'}), ('stale_prepared', {}),
                           ('stale_before', {}), ('workers', []), ('old_handles', [])]:
            self.assertFalse(uat.check('restart-clean-state', dict(data, **{key: value}), 'test', '{profile}', 'WezTerm'))
        self.assertTrue(uat.check('restart-clean-state', data, 'test', '{profile}'))
        self.assertTrue(uat.check('restart-clean-state', dict(data, initial_titles=['me']), 'test', '{profile}'))
        self.assertFalse(uat.check('restart-clean-state', dict(data, initial_titles=[]), 'test', '{profile}'))
        self.assertFalse(uat.check('restart-clean-state', dict(data, initial_titles=['[processing] UAT']), 'test', '{profile}'))
        self.assertFalse(uat.check('restart-clean-state', dict(data, after=dict(data['after'], pane_session='1')), 'test', '{profile}'))
        for key in data:
            broken = dict(data)
            del broken[key]
            if key not in {'hex', 'stale_before', 'stale_prepared', 'stale_after', 'initial_titles', 'old_shell', 'new_shell'}:
                self.assertFalse(uat.check('restart-reopen', broken, 'test', '{profile}'), key)

    def test_restart_accepts_only_independently_verified_fresh_shell_metadata(self):
        data = self.restart_evidence()
        old = dict(pid=11, start='100', tty=data['before']['tty'], cwd=data['before']['cwd'], busy=True)
        new = dict(pid=14, start='200', tty=data['after']['tty'], cwd=data['after']['cwd'], busy=True)
        seed = dict(data['stale_before'], **{'2147483647': 'done:1', 'pane-1.json': json.dumps(old)})
        data.update(stale_before=seed, stale_prepared=dict(seed), stale_after={'pane-2.json': json.dumps(new)},
                    old_shell=dict(old, worker_pid=12), new_shell=dict(new, worker_pid=13))
        self.assertTrue(uat.check('restart-clean-state', data, 'test', '{profile}', 'WezTerm'))
        for files in ({}, {'0': 'waiting:1'}, {'pane-2.json': json.dumps(old)},
                      {'pane-2.json': json.dumps(dict(new, start='100'))},
                      {'pane-2.json': json.dumps(dict(new, pid=99))},
                      {'pane-2.json': json.dumps(dict(new, cwd='/wrong'))},
                      {'pane-2.json': json.dumps(dict(new, busy=False))},
                      {'pane-2.json': json.dumps(dict(new, busy=1))},
                      {'pane-2.json': json.dumps(new), 'pane-99.json': json.dumps(new)},
                      {'pane-2.json': json.dumps(new), 'unexpected': 'anything'}):
            self.assertFalse(uat.check('restart-clean-state', dict(data, stale_after=files), 'test', '{profile}', 'WezTerm'))
        for observation in ({}, dict(new, worker_pid=99), dict(new, worker_pid=13, tty='/dev/pts/9'),
                            dict(new, worker_pid=13, busy=False),
                            dict(old, worker_pid=13)):
            self.assertFalse(uat.check('restart-clean-state', dict(data, new_shell=observation), 'test', '{profile}', 'WezTerm'))

    def test_image_pixels_reject_blank_successful_transport(self):
        self.assertFalse(uat.fixture_colors_visible([(2500, (239,68,68)), (500, (34,197,94)),
                                                    (2500, (59,130,246)), (500, (250,204,21))]))
        self.assertFalse(uat.fixture_colors_visible([(10000, (30,30,46))]))
        self.assertTrue(uat.fixture_colors_visible([(2500, color) for color in
            ((239,68,68), (34,197,94), (59,130,246), (250,204,21))]))

    def test_macro_clones_require_real_isolated_worktrees_and_distinct_processes(self):
        source = dict(pid=10, tty='/dev/pts/1', cwd='/tmp/source', pane='%0', argv=['worker'],
                      nonce='test', head='abc', common='/tmp/source/.git', private_uncommitted=True,
                      profile='{profile}', pane_session='one')
        child = dict(source, pid=11, tty='/dev/pts/2', cwd='/tmp/pool/one', pane='%1', private_uncommitted=False)
        fixture = dict(repo=source['cwd'], pool='/tmp/pool', head='abc', common=source['common'])
        evidence = dict(source=source, child=child, fixture=fixture,
                        panes=[dict(id='%0', x=0, y=0, w=80, h=40), dict(id='%1', x=80, y=0, w=80, h=40)])
        self.assertTrue(uat.check('macro-clone-right', evidence, 'test', '{profile}'))
        self.assertFalse(uat.check('macro-clone-right', dict(evidence, child=dict(child, cwd=source['cwd'])), 'test', '{profile}'))
        self.assertFalse(uat.check('macro-clone-right', dict(evidence, child=dict(child, private_uncommitted=True)), 'test', '{profile}'))
        self.assertFalse(uat.check('macro-clone-right', dict(evidence, child=dict(child, argv=['other'])), 'test', '{profile}'))

    def test_agent_status_requires_observed_native_title_after_the_hook(self):
        receipt = self.receipt('moved', 'one', '/dev/pts/1')
        receipt['agent_status'] = dict(state='processing', returncode=0)
        evidence = dict(receipt=receipt, titles=['[processing] UAT · bootstrap@branch'])
        self.assertTrue(uat.check('agent-processing', evidence, 'test', '{profile}'))
        self.assertFalse(uat.check('agent-waiting', evidence, 'test', '{profile}'))
        self.assertFalse(uat.check('agent-processing', dict(evidence, titles=['bootstrap@branch']),
                                   'test', '{profile}'))

    def test_background_waiting_requires_real_hook_and_unfocused_target(self):
        receipt = self.receipt('moved', 'one', '/dev/pts/1')
        receipt['agent_status'] = dict(state='waiting', returncode=0)
        receipt['notification_route'] = {'WT_SESSION': 'session', 'TMUX_PANE': None}
        clear = dict(receipt, agent_status=dict(state='clear', returncode=0))
        evidence = dict(receipt=receipt, clear_receipt=clear, target_tab='target',
                        foreground_tab='other', focused_tab='target',
                        target_title='[waiting] UAT · bootstrap@branch', status_visible=True,
                        clear_title='UAT · bootstrap@branch', cleared_after_focus=False,
                        cleared_after_signal=True,
                        screenshots=['agent-waiting-focused.png','agent-waiting-cleared.png'])
        self.assertTrue(uat.check('agent-waiting', evidence, 'test', '{profile}'))
        self.assertFalse(uat.check('agent-waiting', dict(evidence, foreground_tab='target'),
                                   'test', '{profile}'))
        self.assertFalse(uat.check('agent-waiting', dict(evidence, status_visible=False),
                                   'test', '{profile}'))
        self.assertFalse(uat.check('agent-waiting', dict(evidence, receipt=dict(
            receipt, notification_route={'WT_SESSION': None, 'TMUX_PANE': '%1'})),
            'test', '{profile}'))

        wez_receipt = self.receipt('moved', '12', '/dev/pts/1')
        wez_receipt['agent_status'] = dict(state='waiting', returncode=0)
        wez_receipt['notification_route'] = {
            'WEZTERM_PANE': '12', 'WEZTERM_AGENT_STATUS_DIR': '/tmp/status'}
        wez_clear = dict(wez_receipt, agent_status=dict(state='clear', returncode=0))
        wez_evidence = dict(receipt=wez_receipt, clear_receipt=wez_clear,
                            target_tab='10', foreground_tab='11', focused_tab='10',
                            target_title='worker', clear_title='worker', status_visible=True,
                            cleared_after_focus=True, cleared_after_signal=True,
                            background_window=dict(x=0,y=0,w=100,h=100),
                            focused_window=dict(x=0,y=0,w=100,h=100),
                            clear_window=dict(x=0,y=0,w=100,h=100),
                            background_capture=dict(x=0,y=0,w=100,h=100),
                            focused_capture=dict(x=0,y=0,w=100,h=100),
                            clear_capture=dict(x=0,y=0,w=100,h=100),
                            screenshots=['agent-waiting-focused.png','agent-waiting-cleared.png'])
        self.assertTrue(uat.check('agent-waiting', wez_evidence, 'test', '{profile}', 'WezTerm'))
        self.assertFalse(uat.check('agent-waiting', dict(wez_evidence, cleared_after_focus=False),
                                   'test', '{profile}', 'WezTerm'))

    @unittest.skipUnless(importlib.util.find_spec('PIL'), 'requires Pillow (tests/terminal/requirements.txt)')
    def test_wezterm_waiting_visual_review_detects_orange_tab_fill(self):
        from PIL import Image, ImageDraw

        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / 'tab.png'
            image = Image.new('RGB', (120, 100), '#202020')
            ImageDraw.Draw(image).rectangle((10, 10, 80, 35), fill='#f5a142')
            image.save(path)
            rectangle = dict(x=10, y=10, w=70, h=26)
            capture = dict(x=0, y=0, w=120, h=100)
            self.assertTrue(uat.screenshot_color_in_tab_strip(path, rectangle, capture))
            image = Image.new('RGB', (120, 100), '#202020')
            image.save(path)
            self.assertFalse(uat.screenshot_color_in_tab_strip(path, rectangle, capture))

    def test_font_fallback_requires_a_real_fallback_glyph(self):
        text = 'Ag\u03b1\u2713\u26a0\uf0fc'
        evidence: dict[str, Any] = dict(requested_family='JetBrains Mono', text=text,
                        resolved=[dict(char=char, glyph=index + 1,
                                      family='Symbols Nerd Font Mono' if index == len(text) - 1 else 'JetBrains Mono')
                                  for index, char in enumerate(text)],
                        rendered_text=text, config_hash='a' * 64)
        self.assertTrue(uat.check('font-fallback', evidence, 'test', 'font-fallback', 'WezTerm'))
        self.assertFalse(uat.check('font-fallback', dict(evidence, resolved=evidence['resolved'][:-1]),
                                   'test', 'font-fallback', 'WezTerm'))
        broken = [dict(row) for row in evidence['resolved']]
        broken[-1]['glyph'] = 0
        self.assertFalse(uat.check('font-fallback', dict(evidence, resolved=broken),
                                   'test', 'font-fallback', 'WezTerm'))
        broken[-1]['family'] = evidence['requested_family']
        self.assertFalse(uat.check('font-fallback', dict(evidence, resolved=broken),
                                   'test', 'font-fallback', 'WezTerm'))

    def test_image_transport_requires_same_live_worker_and_successful_encoder(self):
        before = self.receipt('moved', 'one', '/dev/pts/1')
        after = dict(before, image=dict(returncode=0, sha256='a' * 64))
        evidence = dict(before=before, after=after)
        self.assertTrue(uat.check('image-transport', evidence, 'test', '{profile}'))
        self.assertFalse(uat.check('image-transport', dict(before=before, after=dict(after, pid=99)),
                                   'test', '{profile}'))
        self.assertFalse(uat.check('image-transport', dict(before=before,
                                   after=dict(before, image=dict(returncode=1, sha256='a' * 64))),
                                   'test', '{profile}'))

    def receipt(self, label, session, tty):
        return dict(nonce='test', label=label, pane_session=session, profile='{profile}',
                    tty=tty, pid=12, cwd='/home/test', data_hex='')

    def test_wezterm_receipts_and_native_word_sequences_share_the_contract(self):
        receipt = self.receipt('source', '12', '/dev/pts/1')
        receipt['profile'] = '/mnt/c/checkout/wezterm/wsl_bridge.py'
        self.assertTrue(uat.valid_receipt(receipt, 'test', receipt['profile'], 'WezTerm'))
        self.assertFalse(uat.valid_receipt(dict(receipt, pane_session='not-a-pane'),
                                         'test', receipt['profile'], 'WezTerm'))
        self.assertTrue(uat.check('word-left', dict(hex='1b5b313b3544'), 'test',
                                  receipt['profile'], 'WezTerm'))
        self.assertFalse(uat.check('word-left', dict(hex='1b5b313b3543'), 'test',
                                   receipt['profile'], 'WezTerm'))
        self.assertFalse(uat.check('word-left', dict(hex='1b5b313b3544'), 'test', '{profile}'))

    def test_layout_requires_real_shape_and_distinct_matching_receipts(self):
        source = self.receipt('source', 'one', '/dev/pts/1')
        child = self.receipt('right', 'two', '/dev/pts/2')
        child['pid'] = 13
        evidence = dict(source=source, child=child, tabs=1,
                        panes=[dict(x=0,y=0,w=80,h=40,focused=False),
                               dict(x=82,y=0,w=80,h=40,focused=True)])
        self.assertTrue(uat.check('split-right', evidence, 'test', '{profile}'))
        self.assertFalse(uat.check('split-down', evidence, 'test', '{profile}'))
        self.assertFalse(uat.check('split-right', dict(evidence, child=source), 'test', '{profile}'))
        self.assertFalse(uat.check('split-right', dict(evidence, tabs=2), 'test', '{profile}'))
        inverted = [dict(p, focused=not p['focused']) for p in evidence['panes']]
        self.assertFalse(uat.check('split-right', dict(evidence, panes=inverted), 'test', '{profile}'))
        self.assertFalse(uat.check('split-right', dict(evidence, child=dict(child, nonce='stale')), 'test', '{profile}'))
        self.assertFalse(uat.check('split-right', dict(evidence, child=dict(child, profile='{other}')), 'test', '{profile}'))
        self.assertFalse(uat.check('split-right', dict(evidence, child=dict(child, profile=None)), 'test', '{profile}'))

    def test_injected_key_success_is_not_received_byte_evidence(self):
        self.assertEqual(uat.KEYS['unicode'].encode('utf-8'), bytes.fromhex('ceb1ceb2'))
        self.assertTrue(uat.check('shift-enter', dict(hex='1b5b31333b3275'), 'test', '{profile}'))
        self.assertFalse(uat.check('shift-enter', dict(hex=''), 'test', '{profile}'))
        self.assertFalse(uat.check('shift-enter', dict(hex='1b5b31333b327559'), 'test', '{profile}'))
        self.assertFalse(uat.check('ctrl-c', dict(sent=True), 'test', '{profile}'))

    def test_copy_and_paste_require_exact_synthetic_content(self):
        self.assertTrue(uat.check('copy', dict(text='UAT_test'), 'test', '{profile}'))
        self.assertFalse(uat.check('copy', dict(text='sentinel'), 'test', '{profile}'))
        data = b'\x1b[200~' + uat.PASTE.replace('\n', '\r').encode() + b'\x1b[201~'
        self.assertTrue(uat.check('paste', dict(hex=data.hex()), 'test', '{profile}'))
        self.assertFalse(uat.check('paste', dict(hex=(data+b'Y').hex()), 'test', '{profile}'))
        self.assertFalse(uat.check('paste', dict(hex=(b'\x1b'+data).hex()), 'test', '{profile}'))
        self.assertFalse(uat.check('paste', dict(hex=uat.PASTE.encode().hex()), 'test', '{profile}'))

    def test_incomplete_unknown_or_duplicate_cases_cannot_report_success(self):
        report: dict[str, Any] = dict(nonce='test', profile='{profile}', cases=[])
        results = uat.evaluate(report)
        self.assertEqual(len(results), len(uat.SUITES['Native']))
        self.assertTrue(all(row['status'] == 'not_run' for row in results))
        report['cases'] = [dict(id='ctrl-c', evidence=dict(hex='03'))]*2
        with self.assertRaises(ValueError):
            uat.evaluate(report)
        report['cases'] = [dict(id='ctrl-c', evidence=dict(hex='03'))]
        with tempfile.TemporaryDirectory() as temp:
            import json
            path = Path(temp)/'report.json'
            path.write_text(json.dumps(report), encoding='utf-8')
            result = subprocess.run([sys.executable, str(ROOT / 'assertions/review.py'),
                                     '--review', str(path)], capture_output=True, text=True, timeout=10)
            self.assertEqual(result.returncode, 1)
            review = json.loads(path.with_name('review.json').read_text())
            self.assertFalse(review['complete'])
            self.assertIn(dict(id='ctrl-c', status='pass'), review['results'])
        report['cases'] = [dict(id='made-up', evidence={})]
        with self.assertRaises(ValueError):
            uat.evaluate(report)

    def test_performance_requires_five_bounded_observed_roundtrips(self):
        self.assertTrue(uat.check_performance(dict(operation='ctrl-c', samples_ms=[10,20,30,40,50])))
        for value in ({}, dict(operation='ctrl-c', samples_ms=[10]),
                      dict(operation='ctrl-c', samples_ms=[10,20,30,40,1500]),
                      dict(operation='ctrl-c', samples_ms=[10,20,30,40,float('nan')]),
                      dict(operation='ctrl-c', samples_ms=[10,20,30,40,-1])):
            self.assertFalse(uat.check_performance(value))

    def test_receipt_writes_are_atomic_and_nonce_scoped(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp)/'source.json'
            value = self.receipt('source', 'one', '/dev/pts/1')
            uat.write_receipt(path, value)
            import json
            self.assertEqual(json.loads(path.read_text()), value)
            self.assertEqual(list(Path(temp).glob('*.tmp')), [])

    def test_font_and_fullscreen_need_observed_changes_not_dispatch(self):
        before = dict(self.receipt('source', 'one', '/dev/pts/1'), columns=100, rows=40)
        after = dict(before, columns=90, rows=35)
        data = dict(before=before, after=after)
        self.assertTrue(uat.check('font-larger', data, 'test', '{profile}'))
        self.assertFalse(uat.check('font-larger', dict(before=before, after=before), 'test', '{profile}'))
        self.assertFalse(uat.check('font-larger', dict(data, after=dict(after, pid=99)), 'test', '{profile}'))
        reset = dict(before=after, after=before, default=[100,40])
        self.assertTrue(uat.check('font-reset', reset, 'test', '{profile}'))
        self.assertFalse(uat.check('font-reset', dict(reset, default=[90,35]), 'test', '{profile}'))
        normal = dict(panes=[dict(x=0,y=60,w=100,h=100)])
        full = dict(panes=[dict(x=0,y=0,w=100,h=160)])
        self.assertTrue(uat.check('fullscreen', dict(before=normal,after=full), 'test', '{profile}'))
        self.assertFalse(uat.check('fullscreen', dict(before=normal,after=normal), 'test', '{profile}'))

    def test_wezterm_fullscreen_uses_window_and_viewport_not_hidden_resize_borders(self):
        normal = dict(window=dict(x=-11, y=-11, w=1942, h=1030), panes=[dict(h=24)])
        full = dict(window=dict(x=0, y=0, w=1920, h=1080), panes=[dict(h=27)])
        self.assertTrue(uat.check('fullscreen', dict(before=normal, after=full), 'test', '/bridge', 'WezTerm'))
        self.assertFalse(uat.check('fullscreen', dict(before=normal, after=normal), 'test', '/bridge', 'WezTerm'))

    def test_broadcast_and_pane_move_require_downstream_evidence(self):
        self.assertTrue(uat.check('broadcast-on', dict(source='42',child='42'), 'test','{profile}'))
        self.assertFalse(uat.check('broadcast-on', dict(source='',child='42'), 'test','{profile}'))
        self.assertTrue(uat.check('broadcast-off', dict(source='',child='53'), 'test','{profile}'))
        self.assertFalse(uat.check('broadcast-off', dict(source='53',child='53'), 'test','{profile}'))
        before=self.receipt('moved','one','/dev/pts/1')
        data=dict(before=before,after=before,hex='4d',old_handle=1,new_handle=2,
                  old=dict(tabs=1,panes=[{}]),new=dict(tabs=1,panes=[{}]))
        self.assertTrue(uat.check('move-pane-window',data,'test','{profile}'))
        self.assertFalse(uat.check('move-pane-window',dict(data,after=dict(before,pid=99)),'test','{profile}'))

    def test_tab_rename_and_move_have_independent_observed_identity_checks(self):
        data = dict(tab_names=['Original', 'UAT_TAB_test'])
        self.assertTrue(uat.check('rename-tab', data, 'test', '{profile}'))
        self.assertFalse(uat.check('rename-tab', dict(tab_names=['Original','Wrong']), 'test', '{profile}'))
        # Reordering must remain testable when a global hotkey blocks renaming.
        move = dict(before_ids=['source', 'second'], tab_ids=['second', 'source'], tab_names=['', ''])
        self.assertTrue(uat.check('move-tab-left', move, 'test', '{profile}'))
        self.assertTrue(uat.check('move-tab-right', dict(before_ids=move['tab_ids'], tab_ids=move['before_ids']),
                                  'test', '{profile}'))
        self.assertFalse(uat.check('move-tab-left', dict(move, tab_ids=move['before_ids']), 'test', '{profile}'))
        self.assertFalse(uat.check('move-tab-left', dict(move, tab_ids=['wrong', 'source']), 'test', '{profile}'))

    @unittest.skipUnless(shutil.which('pwsh'), 'requires PowerShell for static/isolated checks')
    def test_driver_parses_native_code_compiles_and_definitions_do_not_launch_ui(self):
        driver = ROOT / 'platforms/windows/run.ps1'
        native = driver.with_name('input.cs').read_text(encoding='utf-8')
        with tempfile.TemporaryDirectory() as temp:
            csharp = Path(temp)/'input.cs'
            csharp.write_text(native, encoding='utf-8')
            # Compilation and dot-sourcing only: no user32 calls, desktop launch or worker.
            code = ("$ErrorActionPreference='Stop'; "
                    f"Add-Type -Path '{str(csharp).replace(chr(39), chr(39)*2)}'; "
                    f". '{str(driver.resolve()).replace(chr(39), chr(39)*2)}'; "
                    "if (-not (Get-Command Capture-UatInput)) {throw 'missing definition'}; "
                    "$script:samples=0; function Start-Sleep {} ; "
                    "function Get-UatState { $script:samples++; if ($script:samples -eq 1) { return $null }; "
                    "@{tabs=1;panes=@(@{x=0;y=0;w=100;h=40;focused=($script:samples -ge 3)})} }; "
                    "$ready=Wait-UatLayout 1 1; "
                    "if ($script:samples -lt 6 -or -not $ready.panes[0].focused) {throw 'premature layout readiness'}")
            result = subprocess.run(['pwsh','-NoProfile','-NonInteractive','-Command',code],
                                    capture_output=True,text=True,timeout=30)
            self.assertEqual(result.returncode, 0, result.stderr)
