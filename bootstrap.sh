#!/usr/bin/env bash
# Idempotent Mac bootstrap. Phases, in order, each owning one layer:
#   1 base    brew, iTerm2, zsh, git, nvim, links to the global agent memory file
#   2 skills  use the shared skills/ directory in this repository
#   3 packs   install every registered pack, in NN order                     (private repos)
#   4 sync    skill links and MCP definitions; native bindings are agent-reconciled
# Usage: ./bootstrap.sh [--dry-run] [--add-pack <dir> [--order NN]]
#          [--git-hooks] [--no-sync] [--wezterm]
#        ./bootstrap.sh --secrets | --status | --fix-links | --remove-pack <name>
#          | --add-vault <dir> [--update] | --capture-vault <dir> | --remove-vault <dir>
#          (these run alone and exit)
#   --add-pack     register a pack (a folder laid out as in lib/packs.sh), then run as usual.
#                  --order NN (two digits, default 50) sets install order and file-name order.
#   --remove-pack  unregister a pack and remove the links it made; its folder is left alone.
#   --add-vault    seed a vault from obsidian/ and register it; existing settings are kept.
#   --update       with --add-vault, refresh differing shared settings in that vault.
#   --capture-vault copy vault changes back into obsidian/; review the diff before committing.
#   --remove-vault unregister a vault; its files are left alone.
#   --no-sync      skip phase 4.
#   --wezterm      also install WezTerm nightly (iTerm2 is the default terminal).
#   --git-hooks    run `pre-commit install` in this repo, so the gitleaks hook runs on
#                  commit (writes .git/hooks/pre-commit; opt-in, like the other hooks).
#   --secrets      only set up ~/.config/secrets/{work,personal}.env from templates plus pack
#                  overlays (no brew, no links): creates missing files, appends names they lack,
#                  fixes loose modes, reports set/empty names.
#   --fix-links    repair base links, migrate the legacy gh guard and managed git config; real
#                  files and foreign links are reported, never moved aside or replaced
#                  (the full run owns backing those up, and --status names them first).
#   --status       read-only drift report: base links, WezTerm config shadows and build, Brewfile
#                  commands shadowed on PATH, uncommitted edits, packs and vaults, then one line per
#                  component check (iTerm2, Warp, OMP pin, macOS defaults, skill links, agent
#                  harness configs); exits 1 if anything is MISSING or DRIFT.
# Existing files are moved aside (*.pre-bootstrap.<timestamp>), never deleted.
set -euo pipefail

