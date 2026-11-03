# shellcheck shell=bash
# Shared predicates (MACOS_DEFAULTS, login_home) plus the read-only drift
# checks for bootstrap.sh --status. Each *_status prints only problem lines and returns 1 on drift.
# Needs REPO, BASE_LINKS and abs_src (lib/links.sh) and link_target_matches.

# Reports each base link that is not a live link to its source: one problem line per link, nothing
# when all is well. Returns 1 if any problem was found.
base_links_status() {
  local i src dst bad=0
  for (( i = 0; i < ${#BASE_LINKS[@]}; i += 2 )); do
    src=$(abs_src "${BASE_LINKS[i]}") dst=${BASE_LINKS[i + 1]}
    if [[ -L $dst ]] && link_target_matches "$dst" "$src" && [[ -e $dst ]]; then continue; fi
    bad=$((bad + 1))
    if [[ -L $dst ]] && link_target_matches "$dst" "$src"; then echo "BROKEN   $dst -> $src (source missing)"
    elif [[ -L $dst ]]; then echo "WRONG    $dst -> $(readlink "$dst") (want $src)"
    elif [[ -e $dst ]]; then echo "REPLACED $dst is a real file, not a link to $src"
    else echo "MISSING  $dst (want a link to $src)"; fi
  done
  (( bad == 0 ))
}

# Reports things that make WezTerm read a different config than the linked one.
wezterm_shadow_status() {
  local bad=0
  # WezTerm reads ~/.wezterm.lua or $WEZTERM_CONFIG_FILE instead of the linked file.
  if [[ -e $HOME/.wezterm.lua || -L $HOME/.wezterm.lua ]]; then
    echo "SHADOW   $HOME/.wezterm.lua exists; WezTerm may load it instead of the linked config"
    bad=$((bad + 1))
  fi
  if [[ -n ${WEZTERM_CONFIG_FILE:-} && $WEZTERM_CONFIG_FILE != "$HOME/.config/wezterm/wezterm.lua" ]]; then
    echo "SHADOW   WEZTERM_CONFIG_FILE=$WEZTERM_CONFIG_FILE overrides the linked config"
    bad=$((bad + 1))
  fi
  (( bad == 0 ))
}

# Every agent session loads this file, so it is kept short; prune with the memory skill.
agents_md_length_status() {
  local lines
  lines=$(wc -l <"$REPO/agents/AGENTS.md" | tr -d ' ')
  (( lines <= 100 )) && return 0
  echo "LONG     $REPO/agents/AGENTS.md has $lines lines (cap 100); prune it with the memory skill"
  return 1
}

# The base drift report: links, WezTerm shadows and uncommitted edits (live here through the links,
# absent on other machines), then the memory file length. Only links and shadows fail it; DIRTY
# and LONG are advice. Returns 1 if any link or shadow problem was found.
base_status() {
  local links shadows bad=0 problems=0 total=$(( ${#BASE_LINKS[@]} / 2 )) dirty
  links=$(base_links_status) || bad=1
  [[ -z $links ]] || { echo "$links"; problems=$(wc -l <<<"$links" | tr -d ' '); }
  echo "base links ok=$((total - problems)) problems=$problems"
  shadows=$(wezterm_shadow_status) || bad=1
  [[ -z $shadows ]] || echo "$shadows"
  dirty=$(git -C "$REPO" status --porcelain 2>/dev/null | wc -l | tr -d ' ')
  if (( dirty )); then
    echo "DIRTY    $dirty uncommitted path(s) in $REPO; live here, missing on other machines until committed"
  fi
  agents_md_length_status || true
  (( bad == 0 ))
}

# Reports Brewfile commands that resolve somewhere other than Homebrew's bin: a copy from another
# installer earlier on PATH (uv's, a hand-built binary) silently wins and goes stale. Prints
# nothing when all is well. Returns 1 if any command is shadowed.
brew_shadow_status() {
  local prefix formula bin name found bad=0
  for prefix in /opt/homebrew /usr/local; do [[ -x $prefix/bin/brew ]] && break; done
  [[ -x $prefix/bin/brew ]] || return 0
  while read -r formula; do
    [[ -d $prefix/opt/$formula/bin ]] || continue
    for bin in "$prefix/opt/$formula/bin"/*; do
      name=${bin##*/}
      [[ -e $prefix/bin/$name ]] || continue
      found=$(command -v "$name" || true)
      [[ -z $found || $found == "$prefix/bin/$name" ]] && continue
      [[ $name == gh && $found -ef "$REPO/git/gh-guard.sh" ]] && continue
      echo "SHADOW   $name resolves to $found, not $prefix/bin/$name (brew \"$formula\")"
      bad=$((bad + 1))
    done
  done < <(sed -n 's/^brew "\([^"]*\)".*/\1/p' "$REPO/Brewfile")
  (( bad == 0 ))
}

# The tab bar inset and pill layout were checked on this nightly build; another build can shift
# them. Prints one line and returns 1 when the installed WezTerm differs; silent when it matches
# or is not installed. WEZTERM_APP overrides the binary (tests).
WEZTERM_KNOWN_GOOD=20261010-083911-e2a98e1b
wezterm_build_status() {
  local bin=${WEZTERM_APP:-/Applications/WezTerm.app/Contents/MacOS/wezterm} ver
  [[ -x $bin ]] || return 0
  # || true: set -e must not turn a failed version probe into an aborted bootstrap.
  ver=$("$bin" --version 2>/dev/null | awk '{print $2}') || true
  [[ $ver == "$WEZTERM_KNOWN_GOOD" ]] && return 0
  echo "BUILD    WezTerm is ${ver:-unknown}, the config was checked on $WEZTERM_KNOWN_GOOD; check the tab bar, then update WEZTERM_KNOWN_GOOD"
  return 1
}

# OMP is not a cask, so brew bundle cannot install it. Any version counts: `omp update` moves it,
# as /update does for the other agents, and the live tests are what catch a breaking release.
omp_status() {
  PATH="$HOME/.local/bin:$PATH" omp --version >/dev/null 2>&1 && return 0
  echo "DRIFT    omp is missing (rerun ./bootstrap.sh)"
  return 1
}

# A missing or broken guard lets every command through without a word, so check that it blocks.
guard_status() {
  local probe='{"hook_event_name":"PreToolUse","tool_name":"Bash","tool_input":{"command":"git reset --hard"}}'
  [[ $(PATH="$HOME/.local/bin:$PATH" cc-safety-net hook --coding-cli <<<"$probe" 2>/dev/null) == *'"deny"'* ]] \
    && return 0
  echo "DRIFT    cc-safety-net is missing or does not block (rerun ./bootstrap.sh)"
  return 1
}

# Smart quotes and auto-capitalization mangle pasted code; press-and-hold swallows held j/k in vim.
MACOS_DEFAULTS=(ApplePressAndHoldEnabled NSAutomaticQuoteSubstitutionEnabled NSAutomaticDashSubstitutionEnabled
  NSAutomaticPeriodSubstitutionEnabled NSAutomaticCapitalizationEnabled NSAutomaticSpellingCorrectionEnabled)
# Only the login home, so the tests' throwaway HOME never reads or writes the real global domain.
login_home() { [[ $HOME == "$(dscl . -read "/Users/$USER" NFSHomeDirectory 2>/dev/null | awk '{print $2}')" ]]; }
macos_defaults_status() {
  local key bad=0
  for key in "${MACOS_DEFAULTS[@]}"; do
    [[ $(defaults read -g "$key" 2>/dev/null) == 0 ]] && continue
    echo "DRIFT    defaults -g $key is not false"
    bad=1
  done
  return "$bad"
}

# One summary line per component check, with the check's own problem lines under it.
# A component that is not installed is skipped, not failed.
APPS_DIR=${BOOTSTRAP_APPS_DIR:-/Applications}
status_component() { # status_component <name> <command...>
  local name=$1 out rc=0 shown
  shift
  out=$("$@" 2>&1) || rc=$?
  if (( rc == 0 )); then echo "ok       $name"; return 0; fi
  shown="$*"
  echo "DRIFT    $name (check: ${shown//$REPO\//})"
  # Only problem lines: each checker marks them with a leading word, sync.py with a cross mark.
  grep -E '^(FAIL|WARN|ERROR|DRIFT|MISSING|BROKEN|WRONG|conflict)[[:space:]]|❌' <<<"$out" | head -15 | sed 's/^/         /'
  return 1
}
components_status() {
  local rc=0
  if [[ -d $APPS_DIR/iTerm.app ]]; then status_component iterm2 "$REPO/iterm2/install.sh" --check || rc=1
  else echo "skip     iterm2 (not installed)"; fi
  if [[ -d $APPS_DIR/Warp.app ]]; then status_component warp "$REPO/warp/install.sh" --check || rc=1
  else echo "skip     warp (not installed)"; fi
  status_component omp omp_status || rc=1
  status_component cc-safety-net guard_status || rc=1
  if login_home; then status_component "macos defaults" macos_defaults_status || rc=1
  else echo "skip     macos defaults (not the login home)"; fi
  status_component skills python3 "$REPO/skills/sync/sync.py" --audit --quiet || rc=1
  status_component "agent harnesses" python3 "$REPO/harness/apply.py" --check --profile mac || rc=1
  return "$rc"
}
