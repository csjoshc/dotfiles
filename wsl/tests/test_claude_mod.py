"""Status mod scopes interrupted/empty main turns and preserves literal argv."""
import json
import os
import runpy
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
INSTALL = ROOT / 'wsl/claude-status/install.py'
IDENTIFIER = 'bootstrap-status@bootstrap-local'
VERSION = json.loads((INSTALL.parent / '.claude-plugin/plugin.json').read_text())['version']


class ClaudeModInstallTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix='bootstrap mod installer ')
        self.addCleanup(temporary.cleanup)
        self.config = Path(temporary.name) / 'config'
        self.config.mkdir()
        self.settings = self.config / 'settings.json'
        self.original = {'theme': 'keep', 'hooks': {'Stop': []},
                         'enabledPlugins': {'personal@other': False}}
        self.settings.write_text(json.dumps(self.original))
        self.settings.chmod(0o640)
        self.entries, self.installs = [], 0

    def cli(self, argv, **_kwargs):
        args = argv[1:]
        output = ''
        if args == ['--version']:
            output = '2.1.308 (Claude Code)'
        elif args == ['plugin', 'list', '--json']:
            output = json.dumps(self.entries)
        else:
            self.assertEqual(args, ['plugin', 'install', 'bootstrap-status', '--marketplace',
                                    str(INSTALL.parent), '--scope', 'user', '--json'])
            self.installs += 1
            data = json.loads(self.settings.read_text())
            data.pop('theme')  # Real native installer drops unknown settings keys.
            data['enabledPlugins'][IDENTIFIER] = True
            self.settings.write_text(json.dumps(data))
            self.entries = [{'id': IDENTIFIER, 'scope': 'user', 'enabled': True,
                             'readFromFolder': str(INSTALL.parent), 'version': VERSION}]
        return subprocess.CompletedProcess(argv, 0, output, '')

    def install(self):
        with patch.dict(os.environ, {'CLAUDE_CONFIG_DIR': str(self.config)}), \
                patch('shutil.which', return_value='/private/claude'), \
                patch('subprocess.run', side_effect=self.cli):
            try:
                runpy.run_path(str(INSTALL))
            except SystemExit as error:
                self.assertEqual(error.code, 0)

    def test_preserves_fields_modes_exact_backup_and_idempotence(self):
        original_bytes = self.settings.read_bytes()
        self.install()
        expected = json.loads(original_bytes)
        expected['enabledPlugins'][IDENTIFIER] = True
        self.assertEqual(json.loads(self.settings.read_text()), expected)
        self.assertEqual(self.settings.stat().st_mode & 0o777, 0o640)
        backups = list(self.config.glob('settings.json.pre-bootstrap-status-*'))
        self.assertEqual(len(backups), 1)
        self.assertEqual(backups[0].read_bytes(), original_bytes)
        self.assertEqual(backups[0].stat().st_mode & 0o777, 0o600)
        after = self.settings.read_bytes()
        self.install()
        self.assertEqual(self.installs, 1)
        self.assertEqual(self.settings.read_bytes(), after)
        self.assertEqual(list(self.config.glob('settings.json.pre-bootstrap-status-*')), backups)

    def test_disabled_user_plugin_is_preserved(self):
        self.entries = [{'id': IDENTIFIER, 'scope': 'user', 'enabled': False}]
        before = self.settings.read_bytes()
        self.install()
        self.assertEqual(self.settings.read_bytes(), before)
        self.assertEqual(self.installs, 0)

    def test_current_linked_folder_does_not_reinstall_an_old_cache_version(self):
        self.entries = [{'id': IDENTIFIER, 'scope': 'user', 'enabled': True,
                         'readFromFolder': str(INSTALL.parent),
                         'version': '0.0.1', 'folderVersion': VERSION}]
        before = self.settings.read_bytes()
        self.install()
        self.assertEqual(self.installs, 0, 'linked source version is already current')
        self.assertEqual(self.settings.read_bytes(), before)
        self.assertEqual(list(self.config.glob('settings.json.pre-bootstrap-status-*')), [])

    def test_foreign_marketplace_source_is_preserved(self):
        data = dict(self.original, extraKnownMarketplaces={
            'bootstrap-local': {'source': {'source': 'github', 'repo': 'personal/plugin'}}})
        self.settings.write_text(json.dumps(data))
        before = self.settings.read_bytes()
        with self.assertRaisesRegex(RuntimeError, 'owned by another source'):
            self.install()
        self.assertEqual(self.settings.read_bytes(), before)
        self.assertEqual(self.installs, 0)


class ClaudeModTests(unittest.TestCase):
    def test_abort_empty_scope_pass_through_and_literal_notifier_argv(self):
        node = shutil.which('node')
        if not node:
            self.skipTest('requires Linux Node.js from the configured zsh environment')
        script = '''
import assert from 'node:assert/strict';
const {register} = await import(process.env.TEST_MODULE);
const handlers = new Map();
register((event, handler) => handlers.set(event, handler));
assert.deepEqual([...handlers.keys()], ['turn.complete']);
const handle = handlers.get('turn.complete');
for (const event of [
  {isAborted:false,reason:'answer',answer:'completed'},
  {isAborted:true,agentId:'child'}, {isAborted:true},
  {isAborted:false,reason:'answer',answer:''},
  {isAborted:false,reason:'answer',answer:'',agentId:'child'},
  {isAborted:false,reason:'error',answer:''},
  {isAborted:false,reason:'refusal',answer:''}
]) {
  const calls = []; let nextCalls = 0; const marker = {};
  const api = {env:{get:async name => {assert.equal(name,'HOME');return '/private/home with spaces';}},
               process:{run:async argv => {calls.push(argv);return {exitCode:0};}}};
  const result = await handle(api,event,async value => {
    nextCalls++; assert.equal(value,event); return marker;
  });
  assert.equal(result,marker); assert.equal(nextCalls,1);
  const clear = !event.agentId && (event.isAborted || (event.reason==='answer' && event.answer===''));
  assert.deepEqual(calls,clear
    ? [['/private/home with spaces/.local/bin/bootstrap-notify','clear']] : []);
}
'''
        env = dict(os.environ, TEST_MODULE=(ROOT / 'wsl/claude-status/hooks/register.js').as_uri())
        result = subprocess.run([node, '--input-type=module', '-e', script], env=env,
                                capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


if __name__ == '__main__':
    unittest.main()
