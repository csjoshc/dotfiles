#!/usr/bin/env bash
# Command adapter for dt: dispatch checks to their existing library owners.
# Each check returns nonzero on drift and prints its problem details.
# Usage: utils/lib/check.sh <name> [args]. Names are listed in the usage line.
set -euo pipefail
REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
# shellcheck disable=SC2034  # read by utils/lib/common.sh
STAMP=none DRY=0
. "$REPO/utils/lib/common.sh"
. "$REPO/utils/lib/secrets.sh"
if [[ $(uname -s) == Linux ]]; then
  . "$REPO/wsl/lib/packs.sh"
else
  . "$REPO/utils/lib/packs.sh"
fi
. "$REPO/utils/lib/vaults.sh"
. "$REPO/utils/lib/links.sh"
. "$REPO/utils/lib/status.sh"

names="base-links wsl-base wsl-packages wezterm-shadow brew brew-shadow wezterm-build omp local-llm local-llm-installed rex rex-installed guard defaults packs vaults secrets skills app <bundle> login-home"
usage() { echo "usage: utils/lib/check.sh <$names>" >&2; exit 2; }
[[ $# -ge 1 ]] || usage

case $1 in
  base-links) base_links_status ;;
  wsl-base)
    . "$REPO/wsl/lib/shell.sh"
    failed=0
    wsl_shell_status || failed=1
    wsl_default_shell_status || failed=1
    exit "$failed"
    ;;
  wsl-packages)
    . "$REPO/wsl/lib/packages.sh"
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
      . "$REPO/wsl/lib/packages.sh"
      wsl_runtime_path
    fi
    guard_status
    ;;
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
  secrets) secrets_hint ;;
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
