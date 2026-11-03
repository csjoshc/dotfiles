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
#   (harness)      on Mac every harness/apply.py part is applied each run, no opt-out; WSL still
#                  gates its notify parts behind --agent-hooks.
#   --git-hooks    run `pre-commit install` in this repo, so the gitleaks hook runs on
#                  commit (writes .git/hooks/pre-commit; opt-in, like the other hooks).
#   --secrets      only set up ~/.config/secrets/{work,personal}.env from templates plus pack
#                  overlays (no brew, no links): creates missing files, appends names they lack,
#                  fixes loose modes, reports set/empty names.
#   --fix-links    repair base links and refresh managed git config; real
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
. "$REPO/lib/status.sh"


# Every link the base layer owns, as source then target. The install and --status both read this
# list, so a new link is checked the moment it is added.
BASE_LINKS=(
  zsh/zshrc                         "$HOME/.zshrc"
  zsh/starship.toml                 "$HOME/.config/starship.toml"
  git/ignore                        "$HOME/.config/git/ignore"
  git/guard/protect-branches.sh     "$HOME/.config/git/protect-branches"
  git/guard/protect-refs.sh         "$HOME/.config/git/protect-refs"
  git/guard/reject-agent-trailer.sh "$HOME/.config/git/reject-agent-trailer"
  git/guard/warn-leave-main.sh      "$HOME/.config/git/warn-leave-main"
  git/template                      "$HOME/.config/git/template"
  git/tidy.sh                       "$HOME/.local/bin/git-tidy"
  wezterm/wezterm.lua               "$HOME/.config/wezterm/wezterm.lua"
  wezterm/lib                       "$HOME/.config/wezterm/lib"
  wezterm/tmux                      "$HOME/.config/wezterm/tmux"
  nvim                              "$HOME/.config/nvim"
  wezterm/notify.sh                 "$HOME/.local/bin/wezterm-notify"
  wezterm/codex-notify.sh           "$HOME/.local/bin/wezterm-notify-codex"
  wezterm/opencode/wezterm-notify.js "$HOME/.config/opencode/plugins/wezterm-notify.js"
  # Warm Claude orange, so a Claude pane does not look like the Catppuccin WezTerm around it.
  claude/themes/claude-orange.json  "$HOME/.claude/themes/claude-orange.json"
  agents/memory-context.sh          "$HOME/.local/bin/agent-memory-context"
  agents/notes-store-check.sh     "$HOME/.local/bin/notes-store-check"
  # cc-safety-net's user policy: our secret stores on top of its built-in .env and SSH rules.
  agents/cc-safety-net/policy.json  "$HOME/.cc-safety-net/policy.json"
  # The one global agent memory file is versioned here so every machine gets the same rules;
  # the harness pointers below go through ~/AGENTS.md, so it is linked first.
  agents/AGENTS.md                  "$HOME/AGENTS.md"
  "$HOME/AGENTS.md"                 "$HOME/.codex/AGENTS.md"
  "$HOME/AGENTS.md"                 "$HOME/.config/opencode/AGENTS.md"
  # Freebuff reads only the home dot-file, so the same file needs a second name for it.
  "$HOME/AGENTS.md"                 "$HOME/.AGENTS.md"
)
abs_src() { if [[ $1 == /* ]]; then echo "$1"; else echo "$REPO/$1"; fi; }

# Repairs missing base links. A real file or a
# foreign link at a destination is reported and left alone. Every base link ok counts toward success.
fix_links() {
  local i src dst ok=0 skip=0
  for (( i = 0; i < ${#BASE_LINKS[@]}; i += 2 )); do
    src=$(abs_src "${BASE_LINKS[i]}") dst=${BASE_LINKS[i + 1]}
    if [[ -L $dst ]] && link_target_matches "$dst" "$src"; then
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
  (( skip == 0 ))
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
  # A tracked-file link must become a real file before machine settings are added.
  if [[ -L $dst && $dst -ef "$REPO/git/gitconfig" ]]; then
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
  if (( DRY )); then echo "[dry-run] install the latest OMP to ~/.local/bin"
  else curl -fsSL https://raw.githubusercontent.com/can1357/oh-my-pi/main/scripts/install.sh | bash -s -- --binary
  fi
fi

guard_install || INCOMPLETE=1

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

# harness/ owns the keys this repo sets in agent configs (harness/managed.json): notify hooks, the
# merge gate, the cc-safety-net guard, the secret-store read deny and OMP defaults. JSON edits are
# backed up; the rest is the user's. It runs after every agent install above and after packs, so a
# fresh machine and a new pack's profiles get the merge gate in this run, not the next one.
harness_args=(--profile mac --stamp "$STAMP")
(( DRY )) && harness_args+=(--dry-run)
python3 "$REPO/harness/apply.py" "${harness_args[@]}" || INCOMPLETE=1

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
  (( DRY )) && seed_flag=(--dry-run) || seed_flag=()
  seed_out=$(python3 "$REPO/lib/mcp_seed.py" ${seed_flag[@]+"${seed_flag[@]}"} "$template" "$master" 2>&1) ||
    { echo "WARN     sync: $seed_out" >&2; INCOMPLETE=1; return; }
  [[ -z $seed_out ]] || echo "$seed_out"
  if (( DRY )) && [[ ! -e $master && ! -L $master ]]; then return; fi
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
