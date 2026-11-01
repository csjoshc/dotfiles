"""Installed native PowerShell memory callback, including non-UTF-8 console hosts."""
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path


@unittest.skipUnless(os.name == 'nt' and shutil.which('pwsh'), 'requires native Windows PowerShell')
class NativeMemory(unittest.TestCase):
    def test_existing_app_can_launch_the_installed_browser_from_a_fresh_shell(self):
        binary = str(Path.home() / '.local/bin')
        environment = dict(os.environ)
        environment['PATH'] = ';'.join(part for part in environment['PATH'].split(';')
                                       if os.path.normcase(os.path.normpath(part)) !=
                                       os.path.normcase(os.path.normpath(binary)))
        result = subprocess.run(['pwsh', '-NoLogo', '-Command', 'agent-browser --version'],
                                env=environment, capture_output=True, encoding='utf-8', timeout=15)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('agent-browser', result.stdout)

    def test_session_start_preserves_utf8_and_reads_only_the_current_directory(self):
        with tempfile.TemporaryDirectory(prefix='bootstrap memory ') as temporary:
            root = Path(temporary)
            memory = root / '.agent-local/memory.md'
            memory.parent.mkdir()
            marker = 'WINDOWS_MEMORY_RUNTIME café 日本語'
            memory.write_text(marker + '\n', encoding='utf-8')
            child = root / 'child'
            child.mkdir()
            command = '[Console]::OutputEncoding = [Text.Encoding]::ASCII; agent-memory-context'

            def read(cwd):
                return subprocess.run(['pwsh', '-NoLogo', '-Command', command], cwd=cwd,
                                      capture_output=True, encoding='utf-8', timeout=15)

            loaded = read(root)
            self.assertEqual(loaded.returncode, 0, loaded.stderr)
            self.assertIn(marker, loaded.stdout)
            absent = read(child)
            self.assertEqual(absent.returncode, 0, absent.stderr)
            self.assertEqual(absent.stdout, '', 'must not load parent memory')
