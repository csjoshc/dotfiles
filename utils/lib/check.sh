#!/usr/bin/env bash
# Command adapter for dt: dispatch checks to their existing library owners.
# Each check returns nonzero on drift and prints its problem details.
# Usage: utils/lib/check.sh <name> [args]. Names are listed in the usage line.
set -euo pipefail
REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
CC_RULES_SRC=$REPO/config/cc-safety-net/rules  # link-ok: the caller names the files the base libraries install
VAULT_IGNORE_SRC=$REPO/obsidian/vault.gitignore  # link-ok: the caller names the files the base libraries install
PACKS_LIB=$REPO/utils/lib/packs.sh  # link-ok: the caller names the files the base libraries install
GITCONFIG_SRC=$REPO/git/gitconfig  # link-ok: the caller names the files the base libraries install
# shellcheck disable=SC2034  # read by lib/shell/common.sh  # link-ok: base package owns the shared shell library
STAMP=none DRY=0
. "$REPO/lib/shell/common.sh"
if [[ $(uname -s) == Linux ]]; then
  . "$REPO/linux/wsl/packs.sh"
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

names="base-links linux-base linux-host linux-paseo linux-paseo-installed linux-rex linux-rex-installed linux-tailscale linux-tailscale-installed linux-watchdog linux-watchdog-installed linux-deadman linux-deadman-installed wsl-base wsl-packages wezterm-shadow brew brew-shadow wezterm-build omp local-llm local-llm-installed rex rex-installed guard mwg gh-guard defaults packs vaults secrets skills app <bundle> login-home platform-links"
usage() { echo "usage: utils/lib/check.sh <$names>" >&2; exit 2; }
[[ $# -ge 1 ]] || usage

# platform-links is one name for the platform's own links check, so a component that lists every
# platform drifts on its links wherever it runs. It adds no list of its own.
if [[ $1 == platform-links ]]; then
  case $(uname -s) in
    Darwin) set -- base-links ;;
    Linux)
      case $(uname -r | tr '[:upper:]' '[:lower:]') in
        *microsoft* | *wsl*) set -- wsl-base ;;
        *) set -- linux-base ;;
      esac
      ;;
    *) echo "check.sh: no links check on $(uname -s)" >&2; exit 2 ;;
  esac
fi

case $1 in
  base-links) base_links_status ;;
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
  wezterm-shadow) wezterm_shadow_status ;;
  brew) brew_bundle_status ;;
  brew-shadow) brew_shadow_status ;;
  wezterm-build) wezterm_build_status ;;
  omp) omp_status ;;
  local-llm) local_llm_status ;;
  local-llm-installed) local_llm_installed ;;
  rex) rex_status ;;
  rex-installed) rex_installed ;;
  guard)
    # Native Windows checks enter WSL without loading the login shell's Node provider.
    if [[ $(uname -s) == Linux ]]; then
      . "$REPO/linux/wsl/packages.sh"
      wsl_runtime_path
    fi
    guard_status
    ;;
  mwg)
    if [[ $(uname -s) == Linux ]]; then
      . "$REPO/linux/wsl/packages.sh"
      wsl_runtime_path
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
  skills) "$REPO/utils/lib/skills.sh" status ;;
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
