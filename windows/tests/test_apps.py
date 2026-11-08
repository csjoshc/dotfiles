"""Native app settings contracts; no real application or package installation."""
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]


class AppsTests(unittest.TestCase):
    def test_terminal_mac_position_shortcuts_replace_collisions_and_old_owned_keys(self):
        # Independent acceptance contract; expand one binding per verified commit.
        expected = [('Bootstrap.NewTab', 'alt+t', 'duplicateTab'),
                    ('Bootstrap.NewWindow', 'alt+n', 'newWindow'),
                    ('Bootstrap.RenameTab', 'alt+shift+l', 'openTabRenamer'),
                    ('Bootstrap.PreviousTab', 'alt+left', 'prevTab'),
                    ('Bootstrap.NextTab', 'alt+right', 'nextTab'),
                    ('Bootstrap.MoveTabLeft', 'alt+shift+left', 'moveTab'),
                    ('Bootstrap.MoveTabRight', 'alt+shift+right', 'moveTab'),
                    ('Bootstrap.PreviousPane', 'alt+[', 'moveFocus'),
                    ('Bootstrap.NextPane', 'alt+]', 'moveFocus'),
                    ('Bootstrap.ZoomPane', 'alt+shift+enter', 'togglePaneZoom'),
                    ('Bootstrap.Fullscreen', 'alt+enter', 'toggleFullscreen'),
                    ('Bootstrap.ClearScrollback', 'alt+k', 'clearBuffer'),
                    ('Bootstrap.Find', 'alt+f', 'find'),
                    ('Bootstrap.Copy', 'alt+c', 'copy'),
                    ('Bootstrap.Paste', 'alt+v', 'paste'),
                    ('Bootstrap.DeleteLine', 'alt+backspace', 'sendInput'),
                    ('Bootstrap.FocusLeft', 'ctrl+shift+alt+left', 'moveFocus'),
                    ('Bootstrap.FocusRight', 'ctrl+shift+alt+right', 'moveFocus'),
                    ('Bootstrap.FocusUp', 'ctrl+shift+alt+up', 'moveFocus'),
                    ('Bootstrap.FocusDown', 'ctrl+shift+alt+down', 'moveFocus')]
        for action_id, chord, action_name in expected:
            with self.subTest(chord=chord):
                path = self.root / 'local/Microsoft/Windows Terminal/settings.json'
                path.parent.mkdir(parents=True, exist_ok=True)
                parts = chord.split('+')
                reversed_chord = '+'.join(list(reversed(parts[:-1])) + parts[-1:])
                path.write_text(json.dumps({
                    'actions': [{'id': action_id, 'command': 'find'},
                                {'keys': reversed_chord, 'command': 'find'}],
                    'keybindings': [{'keys': 'alt+f10', 'id': action_id},
                                    {'keys': reversed_chord, 'id': 'User.Conflicting'}]}))
                result = self.run_ps('Set-BootstrapTerminalProfile -Distro Ubuntu-24.04')
                self.assertEqual(result.returncode, 0, result.stderr)
                actual = json.loads(path.read_text(encoding='utf-8-sig'))
                self.assertEqual([b for b in actual['keybindings'] if b.get('id') == action_id],
                                 [{'keys': chord, 'id': action_id}])
                self.assertEqual(len([b for b in actual['keybindings']
                                      if set(b['keys'].split('+')) == set(chord.split('+'))]), 1)
                self.assertFalse(any(a.get('keys') == reversed_chord for a in actual['actions']))
                command = next(a['command'] for a in actual['actions'] if a.get('id') == action_id)
                self.assertEqual(command if isinstance(command, str) else command['action'], action_name)
                if isinstance(command, dict) and 'profile' in command:
                    self.assertEqual(command['profile'], actual['defaultProfile'])

    def test_alt_shift_d_replaces_personal_split_with_bootstrap_stacked_split(self):
        path = self.root / 'local/Microsoft/Windows Terminal/settings.json'
        path.parent.mkdir(parents=True)
        path.write_text(json.dumps({'actions': [
            {'keys': 'shift+alt+d', 'command': {'action': 'splitPane', 'split': 'vertical'}}],
            'keybindings': [{'keys': 'alt+shift+d', 'id': 'User.Split'}]}))
        result = self.run_ps('Set-BootstrapTerminalProfile -Distro Ubuntu-24.04')
        self.assertEqual(result.returncode, 0, result.stderr)
        actual = json.loads(path.read_text(encoding='utf-8-sig'))
        bindings = [b for b in actual['keybindings'] if set(b['keys'].split('+')) == {'alt', 'shift', 'd'}]
        self.assertEqual(bindings, [{'keys': 'alt+shift+d', 'id': 'Bootstrap.SplitDown'}])
        self.assertFalse(any(a.get('keys') == 'shift+alt+d' for a in actual['actions']))
        action = next(a['command'] for a in actual['actions'] if a.get('id') == 'Bootstrap.SplitDown')
        self.assertEqual(action, {'action': 'splitPane', 'split': 'horizontal', 'splitMode': 'duplicate'})

    def test_terminal_native_save_normalization_is_not_configuration_drift(self):
        cmd = 'Set-BootstrapTerminalProfile -Distro Ubuntu-24.04'
        result = self.run_ps(cmd)
        self.assertEqual(result.returncode, 0, result.stderr)
        path = self.root / 'local/Microsoft/Windows Terminal/settings.json'
        settings = json.loads(path.read_text(encoding='utf-8-sig'))
        settings['startupActions'] = None
        settings['profiles']['list'][0]['source'] = 'bootstrap'
        settings['schemes'] = []  # Terminal inherits the unchanged fragment scheme.
        for entry in settings['actions']:
            command = entry['command']
            if isinstance(command, str):
                entry['command'] = {'action': command}
            elif command.get('action') == 'splitPane':
                command['split'] = {'horizontal': 'down', 'vertical': 'right'}.get(command['split'], command['split'])
        settings['actions'].reverse()
        for binding in settings['keybindings']:
            if isinstance(binding['keys'], str):
                binding['keys'] = '+'.join(sorted(binding['keys'].split('+')))
        path.write_text(json.dumps(settings))
        saved = path.read_bytes()
        result = self.run_ps(cmd + ' -Status')
        self.assertEqual(result.returncode, 0, result.stderr)
        result = self.run_ps(cmd)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(path.read_bytes(), saved)

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="bootstrap apps & ")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.env = dict(os.environ, APP_TEST_ROOT=str(self.root), APP_REPO=str(ROOT),
                        APPDATA=str(self.root / "roaming"), LOCALAPPDATA=str(self.root / "local"),
                        USERPROFILE=str(self.root / "home"), GIT_CONFIG_NOSYSTEM="1",
                        GIT_CONFIG_GLOBAL=str(self.root / "home/.gitconfig"))
        (self.root / "home").mkdir()

    def run_ps(self, body, mock_home=True):
        code = "$ErrorActionPreference='Stop'; . (Join-Path $env:APP_REPO 'windows/lib/host.ps1'); . (Join-Path $env:APP_REPO 'windows/lib/apps.ps1'); "
        if mock_home:
            code += "function Get-BootstrapTerminalHome { param([string]$Distro); '/home/bootstrap-user' }; function Get-BootstrapTerminalAppearance { param([string]$Distro, [string]$LinuxHome); 'dark' }; "
        code += body
        return subprocess.run(["pwsh", "-NoProfile", "-NonInteractive", "-Command", code],
                              env=self.env, capture_output=True, text=True)

    def test_terminal_launch_uses_home_directory_without_overriding_inherited_cwd(self):
        result = self.run_ps('Set-BootstrapTerminalProfile -Distro Ubuntu-24.04')
        self.assertEqual(result.returncode, 0, result.stderr)
        path = self.root / 'local/Microsoft/Windows Terminal/settings.json'
        actual = json.loads(path.read_text(encoding='utf-8-sig'))
        profile = next(p for p in actual['profiles']['list'] if p['guid'] == actual['defaultProfile'])
        self.assertEqual(profile['commandline'], 'wsl.exe --distribution Ubuntu-24.04 --exec zsh -l')
        self.assertEqual(profile['startingDirectory'], r'\\wsl.localhost\Ubuntu-24.04\home\bootstrap-user')

    def test_terminal_home_query_rejects_invalid_external_results(self):
        stub = ('function Invoke-BootstrapCommand { param($File,$Arguments); '
                'if ($File -ne "wsl.exe" -or ($Arguments -join "|") -ne '
                '"--distribution|Ubuntu-24.04|--exec|/usr/bin/printenv|HOME") { throw "incorrect argv" }; '
                '[pscustomobject]@{ ExitCode=[int]$env:TERMINAL_TEST_EXIT; Output=@($env:TERMINAL_TEST_HOME) } }; '
                'Get-BootstrapTerminalHome -Distro Ubuntu-24.04')
        self.env.update(TERMINAL_TEST_EXIT='0', TERMINAL_TEST_HOME='/home/space user')
        result = self.run_ps(stub, mock_home=False)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), '/home/space user')
        for home, exit_code in [('relative', '0'), ('/home/x\n/other', '0'), ('', '0'), ('/valid', '1')]:
            self.env.update(TERMINAL_TEST_EXIT=exit_code, TERMINAL_TEST_HOME=home)
            self.assertNotEqual(self.run_ps(stub, mock_home=False).returncode, 0)

    def test_terminal_icon_launch_uses_bootstrap_and_preserves_other_settings(self):
        settings = self.root / "local/Microsoft/Windows Terminal/settings.json"
        settings.parent.mkdir(parents=True)
        settings.write_text('// user comments\n{"defaultProfile":"mine","startupActions":"new-tab -p mine",'
                            '"firstWindowPreference":"persistedWindowLayout",'
                            '"profiles":{"list":[{"guid":"mine","name":"Keep"}]},"copyOnSelect":true}')
        before = settings.read_bytes()
        cmd = "Set-BootstrapTerminalProfile -Distro 'Ubuntu-24.04'"
        result = self.run_ps(cmd)
        self.assertEqual(result.returncode, 0, result.stderr)
        fragments = list((settings.parent / "Fragments/bootstrap").glob("*.json"))
        self.assertEqual(len(fragments), 1)
        data = json.loads(fragments[0].read_text(encoding="utf-8-sig"))
        self.assertIn("--exec zsh -l", data["profiles"][0]["commandline"])
        # Regression (2026-10-20): documented wsl.exe does not dequote its
        # arguments, so a quoted distro name launches nothing and Terminal shows
        # Wsl/Service/WSL_E_DISTRO_NOT_FOUND for a distro that clearly exists.
        # Store-dist names contain no spaces; the name is passed unquoted.
        self.assertEqual(data["profiles"][0]["commandline"],
                         "wsl.exe --distribution Ubuntu-24.04 --exec zsh -l")
        self.assertEqual(data["profiles"][0]["font"]["face"], "JetBrainsMono Nerd Font")
        stamp = fragments[0].stat().st_mtime_ns
        self.assertEqual(self.run_ps(cmd).returncode, 0)
        self.assertEqual(fragments[0].stat().st_mtime_ns, stamp)
        actual = json.loads(settings.read_text(encoding="utf-8-sig"))
        self.assertEqual(actual["defaultProfile"], data["profiles"][0]["guid"])
        self.assertEqual(actual["firstWindowPreference"], "defaultProfile")
        self.assertEqual(actual["startupActions"], "")
        self.assertTrue(actual["copyOnSelect"])
        self.assertIn({"guid":"mine", "name":"Keep"}, actual["profiles"]["list"])
        backups = list(settings.parent.glob("settings.json.pre-bootstrap.*"))
        self.assertEqual(len(backups), 1)
        self.assertEqual(backups[0].read_bytes(), before)
        self.assertEqual(self.run_ps(cmd + " -Status").returncode, 0)
        actual["defaultProfile"] = "mine"
        settings.write_text(json.dumps(actual))
        self.assertNotEqual(self.run_ps(cmd + " -Status").returncode, 0)

    def test_dry_run_and_missing_status_do_not_create_files(self):
        result = self.run_ps("Set-BootstrapTerminalProfile -Distro Ubuntu-24.04 -DryRun; Set-BootstrapVSCodeDefaults -RepoRoot $env:APP_REPO -DryRun")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(list(self.root.iterdir()), [self.root / "home"])

        self.assertNotEqual(self.run_ps("Set-BootstrapTerminalProfile -Distro Ubuntu-24.04 -Status").returncode, 0)
        self.assertEqual(list(self.root.iterdir()), [self.root / "home"])

    def test_terminal_install_honors_existing_light_appearance(self):
        command = "function Get-BootstrapTerminalAppearance { param([string]$Distro, [string]$LinuxHome); 'light' }; Set-BootstrapTerminalProfile -Distro Ubuntu-24.04"
        result = self.run_ps(command)
        self.assertEqual(result.returncode, 0, result.stderr)
        path = self.root / 'local/Microsoft/Windows Terminal/settings.json'
        data = json.loads(path.read_text(encoding='utf-8-sig'))
        self.assertEqual(data['theme'], 'Bootstrap Catppuccin Latte Ink')

    def test_terminal_store_settings_and_owned_profile_overrides_are_repaired(self):
        path = self.root / "local/Packages/Microsoft.WindowsTerminal_8wekyb3d8bbwe/LocalState/settings.json"
        path.parent.mkdir(parents=True)
        path.write_text('{"profiles":{"defaults":{"font":{"size":14}},"list":[]},"theme":"dark"}')
        cmd = "Set-BootstrapTerminalProfile -Distro Ubuntu-24.04"
        self.assertEqual(self.run_ps(cmd).returncode, 0)
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        self.assertEqual(data["profiles"]["defaults"]["font"]["size"], 14)
        data["profiles"]["list"][0].update(commandline="cmd.exe", hidden=True)
        path.write_text(json.dumps(data))
        self.assertNotEqual(self.run_ps(cmd + " -Status").returncode, 0)
        result = self.run_ps(cmd)
        self.assertEqual(result.returncode, 0, result.stderr)
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        self.assertEqual(data["theme"], "Bootstrap Catppuccin Mocha")
        self.assertEqual(len(data["profiles"]["list"]), 1)
        self.assertFalse(data["profiles"]["list"][0]["hidden"])
        self.assertIn("--exec zsh -l", data["profiles"]["list"][0]["commandline"])

    def test_terminal_binding_actions_are_schema_valid(self):
        # Regression (2026-10-20): moveTab wrote direction "left", but Terminal's
        # schema only accepts forward|backward. One invalid enum value makes the
        # whole settings.json fail to load and the terminal starts with defaults,
        # so every action property here is checked against the real schema enums.
        allowed: dict[str, dict[str, Any]] = {
            'movePane': {'index': int, 'window': str},
            'switchToTab': {'index': int},
            'adjustFontSize': {'delta': int},
            'copy': {'singleLine': bool},
            'moveFocus': {'direction': {'left', 'right', 'up', 'down', 'previousInOrder', 'nextInOrder'}},
            'moveTab': {'direction': {'forward', 'backward'}},
            'newTab': {'profile': str},
            'newWindow': {'profile': str},
            'resizePane': {'direction': {'left', 'right', 'up', 'down'}},
            'sendInput': {'input': str},
            'splitPane': {'split': {'vertical', 'horizontal', 'right', 'down'}, 'splitMode': {'duplicate', 'manual'}, 'profile': str, 'size': (int, float)},
            'toggleFullscreen': {},
            'togglePaneZoom': {},
            'unbound': {},
        }
        string_actions = {'duplicateTab', 'resetFontSize', 'clearBuffer', 'closePane', 'commandPalette', 'find', 'nextTab',
                          'paste', 'prevTab', 'renameTab', 'openTabRenamer', 'toggleFullscreen',
                          'togglePaneZoom', 'toggleBroadcastInput', 'markMode', 'unbound'}
        data = json.loads((ROOT / 'windows/terminal.json').read_text(encoding='utf-8-sig'))
        actions = data['bindings'] + data.get('paletteActions', [])
        ids = [b['id'] for b in actions]
        self.assertEqual(len(ids), len(set(ids)), 'duplicate binding ids in terminal.json')
        for binding in actions:
            where = f"binding {binding['id']}"
            if isinstance(binding['command'], str):
                self.assertIn(binding['command'],
                              string_actions | set(allowed), where + ': unknown string action')
                continue
            action = binding['command']['action']
            properties = allowed.get(action)
            if properties is None:
                self.assertIn(action, string_actions, where + ': unknown action')
                self.assertEqual(set(binding['command']), {'action'}, where + ': string action with extra properties')
                continue
            for name, value in binding['command'].items():
                if name == 'action':
                    continue
                self.assertIn(name, properties, f'{where}: unexpected property {name}')
                constraint = properties[name]
                if isinstance(constraint, set):
                    self.assertIn(value, constraint, f'{where}: {name}={value!r} not in {sorted(constraint)}')
                elif isinstance(constraint, tuple):
                    self.assertIsInstance(value, constraint, f'{where}: {name}={value!r} has the wrong type')
                else:
                    self.assertIsInstance(value, constraint, f'{where}: {name}={value!r} has the wrong type')

    def test_terminal_malformed_settings_fail_before_fragment_write(self):
        path = self.root / "local/Microsoft/Windows Terminal/settings.json"
        path.parent.mkdir(parents=True)
        path.write_text('{"broken":')
        result = self.run_ps("Set-BootstrapTerminalProfile -Distro Ubuntu-24.04")
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(path.read_text(), '{"broken":')
        self.assertFalse((path.parent / "Fragments").exists())

    def test_terminal_ui_tabs_splits_and_shell_keys_use_bootstrap_defaults(self):
        path = self.root / 'local/Microsoft/Windows Terminal/settings.json'
        path.parent.mkdir(parents=True)
        path.write_text(json.dumps({
            'actions': [
                {'command': {'action':'newTab', 'profile':'cmd'}, 'keys':['alt+t', 'alt+f12']},
                {'command':'copy', 'keys':'ctrl+c'},
                {'command':'find', 'id':'User.KeepFind'}],
            'keybindings': [{'keys':'ctrl+shift+d', 'id':'Terminal.DuplicateTab'},
                            {'keys':'alt+f11', 'id':'User.KeepFind'}],
            'schemes':[{'name':'Personal', 'background':'#000000'}]}))
        cmd = 'Set-BootstrapTerminalProfile -Distro Ubuntu-24.04'
        result = self.run_ps(cmd)
        self.assertEqual(result.returncode, 0, result.stderr)
        actual = json.loads(path.read_text(encoding='utf-8-sig'))
        profile = next(p for p in actual['profiles']['list'] if p['guid'] == actual['defaultProfile'])
        self.assertEqual(profile['font']['size'], 14)
        self.assertEqual(profile['font']['weight'], 'medium')
        self.assertEqual(profile['colorScheme'], {'dark': 'Bootstrap Catppuccin Mocha', 'light': 'Bootstrap Catppuccin Latte Ink'})
        self.assertEqual(actual['theme'], 'Bootstrap Catppuccin Mocha')
        self.assertTrue(actual['alwaysShowTabs'])
        self.assertEqual(next(s for s in actual['schemes'] if s['name'] == profile['colorScheme']['dark'])['background'], '#1E1E2E')
        self.assertEqual(next(s for s in actual['schemes'] if s['name'] == profile['colorScheme']['light'])['background'], '#EFF1F5')
        self.assertIn({'name':'Personal', 'background':'#000000'}, actual['schemes'])
        bindings = {b['keys']: b['id'] for b in actual['keybindings']}
        actions = {a['id']: a['command'] for a in actual['actions'] if 'id' in a}
        self.assertEqual(actions[bindings['alt+shift+t']], {'action': 'sendInput', 'input': '\x1b[9999~'})
        self.assertIn('alt+d', bindings, 'Mac Cmd+D position maps to Windows Alt+D')
        self.assertEqual(actions[bindings['alt+t']], 'duplicateTab')
        for key, action in [('alt+n','newWindow'), ('ctrl+shift+1','newTab')]:
            command = actions[bindings[key]]
            self.assertEqual(command['action'], action)
            self.assertEqual(command['profile'], actual['defaultProfile'])
            self.assertNotIn('splitMode', command)
        self.assertEqual(actions[bindings['alt+d']]['split'], 'vertical')
        self.assertEqual(actions[bindings['alt+d']],
                         {'action': 'splitPane', 'split': 'vertical', 'splitMode': 'duplicate'})
        self.assertEqual(actions[bindings['alt+shift+d']]['split'], 'horizontal')
        self.assertEqual(actions[bindings['alt+shift+d']],
                         {'action': 'splitPane', 'split': 'horizontal', 'splitMode': 'duplicate'})
        self.assertEqual(bindings['ctrl+c'], 'unbound')
        self.assertEqual(bindings['ctrl+v'], 'unbound')
        # iTerm2 bootstrap parity (iterm2/lib/iterm_profile.py): move/rename
        # tabs, pane ordering and divider resize, clear scrollback, fullscreen
        # and the OMP composer chords.
        for key, action, extra in [('alt+shift+l', 'openTabRenamer', None),
                                   ('alt+shift+left', 'moveTab', {'direction': 'backward'}),
                                   ('alt+shift+right', 'moveTab', {'direction': 'forward'}),
                                   ('alt+[', 'moveFocus', {'direction': 'previousInOrder'}),
                                   ('alt+]', 'moveFocus', {'direction': 'nextInOrder'}),
                                   ('ctrl+alt+left', 'resizePane', {'direction': 'left'}),
                                   ('ctrl+alt+up', 'resizePane', {'direction': 'up'}),
                                   ('alt+k', 'clearBuffer', None),
                                   ('alt+enter', 'toggleFullscreen', None)]:
            command = actions[bindings[key]]
            if isinstance(command, str):
                self.assertEqual(command, action)  # Terminal's compact string form
            else:
                self.assertEqual(command['action'], action)
            if extra:
                for name, value in extra.items():
                    self.assertEqual(command[name], value)
        self.assertEqual(actions[bindings['alt+backspace']]['input'], '\u0015')
        self.assertEqual(actions[bindings['shift+enter']]['input'], '\u001b[13;2u')
        self.assertEqual(bindings['alt+f11'], 'User.KeepFind')
        self.assertTrue(any(a.get('keys') == ['alt+f12'] for a in actual['actions']))
        self.assertFalse(any('ctrl+c' in a.get('keys', []) for a in actual['actions']))
        profile.update(background='#FFFFFF', backgroundImage='C:/wallpaper.png')
        path.write_text(json.dumps(actual))
        self.assertNotEqual(self.run_ps(cmd+' -Status').returncode, 0)
        self.assertEqual(self.run_ps(cmd).returncode, 0)
        actual = json.loads(path.read_text(encoding='utf-8-sig'))
        self.assertNotIn('background', actual['profiles']['list'][0])
        self.assertNotIn('backgroundImage', actual['profiles']['list'][0])
        stamp = path.stat().st_mtime_ns
        self.assertEqual(self.run_ps(cmd).returncode, 0)
        self.assertEqual(path.stat().st_mtime_ns, stamp)
        self.assertEqual(self.run_ps(cmd+' -Status').returncode, 0)
        actual['keybindings'].append({'keys':'alt+t', 'id':'Terminal.DuplicateTab'})
        path.write_text(json.dumps(actual))
        self.assertNotEqual(self.run_ps(cmd+' -Status').returncode, 0)
        self.assertEqual(self.run_ps(cmd).returncode, 0)
        self.assertEqual(self.run_ps(cmd+' -Status').returncode, 0)

    def test_vscode_seeds_windows_defaults_once_and_preserves_keybindings(self):
        cmd = "Set-BootstrapVSCodeDefaults -RepoRoot $env:APP_REPO"
        result = self.run_ps(cmd)
        self.assertEqual(result.returncode, 0, result.stderr)
        path = self.root / "roaming/Code/User/settings.json"
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        self.assertNotIn("python.defaultInterpreterPath", data)
        self.assertNotIn("terminal.integrated.defaultProfile.osx", data)
        self.assertEqual(data["terminal.integrated.defaultProfile.linux"], "zsh")
        path.write_text('{"mine":true}')
        keys = path.parent / "keybindings.json"
        keys.write_text('[{"key":"mine"}]')
        self.assertEqual(self.run_ps(cmd).returncode, 0)
        self.assertEqual(path.read_text(), '{"mine":true}')
        self.assertEqual(keys.read_text(), '[{"key":"mine"}]')

    def test_vscode_back_binding_merges_backs_up_and_preserves_collisions(self):
        cmd = 'Set-BootstrapVSCodeKeybindings -RepoRoot $env:APP_REPO'
        path = self.root / 'roaming/Code/User/keybindings.json'
        self.assertEqual(self.run_ps(cmd + ' -DryRun').returncode, 0)
        self.assertFalse(path.exists())
        self.assertNotEqual(self.run_ps(cmd + ' -Status').returncode, 0)
        result = self.run_ps(cmd)
        self.assertEqual(result.returncode, 0, result.stderr)
        expected = {'key': 'alt+[', 'command': 'workbench.action.navigateBack', 'when': 'canNavigateBack'}
        managed = json.loads((ROOT / 'windows/vscode-keybindings.json').read_text())
        self.assertIn(expected, managed)
        self.assertEqual(json.loads(path.read_text()), managed)
        before = path.read_bytes()
        self.assertEqual(self.run_ps(cmd).returncode, 0)
        self.assertEqual(path.read_bytes(), before)
        self.assertFalse(list(path.parent.glob('keybindings.json.pre-bootstrap.*')))
        self.assertEqual(self.run_ps(cmd + ' -Status').returncode, 0)
        personal = '[\n // local shortcut\n {"key":"ctrl+alt+p","command":"personal.action"},\n]\n'
        path.write_text(personal)
        result = self.run_ps(cmd)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(path.read_text()), [
            {'key': 'ctrl+alt+p', 'command': 'personal.action'}, *managed])
        backups = list(path.parent.glob('keybindings.json.pre-bootstrap.*'))
        self.assertEqual(len(backups), 1)
        self.assertEqual(backups[0].read_text(), personal)
        for contents in ('[{"key":"ALT+[","command":"personal.back"}]', '{"not":"an array"}', 'bad json'):
            path.write_text(contents)
            result = self.run_ps(cmd)
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual(path.read_text(), contents)

    def test_vscode_forward_binding_upgrades_back_mapping_with_exact_backup(self):
        cmd = 'Set-BootstrapVSCodeKeybindings -RepoRoot $env:APP_REPO'
        path = self.root / 'roaming/Code/User/keybindings.json'
        path.parent.mkdir(parents=True)
        back = {'key': 'alt+[', 'command': 'workbench.action.navigateBack', 'when': 'canNavigateBack'}
        forward = {'key': 'alt+]', 'command': 'workbench.action.navigateForward', 'when': 'canNavigateForward'}
        original = json.dumps([back, {'key': 'ctrl+alt+p', 'command': 'personal.action'}])
        path.write_text(original)
        self.assertNotEqual(self.run_ps(cmd + ' -Status').returncode, 0)
        self.assertEqual(self.run_ps(cmd + ' -DryRun').returncode, 0)
        self.assertEqual(path.read_text(), original)
        result = self.run_ps(cmd)
        self.assertEqual(result.returncode, 0, result.stderr)
        actual = json.loads(path.read_text())
        self.assertIn(back, actual)
        self.assertIn(forward, actual)
        self.assertIn({'key': 'ctrl+alt+p', 'command': 'personal.action'}, actual)
        backups = list(path.parent.glob('keybindings.json.pre-bootstrap.*'))
        self.assertEqual(len(backups), 1)
        self.assertEqual(backups[0].read_text(), original)
        self.assertEqual(self.run_ps(cmd + ' -Status').returncode, 0)
        collision = json.dumps([back, {'key': 'alt+]', 'command': 'personal.forward'}])
        path.write_text(collision)
        self.assertNotEqual(self.run_ps(cmd).returncode, 0)
        self.assertEqual(path.read_text(), collision)

    @unittest.skipUnless(os.name == 'nt', 'Linux pwsh treats dotfiles as hidden: Get-Item without -Force misses home/.gitconfig')
    def test_native_git_include_keeps_identity_credentials_and_shared_file(self):
        path = self.root / "home/.gitconfig"
        path.write_text('[user]\n name = Native Person\n email = native@example.invalid\n[credential]\n helper = keep\n')
        shared = (ROOT / "git/gitconfig").read_bytes()
        cmd = "Set-BootstrapNativeGit -RepoRoot $env:APP_REPO"
        result = self.run_ps(cmd)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.run_ps(cmd).returncode, 0)
        for key, expected in [("user.name", "Native Person"), ("credential.helper", "keep")]:
            value = subprocess.check_output(["git", "config", "--file", str(path), "--get", key],
                                            env=self.env, text=True).strip()
            self.assertEqual(value, expected)
        includes = subprocess.check_output(["git", "config", "--file", str(path), "--get-all", "include.path"],
                                           env=self.env, text=True).splitlines()
        self.assertEqual(includes, [(ROOT / "git/gitconfig").as_posix()])
        self.assertEqual((ROOT / "git/gitconfig").read_bytes(), shared)

    def test_extension_failure_is_not_reported_as_success(self):
        stub = "function global:code { if ($args[0] -eq '--list-extensions') { 'ms-vscode-remote.remote-wsl'; $global:LASTEXITCODE=0 } else { $global:LASTEXITCODE=9 } }; "
        result = self.run_ps(stub + "Install-BootstrapVSCodeExtensions -RepoRoot $env:APP_REPO")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("extension", result.stderr.lower())
        result = self.run_ps(stub + "Install-BootstrapVSCodeExtensions -RepoRoot $env:APP_REPO -DryRun")
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_obsidian_plugin_version_requirement_is_enforced(self):
        result = self.run_ps("Assert-BootstrapObsidianVersion -RepoRoot $env:APP_REPO -InstalledVersion '1.0.0'")
        self.assertNotEqual(result.returncode, 0)
        result = self.run_ps("Assert-BootstrapObsidianVersion -RepoRoot $env:APP_REPO -InstalledVersion '99.0.0'")
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_obsidian_cli_requires_current_installer_even_with_older_plugins(self):
        manifest = self.root / 'minimum/obsidian/plugins/example/manifest.json'
        manifest.parent.mkdir(parents=True)
        manifest.write_text('{"minAppVersion":"1.0.0"}')
        self.env['MINIMUM_REPO'] = str(self.root / 'minimum')
        result = self.run_ps("Assert-BootstrapObsidianVersion -RepoRoot $env:MINIMUM_REPO -InstalledVersion '1.12.6'")
        self.assertNotEqual(result.returncode, 0)
        result = self.run_ps("Assert-BootstrapObsidianVersion -RepoRoot $env:MINIMUM_REPO -InstalledVersion '1.12.7'")
        self.assertEqual(result.returncode, 0, result.stderr)
        # Importer is excluded on Windows, so its 1.13 minimum cannot raise the
        # installer floor while any other plugin's can.
        importer = self.root / 'minimum/obsidian/plugins/obsidian-importer/manifest.json'
        importer.parent.mkdir(parents=True)
        importer.write_text('{"id":"obsidian-importer","minAppVersion":"1.13.0"}')
        result = self.run_ps("Assert-BootstrapObsidianVersion -RepoRoot $env:MINIMUM_REPO -InstalledVersion '1.12.7'")
        self.assertEqual(result.returncode, 0, result.stderr)
        other = self.root / 'minimum/obsidian/plugins/other/manifest.json'
        other.parent.mkdir(parents=True)
        other.write_text('{"id":"other","minAppVersion":"1.13.0"}')
        result = self.run_ps("Assert-BootstrapObsidianVersion -RepoRoot $env:MINIMUM_REPO -InstalledVersion '1.12.7'")
        self.assertNotEqual(result.returncode, 0)

    def test_extension_installer_false_success_is_detected(self):
        stub = "function global:code { if ($args[0] -eq '--list-extensions') { 'ms-vscode-remote.remote-wsl' }; $global:LASTEXITCODE=0 }; "
        result = self.run_ps(stub + "Install-BootstrapVSCodeExtensions -RepoRoot $env:APP_REPO")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("verification", result.stderr.lower())


if __name__ == "__main__":
    unittest.main()
