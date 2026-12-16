# shellcheck shell=bash
# Shared predicates (MACOS_DEFAULTS, login_home) plus the read-only drift
# checks dispatched by utils/lib/check.sh for dt. Each *_status prints only problem lines and returns 1 on drift.
# Needs REPO and link_target_matches. The base-links status moved to lib/shell/links.sh
# with the link mechanism; check.sh passes it only the caller's platform rows. The gh-guard,
# local-LLM and rex probes moved to their owners (git/status.sh, llm/status.sh, rex/status.sh),
# run by dt from their own component manifests; this file keeps what no owner package claims.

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
  echo "DRIFT    omp is missing (run dt setup)"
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

# shellcheck disable=SC2034  # read by utils/lib/check.sh
APPS_DIR=${BOOTSTRAP_APPS_DIR:-/Applications}
