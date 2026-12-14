#!/usr/bin/env python3
"""Skip the wrapped pre-push hook for a wip/ handoff ref; run it unchanged for any other.

pre-commit hands every pre-push hook the first pushed ref as PRE_COMMIT_REMOTE_BRANCH.
A wip/<slug> ref exists so work in progress can be published for another machine or
session to resume before its evidence is green. Skipping is push-only: the push gate's
check, shared with the managed merge, still judges the content in full at merge time.
"""

import os
import subprocess
import sys
from collections.abc import Mapping

WIP = "refs/heads/wip/"


def main(argv: list[str] | None = None, env: Mapping[str, str] | None = None) -> int:
    """Run the command after `--`, or skip it with a warning when the pushed ref is a wip ref."""
    args = list(sys.argv[1:] if argv is None else argv)
    env = os.environ if env is None else env
    if not args or args[0] != "--" or len(args) == 1:
        print("wip-guard: usage: wip_guard.py -- <command> [args...]", file=sys.stderr)
        return 2
    command = args[1:]
    ref = env.get("PRE_COMMIT_REMOTE_BRANCH", "")
    if ref.startswith(WIP):
        print(f"wip-guard: {ref} is a wip handoff ref; skipping {' '.join(command)} "
              "(full evidence is still required to merge this content)", file=sys.stderr)
        return 0
    if command[0] in ("python", "python3"):
        # The hook's own interpreter, whatever name the entry spelled.
        command[0] = sys.executable
    return subprocess.run(command).returncode


if __name__ == "__main__":
    sys.exit(main())
