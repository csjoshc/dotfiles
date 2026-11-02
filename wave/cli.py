"""Explicit native Wave operations; shell creation can change foreground focus."""

import argparse
import json
import subprocess
import sys

import attention
import launch
import runtime


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='operation', required=True)
    for name in ('inspect', 'shell', 'clone', 'fan-out', 'status', 'export'):
        command = commands.add_parser(name)
        command.add_argument('--block', help='explicit source block UUID in this WSL connection')
        if name == 'fan-out':
            command.add_argument('--count', type=int, default=4)
        if name == 'status':
            command.add_argument('state', choices=['waiting', 'error', 'done', 'ready', 'processing', 'idle', 'clear'])
    args = parser.parse_args(argv)
    client = runtime.WshClient()
    try:
        if args.operation == 'status':
            attention.notify(client, args.state, args.block)
        elif args.operation == 'export':
            from export import export_scrollback
            path = export_scrollback(client, args.block)
            print(f'Saved retained scrollback: {path}; clipboard delivery requested (OSC 52).')
        else:
            identity = runtime.load_identity(client, args.block)
            if args.operation == 'inspect':
                print(identity.encode())
            elif args.operation == 'shell':
                print(json.dumps(launch.shell(client, identity)))
            elif args.operation == 'clone':
                launch.clone(client, identity)
            else:
                launch.fan_out(client, identity, args.count)
        return 0
    except (OSError, ValueError, KeyError, subprocess.SubprocessError) as error:
        detail = str(error) if isinstance(error, ValueError) else type(error).__name__
        print('wave: ' + detail, file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
