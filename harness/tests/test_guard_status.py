"""Status checks registrations without starting installed agents or user callbacks."""

import json
import os
from unittest import mock

import test_harness_guards
from guard_probe_common import isolated_env
from harness_case import HarnessCase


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

