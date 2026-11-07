"""Native Windows Terminal action contracts; final input/rendering checks are manual."""
import json
import re
import unittest
from typing import TYPE_CHECKING

import test_apps as support

if TYPE_CHECKING:
    from pathlib import Path


class TerminalActionTests(unittest.TestCase):
    root: "Path"  # set by the borrowed AppsTests.setUp; quoted because Path is a TYPE_CHECKING import
    setUp = support.AppsTests.setUp
    run_ps = support.AppsTests.run_ps

    def test_palette_opens_the_tmux_macro_menu_without_assigning_a_chord(self):
        self.check_palette_action('Bootstrap.TmuxMacros','Bootstrap: Macro menu (tmux)','\x02P')

    def test_palette_fans_out_the_focused_tmux_pane(self):
        self.check_palette_action('Bootstrap.TmuxFanOut','Bootstrap: Fan out into agent grid (tmux)','\x02G')

    def test_palette_toggles_broadcast_in_tmux(self):
        self.check_palette_action('Bootstrap.TmuxBroadcast','Bootstrap: Toggle broadcast (tmux)','\x02B')

    def test_palette_saves_tmux_scrollback(self):
        self.check_palette_action('Bootstrap.TmuxScrollback','Bootstrap: Save scrollback (tmux)','\x02S')

    def test_palette_jumps_to_the_next_tmux_agent(self):
        self.check_palette_action('Bootstrap.TmuxNextAgent','Bootstrap: Next waiting agent (tmux)','\x02N')

    def test_palette_switches_tmux_workspaces(self):
        self.check_palette_action('Bootstrap.TmuxWorkspace','Bootstrap: Switch project workspace (tmux)','\x02W')

    def check_palette_action(self,identifier,label,payload):
        path = self.root / 'local/Microsoft/Windows Terminal/settings.json'
        path.parent.mkdir(parents=True)
        personal = {'id':'User.Keep','name':'Personal action','command':'find'}
        shortcut = {'keys':'alt+f12','id':identifier}
        path.write_text(json.dumps({'customSetting':'keep','actions':[personal,
            {'id':identifier,'command':'find','name':'Old managed action'}],
            'keybindings':[shortcut]}))
        original = path.read_bytes()
        command = 'Set-BootstrapTerminalProfile -Distro Ubuntu-24.04'
        self.assertNotEqual(self.run_ps(command+' -Status').returncode,0)
        self.assertEqual(path.read_bytes(),original)
        self.assertEqual(self.run_ps(command+' -DryRun').returncode,0)
        self.assertEqual(path.read_bytes(),original)
        result = self.run_ps(command)
        self.assertEqual(result.returncode,0,result.stderr)
        actual = json.loads(path.read_text(encoding='utf-8-sig'))
        self.assertEqual([action for action in actual['actions'] if action.get('id')==identifier],[{
            'id':identifier,'name':label,
            'command':{'action':'sendInput','input':payload}}])
        self.assertIn(personal,actual['actions'])
        self.assertIn(shortcut,actual['keybindings'],'preserve personal shortcuts to palette actions')
        self.assertEqual(actual['customSetting'],'keep')
        backups = list(path.parent.glob('settings.json.pre-bootstrap.*'))
        self.assertEqual(len(backups),1)
        self.assertEqual(backups[0].read_bytes(),original)
        before = path.read_bytes()
        self.assertEqual(self.run_ps(command+' -Status').returncode,0)
        self.assertEqual(self.run_ps(command).returncode,0)
        self.assertEqual(path.read_bytes(),before)
        self.assertEqual(list(path.parent.glob('settings.json.pre-bootstrap.*')),backups)
        actual['actions']=[action for action in actual['actions'] if action.get('id')!=identifier]
        path.write_text(json.dumps(actual))
        self.assertNotEqual(self.run_ps(command+' -Status').returncode,0)

    def check_action(self, chord, action_id, command):
        path = self.root / 'local/Microsoft/Windows Terminal/settings.json'
        path.parent.mkdir(parents=True)
        # A conflicting inline action and ID binding must both be displaced.
        path.write_text(json.dumps({
            'actions': [{'keys': chord, 'command': 'find'},
                        {'id': 'User.Keep', 'command': 'find'}],
            'keybindings': [{'keys': chord, 'id': 'User.Keep'},
                            {'keys': 'alt+f11', 'id': 'User.Keep'}]}))
        result = self.run_ps('Set-BootstrapTerminalProfile -Distro Ubuntu-24.04')
        self.assertEqual(result.returncode, 0, result.stderr)
        actual = json.loads(path.read_text(encoding='utf-8-sig'))
        self.assertEqual([b for b in actual['keybindings'] if b['keys'] == chord],
                         [{'keys': chord, 'id': action_id}])
        self.assertEqual(next(a['command'] for a in actual['actions'] if a.get('id') == action_id), command)
        self.assertFalse(any(a.get('keys') == chord for a in actual['actions']))
        self.assertIn({'keys': 'alt+f11', 'id': 'User.Keep'}, actual['keybindings'])

    def test_broadcast_to_native_panes(self):
        self.check_action('alt+b', 'Bootstrap.Broadcast', 'toggleBroadcastInput')

    def test_break_native_pane_into_a_new_tab(self):
        # WT creates a new tab when movePane.index is outside the tab list.
        # UINT32_MAX is accepted by MovePaneArgs and cannot name a real tab.
        # https://learn.microsoft.com/en-us/windows/terminal/panes#moving-panes
        self.check_action('alt+shift+b', 'Bootstrap.BreakPane',
                          {'action': 'movePane', 'index': 4294967295})

    def test_move_active_native_pane_to_new_window(self):
        self.check_action('alt+shift+n', 'Bootstrap.MovePaneToWindow',
                          {'action': 'movePane', 'index': 0, 'window': 'new'})

    def test_keyboard_selection_mode(self):
        self.check_action('ctrl+shift+x', 'Bootstrap.CopyMode', 'markMode')

    def check_launch_dimension(self, setting, expected):
        path = self.root / 'local/Microsoft/Windows Terminal/settings.json'
        path.parent.mkdir(parents=True)
        path.write_text(json.dumps({setting: 80, 'customSetting': 'keep'}))
        before = path.read_bytes()
        command = 'Set-BootstrapTerminalProfile -Distro Ubuntu-24.04'
        result = self.run_ps(command)
        self.assertEqual(result.returncode, 0, result.stderr)
        actual = json.loads(path.read_text(encoding='utf-8-sig'))
        self.assertEqual(actual.get(setting), expected)
        self.assertEqual(actual['customSetting'], 'keep')
        self.assertEqual(next(path.parent.glob('settings.json.pre-bootstrap.*')).read_bytes(), before)
        self.assertEqual(self.run_ps(command + ' -Status').returncode, 0)
        actual[setting] = 81
        path.write_text(json.dumps(actual))
        self.assertNotEqual(self.run_ps(command + ' -Status').returncode, 0)

    def test_launch_width_matches_mac_grid(self):
        self.check_launch_dimension('initialCols', 160)

    def test_launch_height_matches_mac_grid(self):
        self.check_launch_dimension('initialRows', 44)

    def test_new_tab_inherits_the_active_profile_and_reported_directory(self):
        self.check_action('alt+t', 'Bootstrap.NewTab', 'duplicateTab')

    def test_right_split_inherits_the_active_profile_and_reported_directory(self):
        self.check_action('alt+d', 'Bootstrap.SplitRight',
                          {'action': 'splitPane', 'split': 'vertical', 'splitMode': 'duplicate'})

    def test_down_split_inherits_the_active_profile_and_reported_directory(self):
        self.check_action('alt+shift+d', 'Bootstrap.SplitDown',
                          {'action': 'splitPane', 'split': 'horizontal', 'splitMode': 'duplicate'})

    def test_tab_arrows_use_tab_order_without_a_switcher_overlay(self):
        path = self.root / 'local/Microsoft/Windows Terminal/settings.json'
        path.parent.mkdir(parents=True)
        path.write_text(json.dumps({'tabSwitcherMode': 'mru', 'customSetting': 'keep'}))
        command = 'Set-BootstrapTerminalProfile -Distro Ubuntu-24.04'
        result = self.run_ps(command)
        self.assertEqual(result.returncode, 0, result.stderr)
        actual = json.loads(path.read_text(encoding='utf-8-sig'))
        self.assertEqual(actual.get('tabSwitcherMode'), 'disabled')
        self.assertEqual(actual['customSetting'], 'keep')
        before = path.read_bytes()
        self.assertEqual(self.run_ps(command + ' -Status').returncode, 0)
        self.assertEqual(self.run_ps(command).returncode, 0)
        self.assertEqual(path.read_bytes(), before)

    def test_native_selections_copy_plain_text_automatically(self):
        path = self.root / 'local/Microsoft/Windows Terminal/settings.json'
        path.parent.mkdir(parents=True)
        path.write_text(json.dumps({'copyOnSelect': False, 'customSetting': 'keep'}))
        command = 'Set-BootstrapTerminalProfile -Distro Ubuntu-24.04'
        result = self.run_ps(command)
        self.assertEqual(result.returncode, 0, result.stderr)
        actual = json.loads(path.read_text(encoding='utf-8-sig'))
        self.assertIs(actual.get('copyOnSelect'), True)
        self.assertEqual(actual['copyFormatting'], 'none')
        self.assertEqual(actual['customSetting'], 'keep')
        self.assertEqual(self.run_ps(command + ' -Status').returncode, 0)
        before = path.read_bytes()
        self.assertEqual(self.run_ps(command).returncode, 0)
        self.assertEqual(path.read_bytes(), before)

    def test_unfocused_terminal_profile_uses_muted_mocha_colors(self):
        result = self.run_ps('Set-BootstrapTerminalProfile -Distro Ubuntu-24.04')
        self.assertEqual(result.returncode, 0, result.stderr)
        path = self.root / 'local/Microsoft/Windows Terminal/settings.json'
        actual = json.loads(path.read_text(encoding='utf-8-sig'))
        profile = next(p for p in actual['profiles']['list'] if p['guid'] == actual['defaultProfile'])
        self.assertEqual(profile.get('unfocusedAppearance'), {
            'colorScheme': {'dark': 'Bootstrap Catppuccin Mocha Dim',
                            'light': 'Bootstrap Catppuccin Latte Ink Dim'}})

    def test_native_window_chrome_uses_mocha_and_preserves_personal_themes(self):
        path = self.root / 'local/Microsoft/Windows Terminal/settings.json'
        path.parent.mkdir(parents=True)
        personal = {'name': 'Personal', 'tabRow': {'background': '#123456'}}
        path.write_text(json.dumps({'themes': [personal]}))
        result = self.run_ps('Set-BootstrapTerminalProfile -Distro Ubuntu-24.04')
        self.assertEqual(result.returncode, 0, result.stderr)
        actual = json.loads(path.read_text(encoding='utf-8-sig'))
        self.assertEqual(actual['theme'], 'Bootstrap Catppuccin Mocha')
        self.assertIn(personal, actual['themes'])
        theme = next(t for t in actual['themes'] if t['name'] == actual['theme'])
        self.assertEqual(theme['window']['applicationTheme'], 'dark')
        self.assertEqual(theme['tabRow'], {'background': '#181825', 'unfocusedBackground': '#181825'})
        self.assertEqual(theme['tab'], {'background': '#89B4FA', 'unfocusedBackground': '#45475A'})
        self.assertEqual(self.run_ps('Set-BootstrapTerminalProfile -Distro Ubuntu-24.04 -Status').returncode, 0)
        before = path.read_bytes()
        self.assertEqual(self.run_ps('Set-BootstrapTerminalProfile -Distro Ubuntu-24.04').returncode, 0)
        self.assertEqual(path.read_bytes(), before)

    def test_shortcut_help_is_generated_from_current_binding_table(self):
        result = self.run_ps('Set-BootstrapTerminalProfile -Distro Ubuntu-24.04')
        self.assertEqual(result.returncode, 0, result.stderr)
        path = self.root / 'local/Microsoft/Windows Terminal/settings.json'
        actual = json.loads(path.read_text(encoding='utf-8-sig'))
        bindings = json.loads((support.ROOT / 'windows/terminal.json').read_text())['bindings']
        actions = {a['id']: a for a in actual['actions'] if 'id' in a}
        for binding in bindings:
            if binding['command'] == 'unbound':
                continue
            label = re.sub(r'([a-z0-9])([A-Z])', r'\1 \2', binding['id'].removeprefix('Bootstrap.'))
            self.assertEqual(actions[binding['id']].get('name'),
                             f"Bootstrap: {label} [{binding['keys']}]")
        self.assertIn({'keys': 'alt+/', 'id': 'Bootstrap.ShortcutHelp'}, actual['keybindings'])

    def test_action_fontlarger(self):
        self.check_action('alt+=', 'Bootstrap.FontLarger', {'action': 'adjustFontSize', 'delta': 1})

    def test_action_fontsmaller(self):
        self.check_action('alt+-', 'Bootstrap.FontSmaller', {'action': 'adjustFontSize', 'delta': -1})

    def test_action_fontreset(self):
        self.check_action('alt+0', 'Bootstrap.FontReset', 'resetFontSize')

    def test_action_tab1(self):
        self.check_action('alt+1', 'Bootstrap.Tab1', {'action': 'switchToTab', 'index': 0})

    def test_action_tab2(self):
        self.check_action('alt+2', 'Bootstrap.Tab2', {'action': 'switchToTab', 'index': 1})

    def test_action_tab3(self):
        self.check_action('alt+3', 'Bootstrap.Tab3', {'action': 'switchToTab', 'index': 2})

    def test_action_tab4(self):
        self.check_action('alt+4', 'Bootstrap.Tab4', {'action': 'switchToTab', 'index': 3})

    def test_action_tab5(self):
        self.check_action('alt+5', 'Bootstrap.Tab5', {'action': 'switchToTab', 'index': 4})

    def test_action_tab6(self):
        self.check_action('alt+6', 'Bootstrap.Tab6', {'action': 'switchToTab', 'index': 5})

    def test_action_tab7(self):
        self.check_action('alt+7', 'Bootstrap.Tab7', {'action': 'switchToTab', 'index': 6})

    def test_action_tab8(self):
        self.check_action('alt+8', 'Bootstrap.Tab8', {'action': 'switchToTab', 'index': 7})

    def test_action_tab9(self):
        self.check_action('alt+9', 'Bootstrap.Tab9', {'action': 'switchToTab', 'index': 8})

    def test_action_wordback(self):
        self.check_action('ctrl+left', 'Bootstrap.WordBack', {'action': 'sendInput', 'input': '\x1bb'})

    def test_action_wordforward(self):
        self.check_action('ctrl+right', 'Bootstrap.WordForward', {'action': 'sendInput', 'input': '\x1bf'})

    def test_action_worddelete(self):
        self.check_action('ctrl+backspace', 'Bootstrap.WordDelete', {'action': 'sendInput', 'input': '\x17'})


if __name__ == '__main__':
    unittest.main()
