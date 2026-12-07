"""Resolve real files, then record the editor boundary without opening a GUI."""
import json
import os
import runpy
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.parse import quote

ROOT = Path(__file__).resolve().parents[2]
HELPER = ROOT / 'herdr/open-file.py'  # link-ok: the open-* helpers live with quick-select in herdr/


class OpenFileTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix='bootstrap open file ')
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.log = self.root / 'editor.json'
        self.bin = self.root / 'bin'
        self.bin.mkdir()
        editor = self.bin / 'code'
        editor.write_text('#!/usr/bin/python3\nimport json, os, sys\n'
                          'open(os.environ["EDITOR_LOG"], "w").write(json.dumps(sys.argv[1:]))\n')
        editor.chmod(0o755)
        self.env = dict(os.environ, PATH=str(self.bin) + ':/usr/bin:/bin',
                        EDITOR_LOG=str(self.log), WSL_DISTRO_NAME='BootstrapTest', HOME=str(self.root))

    def run_open(self, target, cwd=None):
        return subprocess.run(['python3', str(HELPER), target, str(cwd or self.root)],
                              env=self.env, text=True, capture_output=True)

    def test_relative_file_location_is_one_literal_editor_argument(self):
        target = self.root / 'src' / 'a $(touch BAD); file.py'
        target.parent.mkdir()
        target.write_text('print(1)\n')
        result = self.run_open('src/a $(touch BAD); file.py:12:3')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(self.log.read_text()),
                         ['--remote', 'wsl+BootstrapTest', '--goto', str(target) + ':12:3'])
        self.assertFalse((self.root / 'BAD').exists())

    @unittest.skipUnless(shutil.which('wslpath'), 'requires real WSL wslpath')
    def test_windows_drive_path_uses_real_wslpath_before_editor_dispatch(self):
        windows = subprocess.check_output(['wslpath', '-w', str(ROOT / 'linux/zshrc')], text=True).strip()
        if windows.startswith('\\\\'):
            self.env['WSL_DISTRO_NAME'] = os.environ['WSL_DISTRO_NAME']
        result = self.run_open(windows + ':7')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(self.log.read_text()),
                         ['--remote', 'wsl+' + self.env['WSL_DISTRO_NAME'], '--goto', str(ROOT / 'linux/zshrc') + ':7'])

    def test_windows_drive_path_resolves_through_the_windows_adapter(self):
        target = (self.root / 'src' / 'main.py').resolve()
        target.parent.mkdir()
        target.write_text('pass\n')
        helper = runpy.run_path(str(HELPER))
        windows = {r'C:\src\main.py': str(target)}
        with patch.object(sys.modules['windows_interop'], 'linux_path',
                          side_effect=lambda value: windows.get(value, '/missing')) as convert:
            self.assertEqual(helper['resolve_target'](r'C:\src\main.py:7', str(self.root)), (target, ':7'))
        self.assertEqual([call.args for call in convert.call_args_list],
                         [(r'C:\src\main.py:7',), (r'C:\src\main.py',)])

    def test_home_directory_and_literal_colon_filename(self):
        target = self.root / 'notes:42'
        target.write_text('literal colon\n')
        result = self.run_open('~/notes:42')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(self.log.read_text()),
                         ['--remote', 'wsl+BootstrapTest', '--file-uri',
                          'vscode-remote://wsl+BootstrapTest' + quote(str(target))])
        result = self.run_open('.')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(self.log.read_text()),
                         ['--remote', 'wsl+BootstrapTest', '--folder-uri',
                          'vscode-remote://wsl+BootstrapTest' + quote(str(self.root))])

    def test_extensionless_file_and_dotted_folder_do_not_use_editor_guessing(self):
        for name, kind in (('Dockerfile', 'file'), ('folder.with.dots', 'folder')):
            target = self.root / name
            target.write_text('test\n') if kind == 'file' else target.mkdir()
            result = self.run_open(name)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(json.loads(self.log.read_text()),
                             ['--remote', 'wsl+BootstrapTest', '--' + kind + '-uri',
                              'vscode-remote://wsl+BootstrapTest' + quote(str(target))])

    def test_missing_control_and_invalid_line_targets_do_not_launch_editor(self):
        (self.root / 'a.py').write_text('pass\n')
        for target in ('missing.py:12', 'https://example.invalid:80', 'a.py:0',
                       'a.py:2:0', 'a.py\n:12', 'a.py\x1b:12'):
            with self.subTest(target=target):
                result = self.run_open(target)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn('open-file:', result.stderr)
                self.assertFalse(self.log.exists())


if __name__ == '__main__':
    unittest.main()
