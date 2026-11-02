#!/usr/bin/env bash
# Read-only: compares Homebrew with the repo's Brewfile and the `brew install` lines in BOM.md.
# Exit 0 clean, 1 drift, 2 cannot audit. DOTFILES_REPO overrides the repo root (tests).
set -euo pipefail

repo=${DOTFILES_REPO:-$(cd -P "$(dirname "${BASH_SOURCE[0]}")/../../.." && pwd)}
for f in "$repo/Brewfile" "$repo/BOM.md"; do
  [[ -f $f ]] || { echo "brew-drift: missing $f" >&2; exit 2; }
done
command -v brew >/dev/null 2>&1 || { echo "brew-drift: brew not installed" >&2; exit 2; }
export HOMEBREW_NO_AUTO_UPDATE=1 HOMEBREW_NO_ENV_HINTS=1

# Tap prefixes are stripped because brew reports them inconsistently across commands.
strip() { sed 's|.*/||' | sort -u; }
brewfile() { sed -n "s/^$1 \"\\([^\"]*\\)\".*/\\1/p" "$repo/Brewfile" | strip; }
# BOM.md lists optional tools as `brew install [--cask] a b c`; they are declared, not drift.
bom() {
  grep -o 'brew install [^`.]*' "$repo/BOM.md" | sed 's/brew install//' | tr ' ' '\n' \
    | grep -v '^--\|^$' | strip
}

declared_formula=$( { brewfile brew; bom; } | sort -u)
declared_cask=$( { brewfile cask; bom; } | sort -u)
leaves=$(brew leaves --installed-on-request | strip)
casks=$(brew list --cask | strip)
# A declared formula that another package now depends on drops out of `leaves`.
formulae=$(brew list --formula | strip)

# comm needs files; process substitution keeps it temp-file free.
only() { comm -23 <(printf '%s\n' "$1" | sed '/^$/d') <(printf '%s\n' "$2" | sed '/^$/d'); }
drift=0
report() { # report <label> <names>
  [[ -n $2 ]] || return 0
  while read -r n; do printf '%-10s %s\n' "$1" "$n"; drift=$((drift + 1)); done <<<"$2"
}
report UNDECLARED "$(only "$leaves" "$declared_formula")"
report UNDECLARED "$(only "$casks" "$declared_cask")"
report MISSING "$(only "$(brewfile brew)" "$formulae")"
report MISSING "$(only "$(brewfile cask)" "$casks")"

if (( drift == 0 )); then echo "brew-drift: clean"; exit 0; fi
echo "brew-drift: $drift item(s) need a decision (see skills/brew-drift/SKILL.md)"
exit 1