DRY=0
SECRETS=0
GITHOOKS=0
WEZTERM=0
SYNC=1
STATUS=0
FIXLINKS=0
INCOMPLETE=0
ADD_PACK=""
ADD_ORDER=""
REMOVE_PACK=""
ADD_VAULT=""
CAPTURE_VAULT=""
REMOVE_VAULT=""
UPDATE=0
usage="use --dry-run, --add-pack <dir> [--order NN], --remove-pack <name>, --add-vault <dir> [--update], --capture-vault <dir>, --remove-vault <dir>, --status, --fix-links, --secrets, --no-sync, --wezterm and/or --git-hooks"
while (( $# )); do
  case $1 in
    --dry-run) DRY=1 ;;
    --wezterm) WEZTERM=1 ;;
    --secrets) SECRETS=1 ;;
    --git-hooks) GITHOOKS=1 ;;
    --no-sync) SYNC=0 ;;
    --status) STATUS=1 ;;
    --fix-links) FIXLINKS=1 ;;
    --add-pack) [[ $# -ge 2 ]] || { echo "--add-pack needs a folder"; exit 2; }; ADD_PACK=$2; shift ;;
    --order) [[ $# -ge 2 ]] || { echo "--order needs two digits"; exit 2; }; ADD_ORDER=$2; shift ;;
    --remove-pack) [[ $# -ge 2 ]] || { echo "--remove-pack needs a name"; exit 2; }; REMOVE_PACK=$2; shift ;;
    --add-vault) [[ $# -ge 2 ]] || { echo "--add-vault needs a folder"; exit 2; }; ADD_VAULT=$2; shift ;;
    --capture-vault) [[ $# -ge 2 ]] || { echo "--capture-vault needs a folder"; exit 2; }; CAPTURE_VAULT=$2; shift ;;
    --remove-vault) [[ $# -ge 2 ]] || { echo "--remove-vault needs a folder"; exit 2; }; REMOVE_VAULT=$2; shift ;;
    --update) UPDATE=1 ;;
    *) echo "unknown option: $1 ($usage)"; exit 2 ;;
  esac
  shift
done
[[ -z $ADD_ORDER || -n $ADD_PACK ]] || { echo "--order only goes with --add-pack"; exit 2; }
[[ $UPDATE -eq 0 || -n $ADD_VAULT ]] || { echo "--update only goes with --add-vault"; exit 2; }
vault_actions=0
[[ -z $ADD_VAULT ]] || vault_actions=$((vault_actions + 1))
[[ -z $CAPTURE_VAULT ]] || vault_actions=$((vault_actions + 1))
[[ -z $REMOVE_VAULT ]] || vault_actions=$((vault_actions + 1))
(( vault_actions <= 1 )) || { echo "choose one vault action"; exit 2; }
if (( vault_actions )); then
  [[ -z $ADD_PACK && -z $REMOVE_PACK && -z $ADD_ORDER && $SYNC -eq 1 ]] &&
    (( ! STATUS && ! FIXLINKS && ! SECRETS && ! GITHOOKS && ! WEZTERM )) || {
    echo "vault actions run alone (with --dry-run and optional --update)"; exit 2;
  }
fi

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
STAMP="$(date +%Y%m%d-%H%M%S)"
. "$REPO/lib/common.sh"
. "$REPO/lib/secrets.sh"
. "$REPO/lib/packs.sh"
. "$REPO/lib/vaults.sh"
. "$REPO/lib/vscode.sh"


# Every link the base layer owns, as source then target. The install and --status both read this
# list, so a new link is checked the moment it is added.
BASE_LINKS=(
  zsh/zshrc                         "$HOME/.zshrc"
  zsh/starship.toml                 "$HOME/.config/starship.toml"
  git/ignore                        "$HOME/.config/git/ignore"
  git/guard/protect-branches.sh     "$HOME/.config/git/protect-branches"
  git/guard/protect-refs.sh         "$HOME/.config/git/protect-refs"
  git/guard/warn-leave-main.sh      "$HOME/.config/git/warn-leave-main"
  git/template                      "$HOME/.config/git/template"
  git/tidy.sh                       "$HOME/.local/bin/git-tidy"
  wezterm/wezterm.lua               "$HOME/.config/wezterm/wezterm.lua"
  wezterm/lib                       "$HOME/.config/wezterm/lib"
  nvim                              "$HOME/.config/nvim"
  wezterm/notify.sh                 "$HOME/.local/bin/wezterm-notify"
  wezterm/codex-notify.sh           "$HOME/.local/bin/wezterm-notify-codex"
  wezterm/opencode/wezterm-notify.js "$HOME/.config/opencode/plugins/wezterm-notify.js"
  # Warm Claude orange, so a Claude pane does not look like the Catppuccin WezTerm around it.
  claude/themes/claude-orange.json  "$HOME/.claude/themes/claude-orange.json"
  agents/memory-context.sh          "$HOME/.local/bin/agent-memory-context"
  # The one global agent memory file is versioned here so every machine gets the same rules;
  # the harness pointers below go through ~/AGENTS.md, so it is linked first.
  agents/AGENTS.md                  "$HOME/AGENTS.md"
  "$HOME/AGENTS.md"                 "$HOME/.codex/AGENTS.md"
  "$HOME/AGENTS.md"                 "$HOME/.config/opencode/AGENTS.md"
  "$HOME/AGENTS.md"                 "$HOME/.gemini/GEMINI.md"
)
abs_src() { if [[ $1 == /* ]]; then echo "$1"; else echo "$REPO/$1"; fi; }

# Reports each base link that is not a live link to its source, things that make WezTerm read a
# different config, and uncommitted edits (live here through the links, absent on other machines).
# Prints nothing per link when all is well. Returns 1 if any problem was found.
base_status() {
  local i src dst ok=0 bad=0 dirty
  for (( i = 0; i < ${#BASE_LINKS[@]}; i += 2 )); do
    src=$(abs_src "${BASE_LINKS[i]}") dst=${BASE_LINKS[i + 1]}
    if [[ -L $dst ]] && link_target_matches "$dst" "$src" && [[ -e $dst ]]; then
      ok=$((ok + 1)); continue
    fi
    bad=$((bad + 1))
    if [[ -L $dst ]] && link_target_matches "$dst" "$src"; then echo "BROKEN   $dst -> $src (source missing)"
    elif [[ -L $dst ]]; then echo "WRONG    $dst -> $(readlink "$dst") (want $src)"
    elif [[ -e $dst ]]; then echo "REPLACED $dst is a real file, not a link to $src"
    else echo "MISSING  $dst (want a link to $src)"; fi
  done
  echo "base links ok=$ok problems=$bad"
  # WezTerm reads ~/.wezterm.lua or $WEZTERM_CONFIG_FILE instead of the linked file.
  if [[ -e $HOME/.wezterm.lua || -L $HOME/.wezterm.lua ]]; then
    echo "SHADOW   $HOME/.wezterm.lua exists; WezTerm may load it instead of the linked config"
    bad=$((bad + 1))
  fi
  if [[ -n ${WEZTERM_CONFIG_FILE:-} && $WEZTERM_CONFIG_FILE != "$HOME/.config/wezterm/wezterm.lua" ]]; then
    echo "SHADOW   WEZTERM_CONFIG_FILE=$WEZTERM_CONFIG_FILE overrides the linked config"
    bad=$((bad + 1))
  fi
  dirty=$(git -C "$REPO" status --porcelain 2>/dev/null | wc -l | tr -d ' ')
  if (( dirty )); then
    echo "DIRTY    $dirty uncommitted path(s) in $REPO; live here, missing on other machines until committed"
  fi
  # Every agent session loads this file, so it is kept short; prune with the memory skill.
  local lines
  lines=$(wc -l <"$REPO/agents/AGENTS.md" | tr -d ' ')
  (( lines > 100 )) && echo "LONG     $REPO/agents/AGENTS.md has $lines lines (cap 100); prune it with the memory skill"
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

# OMP is pinned: newer builds changed the profile format. Not a cask, so brew bundle cannot do it.
OMP_VERSION=18.12.2
omp_status() {
  local have
  have=$(PATH="$HOME/.local/bin:$PATH" omp --version 2>/dev/null | head -1) || true
  [[ $have == "omp/$OMP_VERSION" ]] && return 0
  echo "DRIFT    omp is ${have:-missing}, want omp/$OMP_VERSION (rerun ./bootstrap.sh)"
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
  if login_home; then status_component "macos defaults" macos_defaults_status || rc=1
  else echo "skip     macos defaults (not the login home)"; fi
  status_component skills python3 "$REPO/skills/sync/sync.py" --audit --quiet || rc=1
  status_component "agent harnesses" python3 "$REPO/harness/apply.py" --check --profile mac || rc=1
  return "$rc"
}

# Repairs missing base links and links into the retired ~/bootstrap checkout. A real file or a
# foreign link at a destination is reported and left alone. Every base link ok counts toward success.
fix_links() {
  local i src dst ok=0 skip=0
  for (( i = 0; i < ${#BASE_LINKS[@]}; i += 2 )); do
    src=$(abs_src "${BASE_LINKS[i]}") dst=${BASE_LINKS[i + 1]}
    if [[ -L $dst ]] && { link_target_matches "$dst" "$src" || legacy_bootstrap_link_matches "$dst"; }; then
      link_to "$src" "$dst" backup
      ok=$((ok + 1)); continue
    fi
    if [[ -e $dst || -L $dst ]]; then
      echo "SKIP     $dst exists and is not a link to $src; fix it by hand"
      skip=$((skip + 1))
      continue
    fi
    link_to "$src" "$dst" backup
    ok=$((ok + 1))
  done
  echo "base links ok=$ok skip=$skip"
  migrate_legacy_gh_guard
  (( skip == 0 ))
}

migrate_legacy_gh_guard() {
  local src=$REPO/git/gh-guard.sh dst=$HOME/.local/bin/gh
  if [[ -L $dst && $dst -ef $HOME/bootstrap/git/gh-guard.sh ]]; then
    link_to "$src" "$dst" backup
  fi
}

# git_global_block turns on SSH commit signing only when this key exists, so a new Mac without one
# would silently make unsigned commits. Generating it prompts for a passphrase; only the login home,
# so tests never block on it. Uploading stays manual: the right gh account depends on GH_CONFIG_DIR.
ssh_key_setup() {
  local key=$HOME/.ssh/id_ed25519 email signers=$HOME/.ssh/allowed_signers line
  login_home || return 0
  email=$(git config --file "$HOME/.gitconfig.local" --get user.email 2>/dev/null) || true
  if [[ ! -f $key ]]; then
    if [[ -z $email ]]; then echo "ssh: no $key and no email in ~/.gitconfig.local yet; set it, then re-run"; return 0; fi
    if (( DRY )); then echo "[dry-run] ssh-keygen -t ed25519 -C $email -f $key"; return 0; fi
    [[ -t 0 ]] || { echo "ssh: no $key; re-run from a terminal to create it (it asks for a passphrase)"; return 0; }
    echo "ssh: creating $key for $email (choose a passphrase; the keychain remembers it)"
    mkdir -p "$HOME/.ssh" && chmod 700 "$HOME/.ssh"
    ssh-keygen -t ed25519 -C "$email" -f "$key" || { echo "ssh: ssh-keygen failed"; INCOMPLETE=1; return 0; }
    ssh-add --apple-use-keychain "$key" || echo "ssh: add it to the agent later: ssh-add --apple-use-keychain $key"
    echo "ssh: upload it for each gh account: gh ssh-key add $key.pub --type authentication; gh ssh-key add $key.pub --type signing"
  fi
  [[ -n $email && -f $key.pub ]] || return 0
  line="$email $(cut -d' ' -f1,2 "$key.pub")"
  # Any line naming this public key already lets git verify it, whatever else that line says.
  grep -qF "$(cut -d' ' -f2 "$key.pub")" "$signers" 2>/dev/null && return 0
  echo "append   $signers (signing key for $email)"
  (( DRY )) || printf '%s\n' "$line" >>"$signers"
}

# ~/.gitconfig stays a real local file; only its managed block is regenerated and backed up.
git_global_block() {
  local gh key=$HOME/.ssh/id_ed25519.pub url
  gh=$(type -ap gh | while IFS= read -r candidate; do
    [[ $candidate -ef "$REPO/git/gh-guard.sh" || $candidate -ef "$HOME/bootstrap/git/gh-guard.sh" ]] && continue
    printf '%s\n' "$candidate"
    break
  done)
  echo "# bootstrap: begin (managed block, rewritten on each run; put your own settings below it)"
  if [[ -f $key ]]; then
    printf '[gpg]\n\tformat = ssh\n[gpg "ssh"]\n\tallowedSignersFile = ~/.ssh/allowed_signers\n'
    printf '[commit]\n\tgpgsign = true\n[user]\n\tsigningkey = %s\n' "$key"
  fi
  printf '[include]\n\tpath = %s/git/gitconfig\n' "$REPO"
  if [[ -n $gh ]]; then
    # Absolute path: GUI apps start git with a minimal PATH that lacks Homebrew.
    for url in https://github.com https://gist.github.com; do
      printf '[credential "%s"]\n\thelper =\n\thelper = !%s auth git-credential\n' "$url" "$gh"
    done
  fi
  echo "# bootstrap: end"
}

git_global_setup() {
  local dst=$HOME/.gitconfig new rest
  # Legacy and current tracked-file links must become a real file before machine settings are added.
  if [[ -L $dst && ( $dst -ef "$REPO/git/gitconfig" || $dst -ef "$HOME/bootstrap/git/gitconfig" ) ]]; then
    echo "unlink   $dst (was a link into this repo)"
    run rm "$dst"
  elif [[ -L $dst ]]; then
    echo "SKIP     $dst is a link to somewhere else; writing through it is not safe, fix it by hand"
    return
  fi
  rest=""
  [[ -f $dst && ! -L $dst ]] && rest=$(sed '/^# bootstrap: begin/,/^# bootstrap: end/d' "$dst")
  new=$(git_global_block; if [[ -n $rest ]]; then printf '%s\n' "$rest"; fi)
  if [[ -f $dst && ! -L $dst && "$new" == "$(cat "$dst")" ]]; then
    echo "ok       $dst"
    return
  fi
  if [[ -f $dst && ! -L $dst ]]; then
    echo "backup   $dst -> $dst.pre-bootstrap.$STAMP"
    run cp "$dst" "$dst.pre-bootstrap.$STAMP"
  fi
  echo "write    $dst (managed block)"
  (( DRY )) || printf '%s\n' "$new" > "$dst"
}

# Modes that run alone, before anything touches the machine.
if (( STATUS )); then
  rc=0
  base_status || rc=1
  brew_shadow_status || rc=1
  wezterm_build_status || rc=1
  echo "base      $REPO ($(git -C "$REPO" rev-parse --short HEAD 2>/dev/null || echo untracked))"
  echo "skills    $REPO/skills"
  packs_status || rc=1
  vault_status=$(vaults_status)
  printf '%s\n' "$vault_status"
  if [[ $vault_status =~ (^|$'\n')DRIFT[[:space:]] ||
        $vault_status =~ missing=[1-9] || $vault_status =~ [[:space:]]MISSING[[:space:]] ]]; then rc=1; fi
  components_status || rc=1
  secrets_hint
  exit $rc
fi
if (( FIXLINKS )); then
  rc=0
  fix_links || rc=$?
  git_global_setup
  exit $rc
fi
if [[ -n $ADD_VAULT ]]; then
  command -v git >/dev/null && command -v jq >/dev/null || { echo 'vault: git and jq are required' >&2; exit 1; }
  if (( UPDATE )); then vault_add "$ADD_VAULT" update; else vault_add "$ADD_VAULT"; fi
  exit
fi
if [[ -n $CAPTURE_VAULT ]]; then vault_capture "$CAPTURE_VAULT"; exit; fi
if [[ -n $REMOVE_VAULT ]]; then vault_remove "$REMOVE_VAULT"; exit; fi
[[ -z $REMOVE_PACK ]] || { pack_remove "$REMOVE_PACK" || exit 1; exit 0; }
if (( SECRETS )); then
  secrets_setup
  exit 0
fi

[[ "$(uname -s)" == "Darwin" ]] || { echo "macOS only (Windows is not covered yet)"; exit 1; }

# A brand new Mac has no Homebrew. Its official installer asks for the admin password and installs
# the Command Line Tools it needs, so it runs in the foreground; anything else waits for a rerun.
if ! command -v brew >/dev/null; then
  if (( DRY )); then
    echo "[dry-run] install Homebrew from https://brew.sh (asks for the admin password)"
  elif [[ -t 0 ]]; then
    echo "Homebrew missing; running its installer from https://brew.sh"
    /bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)" \
      || { echo "Homebrew install failed; fix the message above, then re-run."; exit 1; }
    for prefix in /opt/homebrew /usr/local; do
      [[ -x $prefix/bin/brew ]] && { eval "$("$prefix/bin/brew" shellenv)"; break; }
    done
    command -v brew >/dev/null || { echo "Homebrew installed but not found; open a new shell, then re-run."; exit 1; }
  else
    echo "Homebrew missing; run ./bootstrap.sh from a terminal so its installer can ask for the password."
    exit 1
  fi
fi

# A cask for an app installed by hand (iTerm2, VS Code) makes bundle exit non-zero; the rest still installs.
if ! run brew bundle --no-upgrade --file="$REPO/Brewfile"; then
  echo "brew bundle: failed; resolve missing packages or existing app conflicts shown above."
  INCOMPLETE=1
fi

if (( WEZTERM )); then
  if [[ -d /Applications/WezTerm.app ]]; then echo "ok       WezTerm installed"; else run brew install --cask wezterm@nightly; fi
fi

if ! omp_status >/dev/null; then
  if (( DRY )); then echo "[dry-run] install OMP $OMP_VERSION to ~/.local/bin"
  else curl -fsSL https://raw.githubusercontent.com/can1357/oh-my-pi/main/scripts/install.sh | bash -s -- --binary --ref "v$OMP_VERSION"
  fi
fi

if (( DRY )); then "$REPO/iterm2/install.sh" --dry-run; else "$REPO/iterm2/install.sh"; fi
# Warp is installed by hand and opt-in; configure it only where it is installed.
if [[ -d /Applications/Warp.app ]]; then
  if (( DRY )); then "$REPO/warp/install.sh" --dry-run; else "$REPO/warp/install.sh"; fi
fi

if login_home; then
  for key in "${MACOS_DEFAULTS[@]}"; do run defaults write -g "$key" -bool false; done
fi

# Only when WezTerm is opted in: the tab bar layout depends on this build (see wezterm_build_status).
(( WEZTERM )) && { wezterm_build_status || true; }

ssh_key_setup
migrate_legacy_gh_guard
git_global_setup
# Without the local file commits have no author; the tracked config holds no identity.
[[ -e $HOME/.gitconfig.local ]] || echo "git: no ~/.gitconfig.local; copy git/gitconfig.local.example there and set your name and email"
for (( i = 0; i < ${#BASE_LINKS[@]}; i += 2 )); do
  link_to "$(abs_src "${BASE_LINKS[i]}")" "${BASE_LINKS[i + 1]}" backup
done

# Claude Code gets an @import line instead of a link, and an existing CLAUDE.md is left alone.
if [[ ! -e $HOME/.claude/CLAUDE.md ]]; then
  echo "create   $HOME/.claude/CLAUDE.md -> @$HOME/AGENTS.md"
  run mkdir -p "$HOME/.claude"
  (( DRY )) || printf '@%s/AGENTS.md\n' "$HOME" > "$HOME/.claude/CLAUDE.md"
fi

# wezterm.lua runs panes in the app's own mux server so closing a window keeps them alive.
if (( WEZTERM )); then
  [[ -x /Applications/WezTerm.app/Contents/MacOS/wezterm-mux-server ]] \
    || echo "warning: wezterm-mux-server not found; reattach-after-close will not work"
fi

run mkdir -p "$HOME/.zshrc.d"

# harness/ owns the keys this repo sets in agent configs (harness/managed.json): notify hooks, the
# merge gate and the secret-store read deny. Each change backs the file up; the rest is the user's.
harness_args=(--profile mac --stamp "$STAMP")
(( DRY )) && harness_args+=(--dry-run)
python3 "$REPO/harness/apply.py" "${harness_args[@]}" || INCOMPLETE=1

# Optional: turn on the gitleaks pre-commit hook in this repo. Opt-in because it writes
# into each repo's .git/hooks; pre-commit install is safe to repeat.
git_hooks() {
  command -v pre-commit >/dev/null || { echo "git-hooks: pre-commit not installed (brew bundle adds it)"; return; }
  # -e, not -d: in a git worktree .git is a file pointing at the main repo.
  [[ -f $REPO/.pre-commit-config.yaml && -e $REPO/.git ]] || return 0
  echo "hook     pre-commit install in $REPO"
  (( DRY )) || (cd "$REPO" && pre-commit install --hook-type pre-commit --hook-type pre-push >/dev/null)
}


# opencode: the plugin is linked above, but the shared service loads plugins once at start.
if command -v opencode >/dev/null; then
  echo "opencode: restart the service from a fresh shell to load the plugin: opencode service restart"
  echo "opencode: MCP consumers load only named variables via $REPO/skills/shared/credential_exec.py; do not source credential files into the global shell"
elif (( DRY )); then
  echo "[dry-run] install OpenCode CLI to ~/.opencode/bin"
else
  echo "opencode: installing CLI to ~/.opencode/bin"
  curl -fsSL https://opencode.ai/v2/install | OPENCODE_INSTALL_DIR="$HOME/.opencode/bin" bash -s -- --no-modify-path
fi

# Phase 3, packs: register (once) and install every pack, in NN order.
[[ -z $ADD_PACK ]] || pack_add "$ADD_PACK" "${ADD_ORDER:-$PACK_DEFAULT_ORDER}" || exit 1
# A failed pack sets INCOMPLETE; the remaining phases still run.
packs_install_all || true

vscode_setup

# Phase 4, sync: update skill links and prepare definitions without rewriting native MCP bindings.
# It runs after packs; consumer-specific reconciliation preserves scoped readers and permissions.
agent_sync() {
  local sync=$REPO/skills/sync master=$HOME/.secrets/mcp.json template
  (( SYNC )) || { echo "sync: skipped (--no-sync)"; return; }
  if [[ ! -f $sync/sync.py ]]; then
    echo "sync: $sync/sync.py not found; skills not linked into the agents"
    INCOMPLETE=1
    return
  fi
  echo "== agent-sync: skills into each agent"
  if (( DRY )); then
    python3 "$sync/sync.py" --audit || { echo "WARN     sync.py audit failed"; INCOMPLETE=1; }
  else
    python3 "$sync/sync.py" || { echo "WARN     sync.py failed; re-run it by hand"; INCOMPLETE=1; }
  fi
  template=$sync/references/mcp.example.json
  if [[ ! -e $master && ! -L $master && ! -f $template ]]; then
    echo "sync: no MCP master at $master or template at $template; MCP setup skipped"
    return
  fi
  if (( DRY )) && [[ ! -e $master && ! -L $master ]]; then
    echo "[dry-run] create $master (700 directory, 600 file) from $template"
    return
  fi
  python3 "$REPO/lib/mcp_seed.py" "$template" "$master" || { INCOMPLETE=1; return; }
  # The bulk writer can overwrite scoped commands and each consumer's reviewed permission choices.
  echo "MCP bindings: reconcile native entries using docs/operations.md#secrets; no automatic rewrite"
}
agent_sync
(( GITHOOKS )) && git_hooks

# A dry run made no links, so checking them would only report every one as missing.
(( DRY )) || base_status | grep -v '^base links ok=[0-9]* problems=0$' || true
if (( INCOMPLETE )); then
  echo "Incomplete: setup needs attention; see messages above."
else
  echo "Done. Open a new WezTerm window. Machine-specific shell config goes in ~/.zshrc.d/*.zsh."
fi
echo "Layers and packs: ./bootstrap.sh --status"
secrets_hint
[[ -x $REPO/.git/hooks/pre-commit ]] || (( GITHOOKS )) || echo "The gitleaks pre-commit hook is not enabled in this repo: ./bootstrap.sh --git-hooks"
exit "$INCOMPLETE"
