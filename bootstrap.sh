#!/usr/bin/env bash
# Idempotent Mac bootstrap. Phases, in order, each owning one layer:
#   1 base    brew, iTerm2, zsh, git, nvim, links to the global agent memory file
#   2 skills  clone ~/.skills if missing, update clean checkouts               (skills repo)
#   3 packs   install every registered pack, in NN order                     (private repos)
#   4 sync    skill links and MCP definitions; native bindings are agent-reconciled
# Usage: [SKILLS_REPO=<url>|""] ./bootstrap.sh [--dry-run] [--add-pack <dir> [--order NN]]
#          [--agent-hooks] [--git-hooks] [--no-sync] [--wezterm]
#        ./bootstrap.sh --secrets | --status | --fix-links | --remove-pack <name>   (these run alone and exit)
#   SKILLS_REPO    where ~/.skills is cloned from when missing (default: the public skills repo);
#                  set it to an empty string to skip cloning and updating.
#   --add-pack     register a pack (a folder laid out as in lib/packs.sh), then run as usual.
#                  --order NN (two digits, default 50) sets install order and file-name order.
#   --remove-pack  unregister a pack and remove the links it made; its folder is left alone.
#   --no-sync      skip phase 4.
#   --agent-hooks  also wire wezterm-notify into Claude Code's hooks (edits ~/.claude/settings.json,
#                  keeping a backup); needed for the agent status colors and notifications.
#   --wezterm      also install WezTerm nightly (iTerm2 is the default terminal).
#   --git-hooks    run `pre-commit install` in this repo and ~/.skills, so the gitleaks hook runs on
#                  commit (writes .git/hooks/pre-commit; opt-in, like the other hooks).
#   --secrets      only set up ~/.config/secrets/{work,personal}.env from templates plus pack
#                  overlays (no brew, no links): creates missing files, appends names they lack,
#                  fixes loose modes, reports set/empty names.
#   --fix-links    recreate only the base links that are missing; a real file or a link to
#                  elsewhere at a destination is reported, never moved aside or replaced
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
usage="use --dry-run, --add-pack <dir> [--order NN], --remove-pack <name>, --status, --fix-links, --secrets, --no-sync, --agent-hooks, --wezterm and/or --git-hooks"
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
    *) echo "unknown option: $1 ($usage)"; exit 2 ;;
  esac
  shift
done
[[ -z $ADD_ORDER || -n $ADD_PACK ]] || { echo "--order only goes with --add-pack"; exit 2; }

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
STAMP="$(date +%Y%m%d-%H%M%S)"
. "$REPO/lib/common.sh"
. "$REPO/lib/secrets.sh"
. "$REPO/lib/packs.sh"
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
    if [[ -L $dst && $(readlink "$dst") == "$src" && -e $dst ]]; then ok=$((ok + 1)); continue; fi
    bad=$((bad + 1))
    if [[ -L $dst && $(readlink "$dst") == "$src" ]]; then echo "BROKEN   $dst -> $src (source missing)"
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

