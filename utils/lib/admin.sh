#!/usr/bin/env bash
# The admin actions behind dt guard, dt pack, dt repo, dt vault and dt hooks, and the fix-links apply step of
# the git and agent-links components. One action per run, on this platform's libraries; the one install here is
# the agent guard's own update (guard-update).
# Usage: utils/lib/admin.sh [--dry-run] <action> [args]
#   guard-update   pack-add <dir> [order]   pack-remove <name>   repo-add <dir>   repo-remove <dir>
#   vault-add <dir> [update]   vault-capture <dir>   vault-remove <dir>   hooks   fix-links
set -euo pipefail

# shellcheck disable=SC2034  # read by lib/shell/common.sh and the libraries below  # link-ok: base package owns the shared shell library
DRY=0
# shellcheck disable=SC2034  # as above; the directive covers one command
if [[ ${1:-} == --dry-run ]]; then DRY=1; shift; fi
(($#)) || { echo "usage: utils/lib/admin.sh [--dry-run] <action> [args]" >&2; exit 2; }
action=$1; shift
REPO=$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)
CC_RULES_SRC=$REPO/config/cc-safety-net/rules  # link-ok: the caller names the files the base libraries install
GITCONFIG_SRC=$REPO/git/gitconfig  # link-ok: the caller names the files the base libraries install
GH_GUARD_SRC=$REPO/git/gh-guard.sh  # link-ok: the caller names the files the base libraries install
MCP_TEMPLATE_SRC=$REPO/skills/sync/references/mcp.example.json  # link-ok: the caller names the files the base libraries install
SKILLS_LIB=utils/lib/skills.sh  # link-ok: the caller names the files the base libraries install
PACKS_LIB=$REPO/utils/lib/packs.sh  # link-ok: the caller names the files the base libraries install
VAULT_IGNORE_SRC=$REPO/obsidian/vault.gitignore  # link-ok: the caller names the files the base libraries install
FREEBBUFF_BUILD_SRC=$REPO/freebuff/build-herdr.sh  # link-ok: the caller names the files the base libraries install
# shellcheck disable=SC2034  # read by lib/shell/common.sh
STAMP=$(date +%Y%m%d-%H%M%S)

case $(uname -s) in
  Darwin)
    . "$REPO/lib/shell/common.sh"
    . "$REPO/lib/shell/git_setup.sh"  # link-ok: base package owns the shared shell library
    . "$REPO/utils/lib/packs.sh"
    . "$REPO/lib/shell/vaults.sh"  # link-ok: base package owns the shared shell library
    . "$REPO/lib/shell/links.sh"  # link-ok: base package owns the shared shell library
    have() { command -v "$1" >/dev/null; }
    ;;
  Linux)
    . "$REPO/lib/platform/config.sh"  # link-ok: base package owns the platform library
    # A Windows git or jq on the WSL PATH writes Windows paths into the vault, so only a Linux one counts.
    have() { linux_command "$1"; }
    ;;
  *) echo "admin.sh: no admin actions on $(uname -s)" >&2; exit 2 ;;
esac

need_args() { # need_args <count> <given>: the action's own usage error, before anything is touched
  (($2 == $1)) || { echo "admin.sh: $action takes $1 argument(s)" >&2; exit 2; }
}

case $action in
  guard-update)
    need_args 0 $#
    guard_update ;;
  pack-add)
    (($# == 1 || $# == 2)) || { echo "admin.sh: pack-add takes a folder and an optional order" >&2; exit 2; }
    pack_add "$1" "${2:-$PACK_DEFAULT_ORDER}" ;;
  pack-remove)
    need_args 1 $#
    # A name with a slash or dot would reach outside the registry through the glob in pack_remove.
    [[ $1 =~ ^[a-z0-9][a-z0-9_-]*$ ]] || { echo "pack: invalid name '$1'" >&2; exit 2; }
    pack_remove "$1" ;;
  repo-add)
    need_args 1 $#
    [[ $(uname -s) == Darwin ]] || { echo "repo: repo-scoped MCP servers are macOS only" >&2; exit 2; }
    repo_add "$1"
    repos_render "$1" ;;
  repo-remove)
    need_args 1 $#
    [[ $(uname -s) == Darwin ]] || { echo "repo: repo-scoped MCP servers are macOS only" >&2; exit 2; }
    repo_remove "$1" ;;
  vault-add|vault-capture|vault-remove)
    (($# >= 1 && $# <= 2)) || { echo "admin.sh: $action takes a folder" >&2; exit 2; }
    [[ $# == 1 || ( $action == vault-add && $2 == update ) ]] || { echo "admin.sh: only vault-add takes update" >&2; exit 2; }
    # vault_remove only unlinks the registration, so only add and capture need the tools.
    if [[ $action != vault-remove ]]; then
      have git && have jq || { echo "vault: git and jq are required; run dt setup first" >&2; exit 1; }
    fi
    case $action in
      vault-add) vault_add "$@" ;;
      vault-capture) vault_capture "$1" ;;
      vault-remove) vault_remove "$1" ;;
    esac ;;
  hooks)
    need_args 0 $#
    hook_system=$(uname -s)
    hook_kernel=$(uname -r | tr '[:upper:]' '[:lower:]')
    if [[ $hook_system == Darwin ]]; then
      git_hooks
    elif [[ -n ${WSL_INTEROP:-} || $hook_kernel == *microsoft* || $hook_kernel == *wsl* ]]; then
      linux_git_hooks wsl
    else
      linux_git_hooks linux
    fi ;;
  fix-links)
    need_args 0 $#
    [[ $(uname -s) == Darwin ]] || { echo "fix-links: macOS only; WSL relinks through dt up wsl-base" >&2; exit 2; }
    rc=0
    links_load shared mac
    fix_links "${LINKS_ROWS[@]}" || rc=$?
    git_global_setup
    # dt's apply for a config/ change lands here; the rules are copies, so fix_links skips them.
    guard_rules_sync || rc=1
    exit $rc ;;
  *) echo "admin.sh: unknown action '$action'" >&2; exit 2 ;;
esac
