#!/usr/bin/env python3
"""Render a raster image with SIXEL, or Kitty graphics in Herdr on WezTerm."""
import os
import re
import runpy
import select
import signal
import subprocess
import sys
import termios
import tty
from contextlib import contextmanager
from pathlib import Path


def render_image(target, cwd, watch=False):
    if not sys.stdout.isatty():
        raise ValueError('run in a terminal; image controls are not written to redirected output')
    if watch and not sys.stdin.isatty():
        raise ValueError('--watch requires terminal input; press q or Escape to exit')
    if watch and os.ttyname(sys.stdin.fileno()) != os.ttyname(sys.stdout.fileno()):
        raise ValueError('viewer output terminal does not match input')
    resolver = runpy.run_path(str(Path(__file__).resolve().parents[1] / 'herdr/open-image.py'))  # link-ok: the resolver lives with quick-select in herdr/
    image = resolver['resolve_image'](target, cwd)
    if watch:
        # Termination must unwind both the terminal and temporary pane option.
        def terminate(signum, frame):
            raise SystemExit(128 + signum)
        handlers = {sig: signal.getsignal(sig) for sig in (signal.SIGTERM, signal.SIGHUP)}
        try:
            for sig in handlers:
                signal.signal(sig, terminate)
            with image_transport() as passthrough:
                watch_image(image, passthrough)
        finally:
            for sig, handler in handlers.items():
                signal.signal(sig, handler)
    else:
        # Chafa 1.18 exits on Ctrl-C during its terminal probe with the tty still raw.
        original_tty = termios.tcgetattr(sys.stdout.fileno())
        try:
            encode_image(image)
        finally:
            termios.tcsetattr(sys.stdout.fileno(), termios.TCSADRAIN, original_tty)


def image_format():
    if (os.environ.get('HERDR_ENV') == '1' or os.environ.get('HERDR_SOCKET_PATH')
            or os.environ.get('TERM_PROGRAM') == 'herdr'):
        if os.environ.get('DOTFILES_HERDR_HOST') != 'wezterm':
            raise ValueError('Herdr inline images require a WezTerm host. '
                             'Use bootstrap-open-image <path> for an external viewer')
        return 'kitty'
    return 'sixels'


def encode_image(image, passthrough='none'):
    format_name = image_format()
    if format_name == 'kitty':
        passthrough = 'none'
    columns, rows = os.get_terminal_size(sys.stdout.fileno())
    size = f'{max(1, columns)}x{max(1, rows - 2)}'
    # The foreground viewer resends after resize. Its tmux transport also avoids
    # tmux 3.4's placeholder when ConPTY reports zero pixel/cell geometry.
    subprocess.run(['chafa', f'--format={format_name}', f'--passthrough={passthrough}', '--animate=off',
                    '--scale=max', '--size', size, '--', str(image)], check=True, timeout=15)


@contextmanager
def image_transport():
    """Temporarily allow viewer passthrough in the verified calling pane only."""
    if image_format() == 'kitty' or not os.environ.get('TMUX'):
        yield 'none'
        return
    pane = os.environ.get('TMUX_PANE', '')
    if not re.fullmatch(r'%\d+', pane):
        raise ValueError('tmux pane does not match the viewer terminal')
    actual = subprocess.check_output(['tmux', 'display-message', '-p', '-t', pane,
                                      '#{pane_id}\t#{pane_tty}'], text=True, timeout=3).strip()
    if actual != f'{pane}\t{os.ttyname(sys.stdin.fileno())}':
        raise ValueError('tmux pane does not match the viewer terminal')
    features = subprocess.check_output(['tmux', 'display-message', '-p', '-t', pane,
                                       '#{client_cell_width}|#{client_cell_height}|#{client_termfeatures}'],
                                      text=True, timeout=3).strip().split('|')
    if (len(features) == 3 and all(size.isdigit() and int(size) > 0 for size in features[:2])
            and 'sixel' in features[2].split(',')):
        yield 'none'
        return
    original = subprocess.check_output(['tmux', 'show-options', '-pqv', '-t', pane,
                                        'allow-passthrough'], text=True, timeout=3).strip()
    if original not in {'', 'on', 'off', 'all'}:
        raise ValueError('invalid pane allow-passthrough value')
    try:
        subprocess.run(['tmux', 'set-option', '-p', '-t', pane, 'allow-passthrough', 'on'],
                       check=True, timeout=3)
        yield 'tmux'
    finally:
        # Empty means inherited: remove our override rather than pinning its value.
        restore = ['-p', '-t', pane, 'allow-passthrough', original] if original else [
            '-pu', '-t', pane, 'allow-passthrough']
        subprocess.run(['tmux', 'set-option', *restore], check=True, timeout=3)


def watch_image(image, passthrough):
    """Wait for keys and resize signals without polling or losing wakeups."""
    input_fd = sys.stdin.fileno()
    original_tty = termios.tcgetattr(input_fd)
    original_handler = signal.getsignal(signal.SIGWINCH)
    resize_read, resize_write = os.pipe()
    original_wakeup = None
    alternate_screen = False
    try:
        os.set_blocking(resize_read, False)
        os.set_blocking(resize_write, False)
        signal.signal(signal.SIGWINCH, lambda signum, frame: None)
        original_wakeup = signal.set_wakeup_fd(resize_write)
        tty.setcbreak(input_fd)
        alternate_screen = True
        sys.stdout.write('\x1b[?1049h')
        sys.stdout.flush()
        redraw = True
        while True:
            if redraw:
                sys.stdout.write('\x1b[2J\x1b[H')
                sys.stdout.flush()
                encode_image(image, passthrough)
            ready, _, _ = select.select([input_fd, resize_read], [], [])
            if input_fd in ready:
                keys = os.read(input_fd, 1024)
                if not keys or b'q' in keys or b'\x1b' in keys:
                    break
            redraw = resize_read in ready
            if redraw:
                # Coalesce all resize notifications already queued while Chafa ran.
                while select.select([resize_read], [], [], 0)[0]:
                    os.read(resize_read, 4096)
    finally:
        if original_wakeup is not None:
            signal.set_wakeup_fd(original_wakeup)
        signal.signal(signal.SIGWINCH, original_handler)
        termios.tcsetattr(input_fd, termios.TCSADRAIN, original_tty)
        os.close(resize_read)
        os.close(resize_write)
        if alternate_screen:
            sys.stdout.write('\x1b[?1049l')
            sys.stdout.flush()


if __name__ == '__main__':
    try:
        arguments = sys.argv[1:]
        watch = bool(arguments and arguments[0] == '--watch')
        if watch:
            arguments = arguments[1:]
        if len(arguments) not in (1, 2):
            raise ValueError('usage: python3 bootstrap-inline-image [--watch] <path> [cwd]')
        render_image(arguments[0], arguments[1] if len(arguments) == 2 else os.getcwd(), watch=watch)
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        print(f'inline-image: {error}', file=sys.stderr)
        sys.exit(1)
    except KeyboardInterrupt:
        # Ctrl-C is a normal exit; render_image has already restored the terminal.
        sys.exit(130)
