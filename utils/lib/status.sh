# shellcheck shell=bash
# Shared predicates (MACOS_DEFAULTS, login_home) plus the read-only drift
# checks dispatched by utils/lib/check.sh for dt. Each *_status prints only problem lines and returns 1 on drift.
# Needs REPO, BASE_LINKS, MAC_LINKS and abs_src (utils/lib/links.sh) and link_target_matches.

# Reports each base link that is not a live link to its source: one problem line per link, nothing
# when all is well. Returns 1 if any problem was found.
base_links_status() {
  local i j src dst bad=0 links=("${BASE_LINKS[@]}")
  # MAC_LINKS are installed on the Mac only; elsewhere drop just those rows from the caller's
  # list, so a native caller's extra links (gh, zshrc) are still checked.
  if [[ $(uname -s) != Darwin ]]; then
    local kept=()
    for (( i = 0; i < ${#links[@]}; i += 2 )); do
      for (( j = 0; j < ${#MAC_LINKS[@]}; j += 2 )); do
        if [[ ${links[i]} == "${MAC_LINKS[j]}" && ${links[i + 1]} == "${MAC_LINKS[j + 1]}" ]]; then continue 2; fi
      done
      kept+=("${links[i]}" "${links[i + 1]}")
    done
    links=("${kept[@]}")
  fi
  for (( i = 0; i < ${#links[@]}; i += 2 )); do
    abs_src "${links[i]}"
    src=$REPLY dst=${links[i + 1]}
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

# Reports Brewfile commands that resolve somewhere other than Homebrew's bin: a copy from another
# installer earlier on PATH (uv's, a hand-built binary) silently wins and goes stale. Prints
# nothing when all is well. Returns 1 if any command is shadowed.
brew_shadow_status() {
  local prefix formula bin name found bad=0
  for prefix in /opt/homebrew /usr/local; do [[ -x $prefix/bin/brew ]] && break; done
  [[ -x $prefix/bin/brew ]] || return 0
  while read -r formula; do
    # A tapped formula is `tap/name` in the Brewfile and plain `name` under opt.
    [[ -d $prefix/opt/${formula##*/}/bin ]] || continue
    for bin in "$prefix/opt/${formula##*/}/bin"/*; do
      name=${bin##*/}
      [[ -e $prefix/bin/$name ]] || continue
      found=$(command -v "$name" || true)
      [[ -z $found || $found == "$prefix/bin/$name" ]] && continue
      [[ $name == gh && $found -ef "$REPO/git/gh-guard.sh" ]] && continue
      echo "SHADOW   $name resolves to $found, not $prefix/bin/$name (brew \"$formula\")"
      bad=$((bad + 1))
    done
  done < <(sed -n 's/^brew "\([^"]*\)".*/\1/p' "$REPO/packages/Brewfile")
  (( bad == 0 ))
}

# Reports a shell where the linked gh guard is not the first gh on PATH: the real gh ahead of it
# skips the merge confirmation and the signature check. Each harness's shell sets PATH itself, so
# the answer belongs to the shell dt runs in, not to the machine.
gh_guard_status() {
  local guard=$HOME/.local/bin/gh found
  [[ $guard -ef $REPO/git/gh-guard.sh ]] || return 0
  found=$(command -v gh || true)
  [[ -z $found || $found -ef $guard ]] && return 0
  echo "SHADOW   gh resolves to $found, ahead of the guard $guard; put ~/.local/bin first on PATH (BOM.md, Git guards)"
  return 1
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

# The qwen-38 CLI and client profiles are normal bootstrap content; only local model files are opt-in.
LOCAL_LLM_LINK=$HOME/.local/bin/qwen-38
LOCAL_LLM_LLAMA_LINK=$HOME/.local/bin/qwen-38-llama
QWEN40_LINK=$HOME/.local/bin/qwen-40
qwen_cli_installed() { link_target_matches "$LOCAL_LLM_LINK" "$REPO/llm/local_llm.py"; }
qwen_llama_cli_installed() { link_target_matches "$LOCAL_LLM_LLAMA_LINK" "$REPO/llm/local_llm.py"; }
qwen40_cli_installed() { link_target_matches "$QWEN40_LINK" "$REPO/llm/qwen40.py"; }
# The weights are the opt-in: the linked client alone must not make dt offer a 17 GB pull
# whenever llm/ changes. A host with a model still reports a missing link or binary below.
local_llm_installed() { python3 "$REPO/llm/local_llm.py" has-model; }
local_llm_status() {
  local out rc=0
  local_llm_installed || return 0
  qwen_cli_installed \
    || { echo "WRONG    $LOCAL_LLM_LINK does not link to $REPO/llm/local_llm.py"; return 1; }
  qwen40_cli_installed \
    || { echo "WRONG    $QWEN40_LINK does not link to $REPO/llm/qwen40.py"; return 1; }
  [[ $(uname -s) != Linux ]] || qwen_llama_cli_installed \
    || { echo "WRONG    $LOCAL_LLM_LLAMA_LINK does not link to $REPO/llm/local_llm.py"; return 1; }
  out=$(python3 "$REPO/llm/local_llm.py" check) || rc=1
  [[ -z $out ]] || printf '%s\n' "$out"
  return "$rc"
}

# Rex is a la carte (dt setup --rex, BOM.md): the config link is the opt-in. The app reads
# these settings when it starts, except Remote Control, which a running app picks up.
REX_LINK=$HOME/.config/rex/init.lua
REX_DOMAIN=com.superlogical.rex
# Key, type and value of each setting bootstrap.sh writes and rex_status checks. The app is the Mac
# client's, so a Linux server keeps neither them nor the themes (BOM.md, Rex).
REX_SETTINGS=(
  Workspace.terminalCopyOnSelect bool true
  # The Brewfile's family; plain "JetBrains Mono" is only inside WezTerm, and Rex falls back without a word.
  Workspace.terminalFontName string "JetBrainsMono Nerd Font"
  Workspace.terminalFontPointSize float 14
  # Tabs in a column beside the panes, under their session; rex/init.lua's Cmd+Up/Down walk them.
  Workspace.tabStyle string vertical
  rex.client.remoteControl bool true
)
rex_installed() { [[ -L $REX_LINK ]]; }
# rex_setting_is <key> <type> <value>; defaults prints a true bool as 1.
rex_setting_is() {
  local got
  got=$(defaults read "$REX_DOMAIN" "$1" 2>/dev/null) || return 1
  if [[ $2 == bool ]]; then [[ $got == 1 ]]; else [[ $got == "$3" ]]; fi
}
# The app keeps imported themes as JSON inside one defaults key.
rex_themes_present() {
  local themes
  themes=$(defaults export "$REX_DOMAIN" - 2>/dev/null | plutil -extract 'Workspace\.customThemes' raw - 2>/dev/null |
    base64 -d 2>/dev/null) || return 1
  [[ $themes == *catppuccin-latte* && $themes == *catppuccin-mocha* ]]
}
rex_status() {
  local i out cli=0 rc=0
  rex_installed || return 0
  link_target_matches "$REX_LINK" "$REPO/rex/init.lua" && [[ -e $REX_LINK ]] \
    || { echo "WRONG    $REX_LINK does not link to $REPO/rex/init.lua"; rc=1; }
  if [[ $(uname -s) == Darwin ]]; then
    for (( i = 0; i < ${#REX_SETTINGS[@]}; i += 3 )); do
      rex_setting_is "${REX_SETTINGS[@]:i:3}" && continue
      echo "DRIFT    defaults $REX_DOMAIN ${REX_SETTINGS[i]} is not ${REX_SETTINGS[i + 2]} (run dt setup --rex)"
      rc=1
    done
  fi
  # 127: the app has not installed its server yet, so nothing can load the file.
  out=$("$REPO/rex/cli.sh" config check 2>&1) || cli=$?
  if (( cli != 0 && cli != 127 )); then echo "DRIFT    rex config check fails: ${out##*$'\n'} (see rex/cli.sh config check)"; rc=1; fi
  return "$rc"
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
