# shellcheck shell=bash
# Brewfile drift checks for dt: each *_status prints only problem lines and returns 1 on drift.
# bootstrap.sh (root) sources this file; dt runs it directly for the brew and brew-shadow
# components (packages/component.json), so executed it dispatches on its first argument.
# REPO arrives from the caller when sourced; standalone, derive it from this file's folder.
REPO=${REPO:-"$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"}

# Reports Brewfile commands that resolve somewhere other than Homebrew's bin: a copy from another
# installer earlier on PATH (uv's, a hand-built binary) silently wins and goes stale. Prints
# nothing when all is well. Returns 1 if any command is shadowed.
brew_shadow_status() {
  local prefix formula bin name found listed bad=0
  for prefix in /opt/homebrew /usr/local; do [[ -x $prefix/bin/brew ]] && break; done
  [[ -x $prefix/bin/brew ]] || return 0
  # Capture first: a process substitution loses bundle list's exit code, so an unparseable
  # Brewfile would read as an empty list. The `if !` guard keeps a sourcing `set -e` shell alive.
  if ! listed=$(brew bundle list --formula --file="$REPO/packages/Brewfile" 2>/dev/null); then
    echo "ERROR    brew bundle list failed for $REPO/packages/Brewfile, so the shadow check could not run (brew, network or the file); run it yourself to see why"
    return 1
  fi
  while read -r formula; do
    # A tapped formula is `tap/name` in the Brewfile and plain `name` under opt.
    [[ -d $prefix/opt/${formula##*/}/bin ]] || continue
    for bin in "$prefix/opt/${formula##*/}/bin"/*; do
      name=${bin##*/}
      [[ -e $prefix/bin/$name ]] || continue
      found=$(command -v "$name" || true)
      [[ -z $found || $found == "$prefix/bin/$name" ]] && continue
      # The gh guard is linked at ~/.local/bin/gh and first on PATH by design; the gh-guard
      # check owns verifying that link's target, so a gh resolving there is no shadow.
      [[ $name == gh && $found == "$HOME/.local/bin/gh" ]] && continue
      echo "SHADOW   $name resolves to $found, not $prefix/bin/$name (brew \"$formula\")"
      bad=$((bad + 1))
    done
  done <<<"$listed"
  (( bad == 0 ))
}

# Fails only when a Brewfile package is missing. A newer upstream version is advice, printed as one
# `outdated:` line that dt shows without failing: an upgrade can wait out the 7-day rule.
brew_bundle_status() {
  local missing listed outdated
  missing=$(brew bundle check --no-upgrade --verbose --file="$REPO/packages/Brewfile" 2>&1) || { echo "$missing"; return 1; }
  # Brewfile names keep their tap (`tap/name`) and brew outdated may not, so compare the last part.
  listed=$(brew bundle list --formula --cask --file="$REPO/packages/Brewfile" 2>/dev/null | sed 's|.*/||' | sort -u)
  outdated=$(brew outdated --quiet 2>/dev/null | sed 's|.*/||' | sort -u | comm -12 - <(printf '%s\n' "$listed") |
    paste -sd' ' -)
  [[ -z $outdated ]] || echo "outdated: ${outdated// /, }; brew upgrade $outdated"
}

if [[ ${BASH_SOURCE[0]} == "$0" ]]; then
  case ${1:-} in
    brew) brew_bundle_status ;;
    brew-shadow) brew_shadow_status ;;
    *) echo "usage: packages/brew_status.sh <brew|brew-shadow>" >&2; exit 2 ;;
  esac
fi
