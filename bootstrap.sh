#!/usr/bin/env bash
# Idempotent Mac bootstrap. Phases, in order, each owning one layer:
#   1 base    brew, iTerm2, zsh, git, nvim, links to the global agent memory file
#   2 skills  use the shared skills/ directory in this repository
#   3 packs   install every registered pack, in NN order                     (private repos)
#   4 sync    skill links and MCP definitions; native bindings are agent-reconciled
# Usage: ./bootstrap.sh [--dry-run] [--add-pack <dir> [--order NN]]
#          [--agent-hooks] [--git-hooks] [--no-sync] [--wezterm]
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
#   --agent-hooks  also wire wezterm-notify into Claude Code's hooks (edits ~/.claude/settings.json,
#                  keeping a backup); needed for the agent status colors and notifications.
#   --wezterm      also install WezTerm nightly (iTerm2 is the default terminal).
#   --git-hooks    run `pre-commit install` in this repo, so the gitleaks hook runs on
#                  commit (writes .git/hooks/pre-commit; opt-in, like the other hooks).
#   --secrets      only set up ~/.config/secrets/{work,personal}.env from templates plus pack
#                  overlays (no brew, no links): creates missing files, appends names they lack,
#                  fixes loose modes, reports set/empty names.
#   --fix-links    repair base links, migrate the legacy gh guard and managed git config; real
#                  files and foreign links are reported, never moved aside or replaced
#                  (the full run owns backing those up, and --status names them first).
#   --status       show base link health, WezTerm config shadows and build, Brewfile commands
#                  shadowed by another install on PATH, uncommitted edits, the layers and the
#                  registered packs; exits 1 if a base link, the WezTerm config or build, or a
#                  brew command is off.
# Existing files are moved aside (*.pre-bootstrap.<timestamp>), never deleted.
set -euo pipefail

