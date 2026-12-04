"""`dt guard`, `dt pack`, `dt repo`, `dt vault` and `dt hooks`: argument checks, then one utils/lib/admin.sh action.

The shell library owns the work (logic stays in shell: docs/decisions/setup-packs.md); this module turns paths
absolute, because admin.sh runs from the repo root, and runs the full setup after `pack add`, so the new pack's
profiles get the merge gate at once.
The browser tunnel uses the native SSH client and dispatches directly to dt_remote.py.
"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys
from collections.abc import Callable
from typing import Any

import dt_setup

# The bootstrap.ps1 switch that does each verb on native Windows, which has no bash admin.sh.
WINDOWS_SWITCH = {"guard": "no switch (the guard and its hooks run in WSL)",
                  "pack": "-AddPack or -RemovePack", "repo": "no switch (macOS only)",
                  "vault": "-AddVault, -CaptureVault or -RemoveVault", "hooks": "-GitHooks"}


def admin_parser(here: str) -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="dt", description="Update the agent guard, register packs, repos and vaults, or install git hooks.")
    verbs = parser.add_subparsers(dest="verb", required=True)

    def action(group: Any, name: str, help_text: str) -> argparse.ArgumentParser:
        sub: argparse.ArgumentParser = group.add_parser(name, help=help_text, description=help_text)
        sub.add_argument("--dry-run", action="store_true", help="show what would change; change nothing")
        return sub

    packs = verbs.add_parser("pack", help="register or remove a pack").add_subparsers(dest="action", required=True)
    add = action(packs, "add", "register a pack folder, then rerun the full setup to install it")
    add.add_argument("dir", help="the pack folder (laid out as in utils/lib/packs.sh)")
    add.add_argument("--order", metavar="NN", help="two-digit install order (default 50)")
    # The action's own --dry-run covers the setup too.
    dt_setup.add_setup_options(add, here, skip=("--dry-run",), prefix="setup: ")
    action(packs, "remove", "unregister a pack and remove the links it made").add_argument("name")

    if here == "mac":
        repos = verbs.add_parser("repo", help="register a repo for the packs' repo-scoped MCP servers").add_subparsers(
            dest="action", required=True)
        action(repos, "add", "register a repo or folder of repos, then render its project MCP files").add_argument("dir")
        action(repos, "remove", "remove a repo's rendered MCP files and unregister it").add_argument("dir")

    vaults = verbs.add_parser("vault", help="seed, capture or unregister an Obsidian vault").add_subparsers(
        dest="action", required=True)
    vault_add = action(vaults, "add", "seed a vault from obsidian/ and register it; existing settings are kept")
    vault_add.add_argument("dir")
    vault_add.add_argument("--update", action="store_true", help="also refresh differing shared settings")
    action(vaults, "capture", "copy vault changes back into obsidian/").add_argument("dir")
    action(vaults, "remove", "unregister a vault; its files are left alone").add_argument("dir")

    hooks = verbs.add_parser("hooks", help="install this repo's pre-commit hooks (gitleaks, dt after a pull)",
                             description="install this repo's pre-commit hooks (gitleaks, dt after a pull)")
    hooks.add_argument("--dry-run", action="store_true", help="show what would change; change nothing")

    guard = verbs.add_parser("guard", help="update the agent command guard (cc-safety-net)")
    action(guard.add_subparsers(dest="action", required=True), "update",
           "install or update cc-safety-net, re-sync its rulebooks and prove it still blocks")
    return parser


def action_parser(here: str, *path: str) -> argparse.ArgumentParser:
    """The parser of one verb or action, such as ("pack", "add"), for the CLI reference."""
    parser = admin_parser(here)
    for name in path:
        parser = next(a for a in parser._actions if isinstance(a, argparse._SubParsersAction)).choices[name]
    return parser


def admin_argv(args: argparse.Namespace) -> list[str]:
    """The admin.sh action and arguments for parsed args; folder arguments become absolute."""
    if args.verb == "hooks":
        return ["hooks"]
    if args.verb == "guard":
        return ["guard-update"]
    name = f"{args.verb}-{args.action}"
    if args.verb == "pack" and args.action == "remove":
        return [name, args.name]
    rest = [os.path.abspath(args.dir)]
    if args.verb == "pack" and args.order:
        rest.append(args.order)
    if args.verb == "vault" and args.action == "add" and args.update:
        rest.append("update")
    return [name, *rest]


def main(argv: list[str], here: str, repo_root: Callable[[], str], is_primary: Callable[[str], bool]) -> int:
    if argv[0] == "remote":
        import dt_remote

        return dt_remote.main(argv[1:], here)
    if here not in dt_setup.SETUP_SCRIPTS:
        message = f"no bash admin.sh here; on Windows use bootstrap.ps1 {WINDOWS_SWITCH[argv[0]]}"
        print(f"dt {argv[0]}: {message}", file=sys.stderr)
        return 2
    args = admin_parser(here).parse_args(argv)
    repo = repo_root()
    if not args.dry_run and not is_primary(repo):
        print(f"dt {args.verb}: {repo} is a linked worktree; run it from the primary checkout (or --dry-run)",
              file=sys.stderr)
        return 1
    dry = ["--dry-run"] if args.dry_run else []
    code = subprocess.run(["bash", os.path.join(repo, "utils/lib/admin.sh"), *dry, *admin_argv(args)], cwd=repo).returncode
    if code or not (args.verb == "pack" and args.action == "add"):
        return code
    # Read only by a dry run: it registered nothing, so the setup is told which pack to plan (packs_install_all).
    pending = {"PACK_PENDING_DIR": os.path.abspath(args.dir), "PACK_PENDING_ORDER": args.order or ""}
    return dt_setup.run_setup(repo, here, dry + dt_setup.setup_flags(args, here, skip=("--dry-run",)), pending)
