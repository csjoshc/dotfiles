#!/usr/bin/env bash
# Command adapter for dt: dispatch checks to their existing library owners.
# Each check returns nonzero on drift and prints its problem details.
# Usage: utils/lib/check.sh <name> [args]. Names are listed in the usage line.
set -euo pipefail
REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
CC_RULES_SRC=$REPO/config/cc-safety-net/rules  # link-ok: the caller names the files the base libraries install
VAULT_IGNORE_SRC=$REPO/obsidian/vault.gitignore  # link-ok: the caller names the files the base libraries install
# shellcheck disable=SC2034  # read by lib/platform/packs.sh and lib/platform/shell.sh
PACKS_LIB=$REPO/utils/lib/packs.sh  # link-ok: the caller names the files the base libraries install
# shellcheck disable=SC2034  # read by lib/platform/shell.sh
GITCONFIG_SRC=$REPO/git/gitconfig  # link-ok: the caller names the files the base libraries install
# shellcheck disable=SC2034  # read by lib/shell/common.sh  # link-ok: base package owns the shared shell library
STAMP=none DRY=0
. "$REPO/lib/shell/common.sh"
# On Linux the platform layer owns PACK_PLATFORM=linux, so packs_status scans the Linux drop-ins.
if [[ $(uname -s) == Linux ]]; then
  . "$REPO/lib/platform/packs.sh"  # link-ok: base package owns the platform library
else
  . "$REPO/utils/lib/packs.sh"
fi
. "$REPO/lib/shell/vaults.sh"  # link-ok: base package owns the shared shell library

# The user-scope MCP config of each consumer skills/sync/MCP.md reconciles, one path per line.
mcp_user_configs() {
  printf '%s\n' \
    "$HOME/.cursor/mcp.json" \
    "$HOME/.claude.json" \
    "$HOME/Library/Application Support/Claude/claude_desktop_config.json" \
    "$HOME/Library/Application Support/Code/User/mcp.json" \
    "$HOME/.config/opencode/opencode.json" \
    "$HOME/.omp/agent/mcp.json" \
    "$HOME/.codex/config.toml" \
    "$HOME/.config/devin/mcp_config.json"
}

# The configs the packs check reads for a repo-scoped server left at user scope (harness/repo_mcp.py).
# Claude Desktop has no folder scope and VS Code gets no rendered project file, so a server kept
# in either is the owner's choice (docs/dt.md). Cursor stays: Devin imports its file.
mcp_scoped_configs() {
  mcp_user_configs | grep -v -e '/Application Support/Claude/' -e '/Application Support/Code/'
}
. "$REPO/utils/lib/links.sh"
. "$REPO/utils/lib/status.sh"
. "$REPO/git/status.sh"  # link-ok: the caller names the files the base libraries install
. "$REPO/llm/status.sh"  # link-ok: the caller names the files the base libraries install
. "$REPO/rex/status.sh"  # link-ok: the caller names the files the base libraries install

names="base-links wezterm-shadow wezterm-build omp local-llm local-llm-installed rex rex-installed guard mwg gh-guard defaults packs vaults secrets skills app <bundle> login-home"
usage() { echo "usage: utils/lib/check.sh <$names>" >&2; exit 2; }
[[ $# -ge 1 ]] || usage


case $1 in
  base-links) base_links_status ;;
  wezterm-shadow) wezterm_shadow_status ;;
  wezterm-build) wezterm_build_status ;;
  omp) omp_status ;;
  local-llm) local_llm_status ;;
  local-llm-installed) local_llm_installed ;;
  rex) rex_status ;;
  rex-installed) rex_installed ;;
  guard)
    # Native Windows checks enter WSL without loading the login shell's Node provider.
    if [[ $(uname -s) == Linux ]]; then
      . "$REPO/lib/platform/packages.sh"  # link-ok: base package owns the platform library
      linux_runtime_path
    fi
    guard_status
    ;;
  mwg)
    if [[ $(uname -s) == Linux ]]; then
      . "$REPO/lib/platform/packages.sh"  # link-ok: base package owns the platform library
      linux_runtime_path
    fi
    mwg_status
    ;;
  gh-guard) gh_guard_status ;;
  defaults) macos_defaults_status ;;
  packs)
    failed=0
    packs_status || failed=1
    # Repo-scoped MCP servers: a stale rendered file, one left in a user-scope config, or a
    # command that cannot start offline (harness/repo_mcp.py).
    configs=()
    while IFS= read -r f; do configs+=(--user-config "$f"); done < <(mcp_scoped_configs)
    python3 -B "$REPO/harness/repo_mcp.py" --check --repos-dir "$REPOS_DIR" "${configs[@]}" || failed=1
    exit "$failed"
    ;;
  # Advice only: problems print, the component stays ok.
  secrets) out=$(python3 -B "$REPO/bin/secrets.py" lint) || printf '%s\n' "$out" ;;
  skills) "$REPO/skills/skills.sh" status ;;
  # Vault drift is reported as a DRIFT line, missing=N with N above 0, or a MISSING word.
  vaults)
    out=$(vaults_status)
    [[ -z $out ]] || printf '%s\n' "$out"
    ! [[ $out =~ (^|$'\n')DRIFT[[:space:]] || $out =~ missing=[1-9] || $out =~ [[:space:]]MISSING[[:space:]] ]]
    ;;
  app) [[ $# -eq 2 ]] || usage; [[ -d $APPS_DIR/$2 ]] ;;
  login-home) login_home ;;
  *) usage ;;
esac
