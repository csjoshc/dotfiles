#!/usr/bin/env bash
# The status checks as argv commands for dt's manifest: sources the libraries and dispatches by
# name, so each name exits with the status the old *_status function returned and prints the same
# problem lines. Nothing is checked here; add a check to lib/status.sh, then a case below.
# Usage: lib/check.sh <name> [args]. Names are listed in the usage line.
set -euo pipefail
REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
STAMP=none DRY=0
. "$REPO/lib/common.sh"
. "$REPO/lib/secrets.sh"
if [[ $(uname -s) == Linux ]]; then
  . "$REPO/wsl/lib/packs.sh"
else
  . "$REPO/lib/packs.sh"
fi
. "$REPO/lib/vaults.sh"
. "$REPO/lib/links.sh"
. "$REPO/lib/status.sh"

names="base-links wsl-base wsl-packages wezterm-shadow brew-shadow wezterm-build omp guard defaults packs vaults agents-md-length app <bundle> login-home"
usage() { echo "usage: lib/check.sh <$names>" >&2; exit 2; }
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
  brew-shadow) brew_shadow_status ;;
  wezterm-build) wezterm_build_status ;;
  omp) omp_status ;;
  guard) guard_status ;;
  defaults) macos_defaults_status ;;
  packs) packs_status ;;
  # Same rule bootstrap --status applies: a DRIFT line, missing=N with N above 0, or a MISSING word.
  vaults)
    out=$(vaults_status)
    [[ -z $out ]] || printf '%s\n' "$out"
    ! [[ $out =~ (^|$'\n')DRIFT[[:space:]] || $out =~ missing=[1-9] || $out =~ [[:space:]]MISSING[[:space:]] ]]
    ;;
  agents-md-length) agents_md_length_status ;;
  app) [[ $# -eq 2 ]] || usage; [[ -d $APPS_DIR/$2 ]] ;;
  login-home) login_home ;;
  *) usage ;;
esac
