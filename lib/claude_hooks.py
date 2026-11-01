#!/usr/bin/env python3
"""Merge notify hooks into Claude Code's settings.json for Mac and WSL.

Usage: claude_hooks.py SETTINGS NOTIFY STAMP DRY EVENT=STATE...
Adds only what is missing, keeps other hooks, backs the file up first.
"""
import json
import os
import shlex
import shutil
import sys
import tempfile
from pathlib import Path

# idle_prompt/auth_success/completion notifications do not request input.
# https://code.claude.com/docs/en/hooks#notification
NOTIFICATION_MATCHER = '^(permission_prompt|elicitation_dialog|elicitation_url_dialog|agent_needs_input)$'


def merge(data, notify, events):
    hooks = data.setdefault('hooks', {})
    for event, state in events:
        command = shlex.quote(notify) + ' ' + state
        groups = hooks.setdefault(event, [])
        managed = {'hooks': [{'type': 'command', 'command': command}]}
        if event == 'Notification':
            # An unmatched group would still flag idle_prompt. Take only our own hook out of it
            # (other tools' hooks stay put); a group left empty is dropped.
            for group in groups:
                if group.get('matcher') != NOTIFICATION_MATCHER:
                    group['hooks'] = [h for h in group.get('hooks', []) if h.get('command') != command]
            groups[:] = [g for g in groups if g.get('hooks')]
            managed['matcher'] = NOTIFICATION_MATCHER
            if not any(g.get('matcher') == NOTIFICATION_MATCHER
                       and any(h.get('command') == command for h in g.get('hooks', []))
                       for g in groups):
                groups.append(managed)
        # A user hook restricted to one tool cannot cover other permission prompts.
        elif not any(h.get('command') == command
                     and (event != 'PermissionRequest' or group.get('matcher') in (None, '', '*'))
                     for group in groups for h in group.get('hooks', [])):
            groups.append(managed)


def main(argv):
    settings, notify, stamp, dry, *pairs = argv
    settings = Path(settings)
    if not settings.exists():
        print(f'skip     {settings} does not exist yet; start Claude Code once, then run this again')
        return 0
    if settings.is_symlink():
        raise ValueError('refusing to edit symlinked Claude settings')
    data = json.loads(settings.read_text())
    before = json.dumps(data, sort_keys=True)
    merge(data, notify, [p.split('=', 1) for p in pairs])
    if before == json.dumps(data, sort_keys=True):
        print(f'ok       Claude notify hooks already in {settings}')
        return 0
    if dry == '1':
        print(f'[dry-run] would add the Claude notify hooks to {settings}')
        return 0
    backup = Path(f'{settings}.pre-bootstrap.{stamp}')
    if not backup.exists():
        shutil.copy2(settings, backup)
    fd, name = tempfile.mkstemp(dir=settings.parent, prefix='.settings-')
    try:
        with os.fdopen(fd, 'w') as f:
            json.dump(data, f, indent=2)
            f.write('\n')
        os.chmod(name, settings.stat().st_mode & 0o777)
        os.replace(name, settings)
    finally:
        if os.path.exists(name):
            os.unlink(name)
    print(f'hooks    added Claude notify hooks to {settings} (backup: {backup})')
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
