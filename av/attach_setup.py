#!/usr/bin/env python3
"""The link handler of this machine: what makes it open an av-attach:// link with the helper (av/av_attach.py).

Each platform registers one its own way, in its module of attachlib (mac.py, wsl.py, linux.py); this only
sends the two words to the handler of this machine's kind.

    attach_setup.py --check     `ok`, or a MISSING or DRIFT line per piece, as dt prints, and exit 1; or
                                `not applicable: <why>` on a machine that has no handler
    attach_setup.py --install   install the handler, then check
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from attachlib import linux, mac, machine, wsl

PLATFORMS = {"linux": linux, "mac": mac, "wsl": wsl}


def main(argv: list[str]) -> int:
    if argv not in (["--check"], ["--install"]):
        print("usage: attach_setup.py --check | --install", file=sys.stderr)
        return 2
    kind = machine.kind()
    handler = PLATFORMS[kind].HANDLER if kind in PLATFORMS else None
    if handler is None:
        print(f"not applicable: av-attach has no link handler on {kind or sys.platform}")
        return 0
    if argv == ["--install"]:
        handler.install()
    lines = handler.check()
    print("\n".join(lines) if lines else "ok")
    return 1 if any(line.startswith(("MISSING", "DRIFT")) for line in lines) else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
