"""`dt setup`: rerun this platform's bootstrap script from the primary checkout.

The script ends with `dt up --record`, so the ledger matches what it set up. Only the full-run options pass
through; the run-alone admin actions stay bootstrap flags until dt has verbs for them.
"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys
from collections.abc import Callable

# platform -> (name in help, script at the repo root, {option: help}); each list is what that script takes.
SETUP_SCRIPTS = {
    "mac": ("macOS", "bootstrap.sh", {
        "--dry-run": "preview every step; change nothing",
        "--wezterm": "also install WezTerm nightly",
        "--rex": "set up the Rex frontend (opt-in)",
        "--local-llm": "install the local model (opt-in, about 17 GB)",
        "--no-sync": "skip the skill and MCP sync phase",
    }),
    "linux": ("Linux and WSL", "bootstrap-wsl.sh", {
        "--dry-run": "preview every step; change nothing",
        "--no-packages": "skip apt and tool installs",
        "--no-sync": "skip the skill and MCP sync phase",
        "--agent-hooks": "also apply the agent notify hooks",
        "--local-llm": "install the local model (opt-in)",
    }),
}


def setup_parser(here: str) -> argparse.ArgumentParser:
    name, script, options = SETUP_SCRIPTS[here]
    parser = argparse.ArgumentParser(prog="dt setup",
                                     description=f"Rerun the full {name} setup ({script}), then record it in the ledger.")
    for flag, meaning in options.items():
        parser.add_argument(flag, action="store_true", help=meaning)
    return parser


def main(argv: list[str], here: str, repo_root: Callable[[], str], is_primary: Callable[[str], bool]) -> int:
    if here not in SETUP_SCRIPTS:
        print("dt setup: no bash bootstrap here; on Windows run bootstrap.ps1 from the primary checkout",
              file=sys.stderr)
        return 2
    _, script, options = SETUP_SCRIPTS[here]
    args = vars(setup_parser(here).parse_args(argv))
    repo = repo_root()
    if not is_primary(repo):
        print(f"dt setup: {repo} is a linked worktree; run setup from the primary checkout", file=sys.stderr)
        return 1
    flags = [flag for flag in options if args[flag.removeprefix("--").replace("-", "_")]]
    # Without DT_PARENT the bootstrap ends with dt up --record; a dt setup started by dt still records.
    env = {k: v for k, v in os.environ.items() if k != "DT_PARENT"}
    # No timeout and the terminal's stdin: bootstrap may wait on the Homebrew password or an SSH passphrase.
    try:
        return subprocess.run(["bash", os.path.join(repo, script), *flags], cwd=repo, env=env).returncode
    except KeyboardInterrupt:  # the child got the same Ctrl-C; its own output says where it stopped
        return 130