# Repairs only missing base links, so drift can be closed without a full run. A real file or a
# foreign link at a destination is reported and left alone: moving it aside is the full run's job,
# shown as REPLACED/WRONG by --status first. Every base link ok counts toward success.
fix_links() {
  local i src dst ok=0 skip=0
  for (( i = 0; i < ${#BASE_LINKS[@]}; i += 2 )); do
    src=$(abs_src "${BASE_LINKS[i]}") dst=${BASE_LINKS[i + 1]}
    if [[ -L $dst && $(readlink "$dst") == "$src" && -e $dst ]]; then ok=$((ok + 1)); continue; fi
    if [[ -e $dst || -L $dst ]]; then
      echo "SKIP     $dst exists and is not a link to $src; fix it by hand"
      skip=$((skip + 1))
      continue
    fi
    run mkdir -p "$(dirname "$dst")"
    echo "link     $dst -> $src"
    run ln -s "$src" "$dst"
    ok=$((ok + 1))
  done
  echo "base links ok=$ok skip=$skip"
  (( skip == 0 ))
}

# Modes that run alone, before anything touches the machine.
if (( STATUS )); then
  rc=0
  base_status || rc=1
  brew_shadow_status || rc=1
  wezterm_build_status || rc=1
  packs_status
  secrets_hint
  exit $rc
fi
if (( FIXLINKS )); then
  fix_links
  exit $?
fi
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

# ~/.gitconfig stays a real local file: `git config --global` (gh, git lfs, you) would write
# straight through a symlink into this repo. It gets one managed block that includes
# git/gitconfig and holds what depends on this machine: the gh path, and SSH signing only when
# the key exists, since gpgsign=true with no key makes every commit fail.
git_global_block() {
  local gh key=$HOME/.ssh/id_ed25519.pub url
  gh=$(type -ap gh | while IFS= read -r candidate; do
    [[ $candidate -ef "$REPO/git/gh-guard.sh" ]] && continue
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
  # The old layout linked this repo's file as ~/.gitconfig; drop that link, keep nothing from it.
  if [[ -L $dst && "$(readlink "$dst")" == "$REPO/git/gitconfig" ]]; then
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

# Optional: turn on the gitleaks pre-commit hook in the two public repos. Opt-in because it writes
# into each repo's .git/hooks; pre-commit install is safe to repeat.
git_hooks() {
  local d
  command -v pre-commit >/dev/null || { echo "git-hooks: pre-commit not installed (brew bundle adds it)"; return; }
  for d in "$REPO" "$HOME/.skills"; do
    # -e, not -d: in a git worktree .git is a file pointing at the main repo.
    [[ -f $d/.pre-commit-config.yaml && -e $d/.git ]] || continue
    echo "hook     pre-commit install in $d"
    (( DRY )) || (cd "$d" && pre-commit install >/dev/null)
  done
}


# opencode: the plugin is linked above, but the shared service loads plugins once at start.
if command -v opencode >/dev/null; then
  echo "opencode: restart the service from a fresh shell to load the plugin: opencode service restart"
  echo "opencode: MCP consumers load only named variables via ~/.skills/shared/credential_exec.py; do not source credential files into the global shell"
else
  echo "opencode: not installed (brew install opencode-v2); the plugin link is ready for when it is"
fi

# Phase 2, skills: clone or fast-forward before packs add links and sync reads the scripts.
# Never stash, reset, merge, or rebase local work. An empty SKILLS_REPO skips Git operations.
SKILLS_REPO="${SKILLS_REPO-https://github.com/csjoshc/skills.git}"
skills_setup() {
  local dir=$HOME/.skills top dirty
  [[ -n $SKILLS_REPO ]] || return 0
  if [[ ! -e $dir && ! -L $dir ]]; then
    if ! run git clone "$SKILLS_REPO" "$dir"; then
      echo "WARN     skills: clone failed; retry with SKILLS_REPO=<url> ./bootstrap.sh"
      INCOMPLETE=1
    fi
    return 0
  fi
  top=$(git -C "$dir" rev-parse --show-toplevel 2>/dev/null) || top=""
  if [[ -z $top || $top != "$(cd "$dir" 2>/dev/null && pwd -P)" ]]; then
    echo "WARN     skills: $dir is not a Git checkout; update skipped (folder preserved)"
    INCOMPLETE=1
  elif ! dirty=$(git -C "$dir" status --porcelain --untracked-files=all); then
    echo "WARN     skills: could not check local changes in $dir; update skipped"
    INCOMPLETE=1
  elif [[ -n $dirty ]]; then
    echo "WARN     skills: $dir has local changes; update skipped (edits preserved)"
  elif ! git -C "$dir" symbolic-ref -q HEAD >/dev/null || ! git -C "$dir" rev-parse --verify '@{upstream}' >/dev/null 2>&1; then
    echo "WARN     skills: $dir needs a branch with an upstream; update skipped"
    INCOMPLETE=1
  elif ! run git -C "$dir" pull --ff-only --no-rebase; then
    echo "WARN     skills: fast-forward update failed; checkout preserved, resolve it and re-run"
    INCOMPLETE=1
  fi
}
skills_setup

# Phase 3, packs: register (once) and install every pack, in NN order.
[[ -z $ADD_PACK ]] || pack_add "$ADD_PACK" "${ADD_ORDER:-$PACK_DEFAULT_ORDER}"
packs_install_all

vscode_setup

# Phase 4, sync: update skill links and prepare definitions without rewriting native MCP bindings.
# It runs after packs; consumer-specific reconciliation preserves scoped readers and permissions.
agent_sync() {
  local sync=$HOME/.skills/sync master=$HOME/.secrets/mcp.json template
  (( SYNC )) || { echo "sync: skipped (--no-sync)"; return; }
  if [[ ! -f $sync/sync.py ]]; then
    echo "sync: $sync/sync.py not found; skills not linked into the agents"
    # An explicitly empty SKILLS_REPO allows a base-only setup with no skills checkout.
    if [[ -n $SKILLS_REPO ]] && { (( ! DRY )) || [[ -e $HOME/.skills ]]; }; then INCOMPLETE=1; fi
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
