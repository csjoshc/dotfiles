"""dt status never starts agents, even with unrelated callbacks installed."""
import json
import os
import shlex
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "harness/tests"))  # link-ok: HarnessCase and the guard fixture live with the harness tests
sys.path.insert(0, str(ROOT / "harness"))  # link-ok: harnesslib names the harness folder and probes this dt check drives
import test_harness_guards  # noqa: E402
from harness_case import HarnessCase  # noqa: E402
from harnesslib import HARNESS  # noqa: E402


class TestGuardStatus(HarnessCase):
    @pytest.mark.slow
    def test_status_never_starts_agents_even_with_unrelated_callbacks(self):
        test_harness_guards.SafetyTests.guard(self)
        (self.home / 'dotfiles').symlink_to(HARNESS.parent, target_is_directory=True)
        self.env['PATH'] = str(self.home / '.local/bin') + ':' + self.env['PATH']
        marker = self.home / 'agent-started'
        for name in ('claude', 'codex', 'omp', 'opencode'):
            self.install(name)
            (self.home / '.local/bin' / name).write_text(
                '#!/bin/sh\ntouch ' + shlex.quote(str(marker)) + '\nexit 7\n')
        self.settings({'hooks': {'SessionStart': [{'hooks': [
            {'type': 'command', 'command': 'touch ' + shlex.quote(str(marker))}]}]}})
        # dt skips the other platforms' components, so status would pass without running a check.
        if sys.platform == 'darwin':
            here = 'mac'
        elif sys.platform == 'linux' and not any(
                tag in os.uname().release.lower() for tag in ('microsoft', 'wsl')):
            here = 'linux'
        else:
            here = 'wsl'
        registry = json.loads((HARNESS / 'component.json').read_text())['components']
        component = next(c for c in registry
                         if c['id'] in ('harness', 'wsl-harness', 'linux-harness') and here in c['platforms'])
        profile = component['check'][component['check'].index('--profile') + 1]
        install = self.apply(*[f'{name}.{part}' for name in ('claude', 'codex', 'omp', 'opencode')
                               for part in ('gate', 'safety')], profile=profile)
        self.assertEqual(install.returncode, 0, install.stdout)
        original = (self.home / '.claude/settings.json').read_bytes()
        manifest = self.home / 'components.json'
        manifest.write_text(json.dumps({'components': [component]}))
        env = dict(self.env, DT_MANIFEST=str(manifest), DT_STATE=str(self.home / 'ledger.json'))
        result = subprocess.run([sys.executable, '-B', str(HARNESS.parent / 'utils/tools/dt.py'), '--json'],
                                env=env, text=True, capture_output=True, timeout=15)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        report = json.loads(result.stdout)['components'][0]
        self.assertEqual(report['id'], component['id'])
        self.assertIn('execution unverified', report['title'])
        self.assertFalse(marker.exists())
        for name in ('claude', 'codex', 'omp', 'opencode'):
            with self.subTest(name=name):
                broken = subprocess.run([sys.executable, '-B', str(HARNESS / f'{name}_probe.py')],
                                        env=self.env, text=True, capture_output=True, timeout=10)
                self.assertNotEqual(broken.returncode, 0, broken.stdout + broken.stderr)
                self.assertIn('DRIFT', broken.stdout)
                self.assertNotIn('skip:', broken.stdout)
                marker.unlink(missing_ok=True)
        self.assertEqual((self.home / '.claude/settings.json').read_bytes(), original)
        self.assertIn('SessionStart', json.loads(original)['hooks'])
