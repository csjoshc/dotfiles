"""Subdivide only the source subtree, forking its original session per cell."""
import os
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "herdr"))
import opencode_session_clone as factory
from herdr_backend import Client as HerdrClient
from herdr_backend import active as in_herdr


def grid(width, height):
    rows = max(1, min(2, height // 22))
    cols = max(1, width // 75)
    return min(cols, 8 // rows), rows


def fanout(argv, env):
    source = factory.ownership.source_pane(env)
    if in_herdr(env):
        width, height = HerdrClient(env).dimensions(source)
    else:
        width, height = map(int, factory.run(['tmux', 'display-message', '-p', '-t', source,
                                             '#{pane_width} #{pane_height}'], env).split())
    cols, rows = grid(width, height)
    if cols * rows <= 1:
        print('fanout: pane is already at the minimum readable size')
        return
    created = []

    def split(target, direction, percent):
        allocation = factory.clone(argv, dict(env, BOOTSTRAP_CLONE_DIRECTION=direction,
                                               BOOTSTRAP_CLONE_PERCENT=str(percent)),
                                   target=target, details=True)
        created.append(allocation)
        return allocation

    try:
        columns, rest = [None], None
        for remaining in range(cols, 1, -1):
            rest = split(rest, 'right', (remaining - 1) * 100 // remaining)
            columns.append(rest)
        if rows == 2:
            for column in columns:
                split(column, 'down', 50)
    except (OSError, ValueError, KeyError, subprocess.SubprocessError):
        complete = True
        for allocation in reversed(created):
            complete = factory.rollback_completed(allocation, env) and complete
        print('fanout-session: failed; ' + ('completed allocations rolled back' if complete
                                          else 'some completed allocations need review'), file=sys.stderr)
        raise
    print(f'fanout: created {len(created)} panes in a {cols}x{rows} grid')


if __name__ == '__main__':
    try:
        if sys.argv[1:2] == ['--has-explicit-session']:
            factory.ownership.explicit_session(sys.argv[2:])
        else:
            fanout(sys.argv[1:], dict(os.environ))
    except (OSError, ValueError, KeyError, subprocess.SubprocessError) as error:
        detail = str(error) if isinstance(error, ValueError) else type(error).__name__
        if sys.argv[1:2] != ['--has-explicit-session']:
            print('fanout-session: ' + detail, file=sys.stderr)
        sys.exit(1)
