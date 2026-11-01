"""Signed-in native Codex SessionStart transport; explicit live invocation only."""
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path


@unittest.skipUnless(os.name == 'nt' and shutil.which('codex'), 'requires signed-in native Codex')
class CodexMemory(unittest.TestCase):
    def test_trusted_session_start_delivers_utf8_without_a_file_read(self):
        with tempfile.TemporaryDirectory(prefix='bootstrap codex memory ') as temporary:
            root = Path(temporary)
            memory = root / '.agent-local/memory.md'
            memory.parent.mkdir()
            marker = 'WINDOWS_CODEX_MEMORY café 日本語'
            memory.write_text(marker + '\n', encoding='utf-8')
            prompt = ('Without tools or file reads, print the complete WINDOWS_CODEX_MEMORY line '
                      'already supplied by SessionStart. If absent print ABSENT.')
            result = subprocess.run(['codex', 'exec', '--json', '--skip-git-repo-check', prompt],
                                    cwd=root, capture_output=True, encoding='utf-8', timeout=120)
            self.assertEqual(result.returncode, 0, result.stderr[-2000:])
            events = [json.loads(line) for line in result.stdout.splitlines() if line.startswith('{')]
            items = [event.get('item', {}) for event in events if event.get('type') == 'item.completed']
            self.assertFalse([item for item in items if item.get('type') == 'command_execution'])
            answers = [item.get('text', '') for item in items if item.get('type') == 'agent_message']
            self.assertTrue(any(marker in answer for answer in answers), answers)
