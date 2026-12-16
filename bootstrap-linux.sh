#!/usr/bin/env bash
# Headless Ubuntu setup. Run as the SSH account; only apt uses sudo.
set -euo pipefail
DRY=0 SYNC=1 INCOMPLETE=0 NO_PACKAGES=0 REX=0
usage() {
  printf '%s\n' 'usage: bootstrap-linux.sh [--dry-run] [--rex] [--no-packages] [--no-sync]' \
    'After the first run, use dt setup to rerun and dt to check drift.'
}
for arg in "$@"; do
  case $arg in
    --dry-run) DRY=1 ;;
    --rex) REX=1 ;;
    --no-packages) NO_PACKAGES=1 ;;
    --no-sync) SYNC=0 ;;
    --help|-h) usage; exit 0 ;;
    *) printf 'unknown option: %s\n' "$arg" >&2; usage >&2; exit 2 ;;
  esac
done

REPO=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
# shellcheck disable=SC2034  # used by sourced helpers
STAMP=$(date +%Y%m%d-%H%M%S)
CC_RULES_SRC=$REPO/config/cc-safety-net/rules  # link-ok: the root installer names the rules the base library copies
GITCONFIG_SRC=$REPO/git/gitconfig  # link-ok: the caller names the files the base libraries install
VAULT_IGNORE_SRC=$REPO/obsidian/vault.gitignore  # link-ok: the root installer names the template the base library copies
MCP_TEMPLATE_SRC=$REPO/skills/sync/references/mcp.example.json  # link-ok: the caller names the files the base libraries install
SKILLS_LIB=skills/skills.sh  # link-ok: the caller names the files the base libraries install
PACKS_LIB=$REPO/utils/lib/packs.sh  # link-ok: the caller names the files the base libraries install
FREEBBUFF_BUILD_SRC=$REPO/freebuff/build-herdr.sh  # link-ok: the caller names the files the base libraries install
export PYTHONDONTWRITEBYTECODE=1
. "$REPO/linux/native/config.sh"
native_linux_platform
if (( EUID == 0 )); then
  echo 'bootstrap-linux: run as the login user without sudo' >&2
  exit 1
fi
if ((DRY)); then
  # A version probe can create a cache even when it only prints a version.
  preview_cache=$(mktemp -d)
  trap 'rm -rf -- "$preview_cache"' EXIT
  export XDG_CACHE_HOME="$preview_cache" STARSHIP_CACHE="$preview_cache/starship"
fi
((NO_PACKAGES)) || linux_install_packages
native_linux_setup
# dt ensures its own installed name on dt up/setup, but this run needs it before dt_record below.
link_to "$REPO/utils/tools/dt.py" "$HOME/.local/bin/dt" backup
native_paseo_startup || INCOMPLETE=1
linux_configure_shared linux
# Rex is a la carte (BOM.md): its config link is the opt-in, and the Linux server reads it.
if ((REX)); then
  . "$REPO/rex/status.sh"  # link-ok: the caller names the files the setup libraries install
  . "$REPO/rex/setup.sh"  # link-ok: the caller names the files the setup libraries install
  rex_setup
fi
native_freebuff_build || INCOMPLETE=1
dt_record
((INCOMPLETE == 0))
