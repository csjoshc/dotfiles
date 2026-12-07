"""`dt setup`: rerun this platform's bootstrap script from the primary checkout.

The script ends with `dt up --record`, so the ledger matches what it set up. Only the full-run options pass
through; the admin actions are dt verbs (dt_admin.py).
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
        "--orca": "set up Orca as a host for Herdr (opt-in)",
        "--local-llm": "install the local model (opt-in, about 17 GB)",
        "--no-sync": "skip the skill and MCP sync phase",
    }),
    "wsl": ("WSL", "bootstrap-wsl.sh", {
        "--dry-run": "preview every step; change nothing",
        "--rex": "set up the Rex frontend (opt-in)",
        "--no-packages": "skip apt and tool installs",
        "--no-sync": "skip the skill and MCP sync phase",
        "--agent-hooks": "also apply the agent notify hooks",
        "--local-llm": "install the local model (opt-in)",
    }),
    "linux": ("native Linux", "bootstrap-linux.sh", {
        "--dry-run": "preview every step; change nothing",
        "--rex": "set up the Rex frontend (opt-in)",
        "--no-packages": "skip apt and tool installs",
        "--no-sync": "skip the skill and MCP sync phase",
    }),
}


def add_setup_options(parser: argparse.ArgumentParser, here: str, skip: tuple[str, ...] = (), prefix: str = "") -> None:
    for flag, meaning in SETUP_SCRIPTS[here][2].items():
        if flag not in skip:
            parser.add_argument(flag, action="store_true", help=prefix + meaning)


def setup_flags(args: argparse.Namespace, here: str, skip: tuple[str, ...] = ()) -> list[str]:
    """The setup options set in args, in the order the script lists them."""
    return [flag for flag in SETUP_SCRIPTS[here][2]
            if flag not in skip and getattr(args, flag.removeprefix("--").replace("-", "_"))]


def setup_parser(here: str) -> argparse.ArgumentParser:
    name, script, _ = SETUP_SCRIPTS[here]
    parser = argparse.ArgumentParser(prog="dt setup",
                                     description=f"Rerun the full {name} setup ({script}), then record it in the ledger.")
    add_setup_options(parser, here)
    return parser


def run_setup(repo: str, here: str, flags: list[str], extra: dict[str, str] | None = None) -> int:
    """Run this platform's bootstrap script in the foreground and return its exit code."""
    # Without DT_PARENT the bootstrap ends with dt up --record; a dt setup started by dt still records.
    env = {**{k: v for k, v in os.environ.items() if k != "DT_PARENT"}, **(extra or {})}
    # No timeout and the terminal's stdin: bootstrap may wait on the Homebrew password or an SSH passphrase.
    try:
        return subprocess.run(["bash", os.path.join(repo, SETUP_SCRIPTS[here][1]), *flags], cwd=repo, env=env).returncode
    except KeyboardInterrupt:  # the child got the same Ctrl-C; its own output says where it stopped
        return 130


def main(argv: list[str], here: str, repo_root: Callable[[], str], is_primary: Callable[[str], bool]) -> int:
    if here not in SETUP_SCRIPTS:
        print("dt setup: no bash bootstrap here; on Windows run bootstrap.ps1 from the primary checkout",
              file=sys.stderr)
        return 2
    args = setup_parser(here).parse_args(argv)
    repo = repo_root()
    if not is_primary(repo):
        print(f"dt setup: {repo} is a linked worktree; run setup from the primary checkout", file=sys.stderr)
        return 1
    return run_setup(repo, here, setup_flags(args, here))
