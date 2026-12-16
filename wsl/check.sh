#!/usr/bin/env bash
# WSL check adapter: dt dispatches wsl-base here, beside the shell layer it checks, so no
# linux entry point reaches wsl code. wsl-packages stays in linux/check.sh because
# linux/wsl/packages.sh owns no WSL data (see the purity rule in wsl/shell.sh).
# INCOMPLETE policy (the asymmetry with wsl/config.sh, on purpose): this adapter writes nothing
# and its checks are independent, so it runs them all and folds failures into its exit code; it
# never sets INCOMPLETE. config.sh aborts its sequencing on failure instead - see wsl/config.sh.
# Usage: wsl/check.sh <name>
set -euo pipefail
REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
# shellcheck disable=SC2034  # read by lib/shell/common.sh
STAMP=none DRY=0
# shellcheck disable=SC2034  # read by lib/platform/shell.sh
GITCONFIG_SRC=$REPO/git/gitconfig
. "$REPO/lib/shell/common.sh"  # link-ok: base package owns the shared shell library
names="wsl-base"
usage() { echo "usage: wsl/check.sh <$names>" >&2; exit 2; }
[[ $# -ge 1 ]] || usage

case $1 in
  wsl-base)
    . "$REPO/wsl/shell.sh"
    failed=0
    wsl_shell_status || failed=1
    wsl_default_shell_status || failed=1
    exit "$failed"
    ;;
  *) usage ;;
esac
