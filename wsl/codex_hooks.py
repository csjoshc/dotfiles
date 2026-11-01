"""Merge user-scoped Codex lifecycle hooks without changing trust or daemon mode."""
import json
import os
import shlex
import sys
import tempfile
import tomllib
from pathlib import Path

EVENTS = {'UserPromptSubmit': 5, 'Interrupt': 3, 'Stop': 5, 'PermissionRequest': 5}


def install(settings, callback, stamp, dry=False, events=None):
    settings, callback = Path(settings), Path(callback)
    selected = tuple(EVENTS) if events is None else tuple(events)
    if not selected or not set(selected) <= set(EVENTS):
        raise ValueError('unsupported Codex hook event')
    if not settings.parent.is_dir():
        print('Codex hooks: profile absent; skipped')
        return
    if settings.is_symlink():
        raise ValueError('symlinked Codex hook source preserved')
    config = settings.parent / 'config.toml'
    if not settings.exists() and config.is_file() and 'hooks' in tomllib.loads(config.read_text()):
        print('Codex hooks: existing inline source preserved; separate JSON source not added')
        return
    before = settings.read_bytes() if settings.exists() else None
    data = json.loads(before) if before is not None else {}
    if not isinstance(data, dict) or not isinstance(data.get('hooks', {}), dict):
        raise ValueError('invalid Codex hook source preserved')
    command = 'python3 ' + shlex.quote(str(callback))
    changed = False
    for event in selected:
        groups = data.setdefault('hooks', {}).setdefault(event, [])
        if not isinstance(groups, list):
            raise ValueError('invalid Codex hook groups preserved')
        if any(h.get('command') == command for group in groups for h in group.get('hooks', [])):
            continue
        groups.append({'hooks': [{'type': 'command', 'command': command, 'timeout': EVENTS[event]}]})
        changed = True
    if not changed:
        print('Codex hooks already configured; source preserved')
        return
    if dry:
        print('Codex hooks: dry run; source preserved')
        return
    mode = settings.stat().st_mode & 0o777 if before is not None else 0o600
    if before is not None:
        backup = Path(str(settings) + '.pre-bootstrap.' + stamp)
        with backup.open('xb') as stream:
            os.fchmod(stream.fileno(), 0o600)
            stream.write(before)
        assert backup.read_bytes() == before
    descriptor, temporary = tempfile.mkstemp(prefix='.codex-hooks-', dir=settings.parent)
    try:
        with os.fdopen(descriptor, 'w') as stream:
            os.fchmod(stream.fileno(), mode)
            json.dump(data, stream, indent=2)
            stream.write('\n')
            stream.flush()
            os.fsync(stream.fileno())
        if settings.is_symlink() or (settings.read_bytes() if settings.exists() else None) != before:
            raise ValueError('Codex hooks changed during merge; preserved')
        os.replace(temporary, settings)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)
    print('Codex hooks configured; exact-definition /hooks trust required; verified --no-daemon tmux TUIs only')


if __name__ == '__main__':
    install(sys.argv[1], sys.argv[2], sys.argv[3], dry=bool(int(sys.argv[4])))
