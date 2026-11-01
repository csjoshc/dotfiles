"""Human keyboard acceptance: run with python3 in a Windows Terminal WSL pane.

No injected keys or wt.exe split commands: the operator presses Alt+D.
The second invocation proves a distinct pane session; the operator confirms
the chord and layout. Evidence lives under ignored .plan/live/.
"""
import argparse
import json
import os
import shlex
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def pane():
    if sys.platform != 'linux' or not sys.stdin.isatty() or os.environ.get('TMUX'):
        raise SystemExit('Run directly in a Windows Terminal WSL shell, outside tmux.')
    result = {key: os.environ.get(key) for key in ('WT_SESSION', 'WT_PROFILE_ID')}
    if not all(result.values()):
        raise SystemExit('WT_SESSION and WT_PROFILE_ID are required; use the Bootstrap WSL profile.')
    result['tty'] = os.ttyname(sys.stdin.fileno())
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--probe', type=Path, help='Evidence file printed by the first invocation')
    args = parser.parse_args()
    current = pane()
    if args.probe:
        path = args.probe
        evidence = json.loads(path.read_text())
        if evidence['status'] != 'pending':
            raise SystemExit('This test was already completed; start a fresh run.')
        original = evidence['original']
        if current['WT_SESSION'] == original['WT_SESSION'] or current['tty'] == original['tty']:
            raise SystemExit('FAIL: probe must run in the new pane, not the original pane.')
        if current['WT_PROFILE_ID'] != original['WT_PROFILE_ID']:
            raise SystemExit('FAIL: the new pane uses a different profile.')
        answer = input('Did pressing Alt+D once create exactly one pane to the RIGHT '
                       'in the SAME tab, with both shells usable? Type yes to attest: ')
        evidence.update(status='pass' if answer.strip().lower() == 'yes' else 'fail',
                        new_pane=current, completed_at=datetime.now(timezone.utc).isoformat(),
                        operator_confirmed=answer.strip().lower() == 'yes')
        path.write_text(json.dumps(evidence, indent=2) + '\n')
        print(f"{evidence['status'].upper()}: {path}")
        return 0 if evidence['status'] == 'pass' else 1

    config = json.loads((ROOT / 'windows/terminal.json').read_text())
    binding = next(b for b in config['bindings'] if b['id'] == 'Bootstrap.SplitRight')
    if binding['keys'] != 'alt+d':
        raise SystemExit('FAIL: repo does not bind SplitRight to Alt+D.')
    path = ROOT / '.plan/live' / f'terminal-alt-d-{uuid.uuid4().hex}.json'
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(dict(status='pending', chord='alt+d', original=current,
                                   started_at=datetime.now(timezone.utc).isoformat()), indent=2) + '\n')
    print('Press Alt+D once. In the new RIGHT pane, run this command:')
    print(shlex.join(['python3', str(Path(__file__).resolve()), '--probe', str(path)]))
    print('If no pane opens, report the failure; do not use another shortcut or wt.exe.')
    return 0


if __name__ == '__main__':
    sys.exit(main())
