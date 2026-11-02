#!/usr/bin/env bash
# Read-only: reports Brewfile entries that are not installed. Anything else on the machine
# (work tools, hand installs) is not this repo's responsibility and is never reported.
# Exit 0 clean, 1 drift, 2 cannot audit. DOTFILES_REPO overrides the repo root (tests).
set -euo pipefail

repo=${DOTFILES_REPO:-$(cd -P "$(dirname "${BASH_SOURCE[0]}")/../../.." && pwd)}
[[ -f $repo/Brewfile ]] || { echo "brew-drift: missing $repo/Brewfile" >&2; exit 2; }
command -v brew >/dev/null 2>&1 || { echo "brew-drift: brew not installed" >&2; exit 2; }
export HOMEBREW_NO_AUTO_UPDATE=1 HOMEBREW_NO_ENV_HINTS=1

# Tap prefixes are stripped because brew reports them inconsistently across commands.
strip() { sed 's|.*/||' | sort -u; }
brewfile() { sed -n "s/^$1 \"\\([^\"]*\\)\".*/\\1/p" "$repo/Brewfile" | strip; }
# list --formula, not leaves: a declared formula another package now depends on is still installed.
formulae=$(brew list --formula | strip)
casks=$(brew list --cask | strip)

# comm needs files; process substitution keeps it temp-file free.
only() { comm -23 <(printf '%s\n' "$1" | sed '/^$/d') <(printf '%s\n' "$2" | sed '/^$/d'); }
drift=0
report() { # report <names>
  [[ -n $1 ]] || return 0
  while read -r n; do printf '%-10s %s\n' MISSING "$n"; drift=$((drift + 1)); done <<<"$1"
}
report "$(only "$(brewfile brew)" "$formulae")"
report "$(only "$(brewfile cask)" "$casks")"

if (( drift == 0 )); then echo "brew-drift: clean"; exit 0; fi
echo "brew-drift: $drift Brewfile item(s) not installed (see skills/brew-drift/SKILL.md)"
exit 1