DRY=0
HOOKS=0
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
usage="use --dry-run, --add-pack <dir> [--order NN], --remove-pack <name>, --add-vault <dir> [--update], --capture-vault <dir>, --remove-vault <dir>, --status, --fix-links, --secrets, --no-sync, --agent-hooks, --wezterm and/or --git-hooks"
while (( $# )); do
  case $1 in
    --dry-run) DRY=1 ;;
    --agent-hooks) HOOKS=1 ;;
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
    (( ! STATUS && ! FIXLINKS && ! SECRETS && ! HOOKS && ! GITHOOKS && ! WEZTERM )) || {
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
  packs_status
  vault_status=$(vaults_status)
  printf '%s\n' "$vault_status"
  if [[ $vault_status =~ (^|$'\n')DRIFT[[:space:]] ||
        $vault_status =~ missing=[1-9] || $vault_status =~ [[:space:]]MISSING[[:space:]] ]]; then rc=1; fi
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
[[ -z $REMOVE_PACK ]] || { pack_remove "$REMOVE_PACK"; exit 0; }
if (( SECRETS )); then
  secrets_setup
  exit 0
fi

[[ "$(uname -s)" == "Darwin" ]] || { echo "macOS only (Windows is not covered yet)"; exit 1; }

if ! command -v brew >/dev/null; then
  echo "Homebrew missing; install it from https://brew.sh, then re-run."
  exit 1
fi

# A cask for an app installed by hand (iTerm2, VS Code) makes bundle exit non-zero; the rest still installs.
if ! run brew bundle --no-upgrade --file="$REPO/Brewfile"; then
  echo "brew bundle: failed; resolve missing packages or existing app conflicts shown above."
  INCOMPLETE=1
fi

install_zsh_plugin() {
  local name=$1 version=$2 url=$3 sha256=$4 entry=$5 root="$HOME/.local/share/dotfiles/zsh-plugins"
  local target="$root/$name/$version" tmp archive
  [[ -f $target/$entry ]] && return 0
  if (( DRY )); then echo "[dry-run] install $name $version to $target"; return 0; fi
  mkdir -p "$root/$name"
  tmp=$(mktemp -d "$root/$name/.install.XXXXXX")
  archive="$tmp/source.tar.gz"
  if ! curl -fsSL "$url" -o "$archive" \
    || ! printf '%s  %s\n' "$sha256" "$archive" | shasum -a 256 -c - >/dev/null \
    || ! tar -xzf "$archive" -C "$tmp"; then
    echo "zsh plugin install failed: $name $version"
    rm -rf "$tmp"
    INCOMPLETE=1
    return 0
  fi
  if [[ ! -f $tmp/$name-$version/$entry ]]; then
    echo "zsh plugin archive has unexpected contents: $name $version"
    rm -rf "$tmp"
    INCOMPLETE=1
    return 0
  fi
  mv "$tmp/$name-$version" "$target"
  rm -rf "$tmp"
}

# These plugins are source-only Homebrew formulae without bottles for this macOS release.
install_zsh_plugin zsh-autosuggestions 0.7.1 \
  https://github.com/zsh-users/zsh-autosuggestions/archive/refs/tags/v0.7.1.tar.gz \
  0df7affff21cd87ed298e6a3970ed08a1dd66a6efa676454ee5b091ad503badf zsh-autosuggestions.zsh
install_zsh_plugin zsh-syntax-highlighting 0.8.0 \
  https://github.com/zsh-users/zsh-syntax-highlighting/archive/refs/tags/0.8.0.tar.gz \
  5981c19ebaab027e356fe1ee5284f7a021b89d4405cc53dc84b476c3aee9cc32 zsh-syntax-highlighting.zsh

if (( WEZTERM )); then
  if [[ -d /Applications/WezTerm.app ]]; then echo "ok       WezTerm installed"; else run brew install --cask wezterm@nightly; fi
fi

# OMP is pinned: newer builds changed the profile format. Not a cask, so brew bundle cannot do it.
if [[ $(PATH="$HOME/.local/bin:$PATH" omp --version 2>/dev/null | head -1) != 'omp/18.12.2' ]]; then
  if (( DRY )); then echo "[dry-run] install OMP 18.12.2 to ~/.local/bin"
  else curl -fsSL https://raw.githubusercontent.com/can1357/oh-my-pi/main/scripts/install.sh | bash -s -- --binary --ref v18.12.2
  fi
fi

if (( DRY )); then "$REPO/iterm2/install.sh" --dry-run; else "$REPO/iterm2/install.sh"; fi
# Warp is installed by hand and opt-in; configure it only where it is installed.
if [[ -d /Applications/Warp.app ]]; then
  if (( DRY )); then "$REPO/warp/install.sh" --dry-run; else "$REPO/warp/install.sh"; fi
fi

# Wave is opt-in too (brew install --cask wave); configure it only where it is installed.
if [[ -d /Applications/Wave.app ]]; then
  if (( DRY )); then "$REPO/wave/install.sh" --dry-run; else "$REPO/wave/install.sh"; fi
fi

# Smart quotes and auto-capitalization mangle pasted code; press-and-hold swallows held j/k in vim.
# Only on the login home, so the tests' throwaway HOME never writes the real global domain.
if [[ $HOME == "$(dscl . -read "/Users/$USER" NFSHomeDirectory 2>/dev/null | awk '{print $2}')" ]]; then
  for key in ApplePressAndHoldEnabled NSAutomaticQuoteSubstitutionEnabled NSAutomaticDashSubstitutionEnabled \
             NSAutomaticPeriodSubstitutionEnabled NSAutomaticCapitalizationEnabled NSAutomaticSpellingCorrectionEnabled; do
    run defaults write -g "$key" -bool false
  done
fi

# Only when WezTerm is opted in: the tab bar layout depends on this build (see wezterm_build_status).
(( WEZTERM )) && { wezterm_build_status || true; }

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

# Optional: wire wezterm-notify into Claude Code's hooks. Off by default because it edits a file
# that holds personal settings; it only adds what is missing and backs the file up first.
if (( HOOKS )); then
  if (( DRY )); then "$REPO/wezterm/agent-hooks.sh" --dry-run; else "$REPO/wezterm/agent-hooks.sh"; fi
fi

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
[[ -z $ADD_PACK ]] || pack_add "$ADD_PACK" "${ADD_ORDER:-$PACK_DEFAULT_ORDER}"
packs_install_all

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
  if [[ ! -e $master && ! -L $master ]]; then
    template=$sync/references/mcp.example.json
    if [[ ! -f $template ]]; then
      echo "sync: no MCP master at $master or template at $template; MCP setup skipped"
      return
    fi
    echo "create   $master from $template (empty server list; examples saved separately)"
    if (( DRY )); then
      echo "[dry-run] create private directory (700) and MCP config (600)"
      echo "MCP bindings: reconcile native entries after the starter config is created"
      return
    fi
    # Disabled entries actively remove servers, so examples stay outside the managed server map.
    # Exclusive creation also protects a config created by another process during this run.
    if ! python3 - "$template" "$master" <<'PY'
import json, os, sys
from pathlib import Path
template, master = map(Path, sys.argv[1:])
data = json.loads(template.read_text())
examples = data.pop('mcpServers')
for server in examples.values():
    server['enabled'] = False
data['_exampleServers'] = examples
data['mcpServers'] = {}
data['_readme'] = data.get('_readme', '') + ' Copy entries from _exampleServers into mcpServers and enable only the servers you use.'
os.umask(0o077)
master.parent.mkdir(parents=True, exist_ok=True)
master.parent.chmod(0o700)
with master.open('x') as stream:
    json.dump(data, stream, indent=2)
    stream.write('\n')
PY
    then
      echo "WARN     sync: could not create $master; MCP servers not synced"
      INCOMPLETE=1
      return
    fi
  fi
  if [[ ! -f $master ]]; then
    echo "WARN     sync: $master is not a regular config file; left untouched"
    INCOMPLETE=1
    return
  fi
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
(( HOOKS )) || echo "Agent status (tab colors, notifications) needs Claude Code hooks: ./bootstrap.sh --agent-hooks"
exit "$INCOMPLETE"
