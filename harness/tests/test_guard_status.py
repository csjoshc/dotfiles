"""Status checks registrations without starting installed agents or user callbacks."""

import json
import os
import shlex
import subprocess
import sys
from unittest import mock

import pytest
import test_harness_guards
from guard_probe_common import isolated_env
from harness_case import HarnessCase
from harnesslib import HARNESS


class TestGuardStatus(HarnessCase):
    def test_selecting_default_omp_leaves_named_profiles_untouched(self):
        test_harness_guards.SafetyTests.guard(self)
        self.install('omp')
        stale = self.home / '.omp/profiles/work/agent'
        self.env['OMP_PROFILE'] = 'default'
        result = self.apply('omp.gate', 'omp.safety', profile='wsl')
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertTrue((self.home / '.omp/agent/extensions/merge-gate.ts').is_symlink())
        self.assertFalse(stale.exists())

    def test_isolated_profile_excludes_callbacks_settings_and_credentials(self):
        test_harness_guards.SafetyTests.guard(self)
        self.settings({'hooks': {'SessionStart': [{'hooks': [{'type': 'command', 'command': 'exit 7'}]}]},
                       'env': {'NODE_OPTIONS': '--require /unwanted'}})
        scratch = self.home / 'isolated'
        scratch.mkdir()
        poison = dict(self.env, ANTHROPIC_API_KEY='private-fixture', OPENAI_API_KEY='private-fixture',
                      NODE_OPTIONS='--require /unwanted', BASH_ENV='/unwanted',
                      OPENCODE_CONFIG='/unwanted', OPENCODE_CONFIG_DIR='/unwanted',
                      OPENCODE_CONFIG_CONTENT='{"mcp":{"unwanted":{}}}',
                      OMP_PROFILE='work', GIT_DIR='/unwanted')
        with mock.patch.dict(os.environ, poison, clear=True):
            env = isolated_env(scratch, 'claude')
        for key in poison:
            if key not in self.env:
                self.assertNotIn(key, env)
        settings = json.loads((scratch / 'home/.claude/settings.json').read_text())
        # The safety part registers its own SessionStart check; the caller's hook stays out.
        self.assertEqual(set(settings['hooks']), {'PreToolUse', 'SessionStart'})
        self.assertNotIn('exit 7', json.dumps(settings))
        self.assertNotIn('env', settings)
        self.assertFalse((scratch / 'home/.claude/.credentials.json').exists())

    def test_named_omp_profile_is_repaired_in_its_own_directory(self):
        test_harness_guards.SafetyTests.guard(self)
        self.install('omp')
        self.env['OMP_PROFILE'] = 'work'
        installed = self.apply('omp.gate', 'omp.safety', profile='wsl')
        self.assertEqual(installed.returncode, 0, installed.stdout)
        selected = self.home / '.omp/profiles/work/agent/extensions'
        self.assertTrue((selected / 'merge-gate.ts').is_symlink())
        self.assertTrue((selected / 'cc-safety-net.js').is_symlink())
        self.assertFalse((self.home / '.omp/agent').exists())

    def test_custom_omp_pack_directory_is_rejected_without_writes(self):
        self.install('omp')
        self.pack_profiles({'omp': ['~/.old-omp']})
        result = self.apply('omp.gate', profile='wsl')
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn('standard OMP profile', result.stdout)
        self.assertFalse((self.home / '.old-omp').exists())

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
