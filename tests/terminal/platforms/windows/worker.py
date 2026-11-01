"""Windows/WSL raw PTY recorder. Imported by no portable assertion module."""
import argparse
import json
import os
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from assertions.review import valid_receipt
from fixtures.image import create_image
from fixtures.receipts import write_receipt

REPO = Path(__file__).resolve().parents[4]


def render_fixture(directory):
    """Run the configured production renderer on the worker's actual WSL PTY."""
    image, digest = create_image(directory)
    os.write(1, b'\x1b[2J\x1b[H')
    renderer = REPO / 'wsl/inline-image.py'
    result = subprocess.run([sys.executable, str(renderer), str(image)], check=False, timeout=20)
    return dict(returncode=result.returncode, sha256=digest)


def worker(directory, label, nonce):
    # Imported only in the WSL worker, so offline review also works on Windows.
    import select
    import termios
    import tty
    if sys.platform != 'linux' or not sys.stdin.isatty() or os.environ.get('TMUX'):
        raise ValueError('Worker requires a direct WSL tty outside tmux')
    if label not in {'source', 'right', 'down', 'tab', 'moved'} or not nonce.isalnum():
        raise ValueError('Invalid worker identity')
    directory = directory.resolve(strict=True)
    request = json.loads((directory / 'request.json').read_text(encoding='utf-8'))
    if request['nonce'] != nonce:
        raise ValueError('Wrong run nonce')
    frontend = request['frontend']
    if frontend not in {'Terminal', 'WezTerm'}:
        raise ValueError('Unknown frontend')
    session = os.environ.get('WEZTERM_PANE' if frontend == 'WezTerm' else 'WT_SESSION')
    profile = os.environ.get('WEZTERM_WSL_BRIDGE' if frontend == 'WezTerm' else 'WT_PROFILE_ID')
    value = dict(nonce=nonce, label=label, pane_session=session,
                 profile=profile, tty=os.ttyname(0),
                 pid=os.getpid(), cwd=os.getcwd(), data_hex='',
                 started_at=datetime.now(timezone.utc).isoformat())
    size = os.get_terminal_size(0)
    value.update(columns=size.columns, rows=size.lines)
    if not valid_receipt(value, nonce, request['profile'], frontend):
        raise ValueError('Worker is not in the requested frontend/profile')
    path = directory / (label + '.json')
    if path.exists():
        raise ValueError('Worker label already used; start a fresh run')
    previous = termios.tcgetattr(0)
    captured = bytearray()
    try:
        tty.setraw(0)
        # Cursor stays at the end of this exact line for the keyboard-copy check.
        os.write(1, ('\x1b[?2004h\x1b[2J\x1b[HUAT_' + nonce).encode())
        write_receipt(path, value)
        deadline = time.monotonic() + 300
        while time.monotonic() < deadline and not (directory / 'STOP').exists():
            if label == 'moved' and 'image' not in value and (directory / 'RENDER_IMAGE').exists():
                value['image'] = render_fixture(directory)
                write_receipt(path, value)
            status_request = directory / 'AGENT_STATUS'
            if label == 'moved' and status_request.exists():
                state = status_request.read_text(encoding='utf-8-sig').strip()
                if state not in {'processing', 'waiting', 'clear'}:
                    raise ValueError('Unexpected UAT agent status')
                if value.get('agent_status', {}).get('state') != state:
                    import subprocess
                    hook = REPO / 'wsl/notify.sh'
                    result = subprocess.run(['bash', str(hook), state], check=False, timeout=15,
                                            env=dict(os.environ, BOOTSTRAP_AGENT_NAME='UAT'))
                    value['agent_status'] = dict(state=state, returncode=result.returncode)
                    value['notification_route'] = {key: os.environ.get(key) for key in (
                        'WEZTERM_PANE', 'WEZTERM_AGENT_STATUS_DIR', 'WEZTERM_WSL_BRIDGE',
                        'WT_SESSION', 'BOOTSTRAP_TERMINAL_TARGET', 'TMUX_PANE')}
                    write_receipt(path, value)
            size = os.get_terminal_size(0)
            if [size.columns, size.lines] != [value['columns'], value['rows']]:
                value.update(columns=size.columns, rows=size.lines)
                write_receipt(path, value)
            if select.select([0], [], [], .1)[0]:
                block = os.read(0, 4096)
                if not block:
                    break
                captured.extend(block)
                if len(captured) > 65536:
                    raise ValueError('Unexpected input volume; aborting worker')
                value['data_hex'] = captured.hex()
                write_receipt(path, value)
    finally:
        os.write(1, b'\x1b[?2004l\r\nUAT worker stopped.\r\n')
        termios.tcsetattr(0, termios.TCSANOW, previous)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--worker', type=Path, required=True)
    parser.add_argument('--label', required=True)
    parser.add_argument('--nonce', required=True)
    args = parser.parse_args()
    worker(args.worker, args.label, args.nonce)
