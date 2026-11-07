"""Install the local status mod through Claude's supported user-scope CLI."""
import json
import os
import re
import shutil
import subprocess
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import cast

root = Path(__file__).resolve().parent
binary = shutil.which('claude')
if not binary:
    print('Claude status mod: CLI absent; skipped')
    raise SystemExit(0)

def run(*args):
    result = subprocess.run([cast(str, binary), *args], capture_output=True, text=True, timeout=30)
    if result.returncode:
        raise RuntimeError(result.stderr or result.stdout)
    return result.stdout

version = re.search(r'\b(\d+)\.(\d+)\.(\d+)\b', run('--version'))
if not version or tuple(map(int, version.groups())) < (2, 1, 287):
    print('Claude status mod: requires Claude 2.1.287 or later; skipped')
    raise SystemExit(0)
identifier = 'bootstrap-status@bootstrap-local'
expected_version = json.loads((root / '.claude-plugin/plugin.json').read_text())['version']
for entry in json.loads(run('plugin', 'list', '--json')):
    if entry.get('id') != identifier or entry.get('scope') != 'user':
        continue
    if not entry.get('enabled'):
        print('Claude status mod: personal disabled preference preserved')
        raise SystemExit(0)
    if Path(entry.get('readFromFolder', '')).resolve() != root:
        raise RuntimeError('Claude status mod identity is owned by another source; preserved')
    # Local plugins execute readFromFolder directly. Claude keeps the original
    # cache version after that folder changes, reporting its live manifest as
    # folderVersion. Ownership was checked above before trusting this value.
    if entry.get('folderVersion', entry.get('version')) == expected_version:
        print('Claude status mod: already installed; config preserved')
        raise SystemExit(0)

config = Path(os.environ.get('CLAUDE_CONFIG_DIR', str(Path.home() / '.claude')))
paths = [config / 'settings.json', config / 'plugins/known_marketplaces.json',
         config / 'plugins/installed_plugins.json']
originals = {}
stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
# The marketplace name is global to the user. Never replace a personal source
# merely because this plugin has not yet been installed from it.
for path in paths[:2]:
    if path.is_symlink():
        raise RuntimeError('Claude plugin config is symlinked; preserved: ' + str(path))
    if not path.exists():
        continue
    data = json.loads(path.read_text())
    marketplaces = data.get('extraKnownMarketplaces', {}) if path.name == 'settings.json' else data
    if 'bootstrap-local' in marketplaces:
        source = marketplaces['bootstrap-local'].get('source', {})
        if source.get('source') != 'directory' or Path(source.get('path', '')).resolve() != root:
            raise RuntimeError('Claude marketplace name is owned by another source; preserved')
for path in paths:
    if path.is_symlink():
        raise RuntimeError('Claude plugin config is symlinked; preserved: ' + str(path))
    if not path.exists():
        continue
    before = path.read_bytes()
    originals[path] = (json.loads(before), path.stat().st_mode & 0o777)
    backup = Path(str(path) + '.pre-bootstrap-status-' + stamp)
    with backup.open('xb') as stream:
        os.fchmod(stream.fileno(), 0o600)
        stream.write(before)
    assert backup.read_bytes() == before
    print('Claude status mod backup:', backup)

run('plugin', 'install', 'bootstrap-status', '--marketplace', str(root), '--scope', 'user', '--json')
for path, (before, mode) in originals.items():
    installed_bytes = path.read_bytes()
    after = json.loads(installed_bytes)
    # Claude rewrites settings through its schema, dropping unrecognized personal
    # fields. Restore missing fields from the exact snapshot; reject changed
    # existing values rather than silently accepting unrelated CLI mutations.
    if path.name == 'settings.json':
        repaired = False
        for key, value in before.items():
            if key not in after:
                after[key] = value
                repaired = True
            elif key in ('enabledPlugins', 'extraKnownMarketplaces'):
                for name, entry in value.items():
                    if name not in (identifier, 'bootstrap-local') and name not in after[key]:
                        after[key][name] = entry
                        repaired = True
        if repaired:
            descriptor, temporary = tempfile.mkstemp(prefix='.bootstrap-status-', dir=path.parent)
            try:
                with os.fdopen(descriptor, 'w') as text:
                    os.fchmod(text.fileno(), mode)
                    json.dump(after, text, indent=2)
                    text.write('\n')
                if path.is_symlink() or path.read_bytes() != installed_bytes:
                    raise RuntimeError('Claude settings changed during preservation; retry')
                os.replace(temporary, path)
            finally:
                if os.path.exists(temporary):
                    os.unlink(temporary)
    for key, value in before.items():
        if path.name == 'settings.json' and key in ('enabledPlugins', 'extraKnownMarketplaces'):
            for name, entry in value.items():
                if name not in (identifier, 'bootstrap-local'):
                    assert after[key][name] == entry, 'personal plugin setting changed'
        elif path.name == 'known_marketplaces.json' and key == 'bootstrap-local':
            continue
        elif path.name == 'installed_plugins.json' and key == 'plugins':
            for name, entry in value.items():
                if name != identifier:
                    assert after[key][name] == entry, 'another installed plugin changed'
        else:
            assert after[key] == value, 'unrelated Claude configuration changed'
    path.chmod(mode)
print('Claude status mod: installed local user plugin')
