#!/usr/bin/env bash
# Linux check adapter: the linux-* and wsl-* checks dt dispatches here, so utils/lib/check.sh
# stays the shared dispatcher without reaching into Linux's layers.
# Usage: linux/check.sh <name>
set -euo pipefail
REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
# shellcheck disable=SC2034  # read by lib/shell/common.sh
STAMP=none DRY=0
# shellcheck disable=SC2034  # read by lib/platform/shell.sh
# wsl-base checks the git include; the caller names the tracked file (lib/platform/shell.sh).
GITCONFIG_SRC=$REPO/git/gitconfig
# shellcheck disable=SC2034  # read by lib/platform/packs.sh
# lib/platform/config.sh loads the platform packs, which read this shared library.
PACKS_LIB=$REPO/utils/lib/packs.sh  # link-ok: the caller names the files the base libraries install
. "$REPO/lib/shell/common.sh"  # link-ok: base package owns the shared shell library
. "$REPO/utils/lib/links.sh"
. "$REPO/utils/lib/status.sh"
names="linux-base linux-host linux-paseo linux-paseo-installed linux-rex linux-rex-installed linux-tailscale linux-tailscale-installed linux-watchdog linux-watchdog-installed linux-deadman linux-deadman-installed wsl-base wsl-packages"
usage() { echo "usage: linux/check.sh <$names>" >&2; exit 2; }
[[ $# -ge 1 ]] || usage

case $1 in
  linux-base|linux-host|linux-paseo|linux-paseo-installed|linux-rex|linux-rex-installed|linux-tailscale|linux-tailscale-installed|linux-watchdog|linux-watchdog-installed|linux-deadman|linux-deadman-installed)
    . "$REPO/linux/native/config.sh"
    case $1 in
      linux-base) native_linux_status ;;
      linux-host) native_host_status ;;
      linux-paseo) native_paseo_status ;;
      linux-paseo-installed) native_paseo_installed ;;
      linux-rex) native_rex_status ;;
      linux-rex-installed) linux_command rex ;;
      linux-tailscale) native_tailscale_status ;;
      linux-tailscale-installed) linux_command tailscale ;;
      linux-watchdog) native_watchdog_status ;;
      linux-watchdog-installed) native_watchdog_installed ;;
      linux-deadman) native_deadman_status ;;
      linux-deadman-installed) native_deadman_installed ;;
      # A name in the outer list but not here would otherwise report OK for a check never run.
      *) echo "linux/check.sh: unknown linux check $1" >&2; exit 2 ;;
    esac
    ;;
  wsl-base)
    . "$REPO/linux/wsl/shell.sh"
    failed=0
    wsl_shell_status || failed=1
    wsl_default_shell_status || failed=1
    exit "$failed"
    ;;
  wsl-packages)
    . "$REPO/linux/wsl/packages.sh"
    wsl_status_packages
    ;;
  *) usage ;;
esac
