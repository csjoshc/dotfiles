#!/usr/bin/env bash
# Idempotent Mac bootstrap. Phases, in order, each owning one layer:
#   1 base    brew, iTerm2, zsh, git, fresh, links to the global agent memory file
#   2 skills  use the shared skills/ directory in this repository
#   3 packs   install every registered pack, in NN order                     (private repos)
#   4 sync    skill links and MCP definitions; native bindings are agent-reconciled
# Usage: ./bootstrap.sh [--dry-run] [--add-pack <dir> [--order NN]]
#          [--git-hooks] [--no-sync] [--wezterm] [--rex] [--local-llm]
#        ./bootstrap.sh --secrets | --fix-links | --remove-pack <name>
#          | --add-vault <dir> [--update] | --capture-vault <dir> | --remove-vault <dir>
#          (these run alone and exit)
#   --add-pack     register a pack (a folder laid out as in utils/lib/packs.sh), then run as usual.
#                  --order NN (two digits, default 50) sets install order and file-name order.
#   --remove-pack  unregister a pack and remove the links it made; its folder is left alone.
#   --add-repo     register a git repo, or a folder of repos, that loads the packs' "scope": "repo" MCP servers
#                  (harness/repo_mcp.py renders them into its project MCP files), then run as usual.
#   --remove-repo  remove those files from a repo and unregister it.
#   --add-vault    seed a vault from obsidian/ and register it; existing settings are kept.
#   --update       with --add-vault, refresh differing shared settings in that vault.
#   --capture-vault copy vault changes back into obsidian/; review the diff before committing.
#   --remove-vault unregister a vault; its files are left alone.
#   --no-sync      skip phase 4.
#   --wezterm      also install WezTerm nightly (iTerm2 is the default terminal).
#   --rex          a la carte Rex frontend (a beta Mac app, installed by hand; BOM.md, Rex): link
#                  rex/init.lua, write the app settings, check and reload the config, import the
#                  themes. The link is the opt-in that dt looks for; a plain run touches none of it.
#   --local-llm    a la carte local model: brew install llama.cpp, link `qwen-38`, apply its opencode
#                  provider and download the weights for this machine's memory (llm/models.json,
#                  about 17 GB, resumable, sha256-checked). Never started here. The link is the
#                  opt-in that dt and harness/ look for; a plain run touches none of it.
#   (harness)      on Mac every harness/apply.py part is applied each run, no opt-out; WSL still
#                  gates its notify parts behind --agent-hooks.
#   --git-hooks    run `pre-commit install` in this repo, so the gitleaks hook runs on
#                  commit and dt reports changes after a pull (writes .git/hooks/pre-commit,
#                  pre-push, post-merge, post-rewrite; opt-in, like the other hooks).
#   --secrets      only set up ~/.config/secrets/{work,personal}.env from templates plus pack
#                  overlays (no brew, no links): creates missing files, appends names they lack,
#                  fixes loose modes, reports set/empty names.
#   --fix-links    repair base links and refresh managed git config; real
#                  files and foreign links are reported, never moved aside or replaced
#                  (the full run owns backing those up, and dt names them first).
# Existing files are moved aside (*.pre-bootstrap.<timestamp>), never deleted.
set -euo pipefail

DRY=0
SECRETS=0
GITHOOKS=0
WEZTERM=0
REX=0
LOCAL_LLM=0
SYNC=1
FIXLINKS=0
INCOMPLETE=0
ADD_PACK=""
ADD_ORDER=""
REMOVE_PACK=""
ADD_REPO=""
REMOVE_REPO=""
ADD_VAULT=""
CAPTURE_VAULT=""
REMOVE_VAULT=""
UPDATE=0
usage="use dt for status; setup accepts --dry-run, --local-llm, --add-pack <dir> [--order NN], --remove-pack <name>, --add-repo <dir>, --remove-repo <dir>, --add-vault <dir> [--update], --capture-vault <dir>, --remove-vault <dir>, --fix-links, --secrets, --no-sync, --wezterm, --rex and/or --git-hooks"
while (( $# )); do
  case $1 in
    --dry-run) DRY=1 ;;
    --wezterm) WEZTERM=1 ;;
    --rex) REX=1 ;;
    --local-llm) LOCAL_LLM=1 ;;
    --secrets) SECRETS=1 ;;
    --git-hooks) GITHOOKS=1 ;;
    --no-sync) SYNC=0 ;;
    --fix-links) FIXLINKS=1 ;;
    --add-pack) [[ $# -ge 2 ]] || { echo "--add-pack needs a folder"; exit 2; }; ADD_PACK=$2; shift ;;
    --order) [[ $# -ge 2 ]] || { echo "--order needs two digits"; exit 2; }; ADD_ORDER=$2; shift ;;
    --remove-pack) [[ $# -ge 2 ]] || { echo "--remove-pack needs a name"; exit 2; }; REMOVE_PACK=$2; shift ;;
    --add-repo) [[ $# -ge 2 ]] || { echo "--add-repo needs a folder"; exit 2; }; ADD_REPO=$2; shift ;;
    --remove-repo) [[ $# -ge 2 ]] || { echo "--remove-repo needs a folder"; exit 2; }; REMOVE_REPO=$2; shift ;;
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
    (( ! FIXLINKS && ! SECRETS && ! GITHOOKS && ! WEZTERM && ! REX )) || {
    echo "vault actions run alone (with --dry-run and optional --update)"; exit 2;
  }
fi

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
STAMP="$(date +%Y%m%d-%H%M%S)"
. "$REPO/utils/lib/common.sh"
. "$REPO/utils/lib/git_setup.sh"
. "$REPO/utils/lib/secrets.sh"
. "$REPO/utils/lib/packs.sh"
. "$REPO/utils/lib/vaults.sh"
. "$REPO/utils/lib/vscode.sh"
. "$REPO/utils/lib/links.sh"
. "$REPO/utils/lib/rex.sh"
. "$REPO/utils/lib/status.sh"


# Repairs missing base links. A real file or a
# foreign link at a destination is reported and left alone. Every base link ok counts toward success.
fix_links() {
  local i src dst ok=0 skip=0
  for (( i = 0; i < ${#BASE_LINKS[@]}; i += 2 )); do
    abs_src "${BASE_LINKS[i]}"
    src=$REPLY dst=${BASE_LINKS[i + 1]}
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

# Modes that run alone, before anything touches the machine.
if (( FIXLINKS )); then
  rc=0
  fix_links || rc=$?
  git_global_setup
  # dt's apply for a config/ change lands here; the rules are copies, so fix_links skips them.
  guard_rules_sync || rc=1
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
[[ -z $REMOVE_REPO ]] || { repo_remove "$REMOVE_REPO" || exit 1; exit 0; }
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

# gh-dash is a gh extension, not a formula; its config is linked from config/gh-dash/. Installing needs
# a logged-in gh, so a new Mac without one skips it until `gh auth login` and a rerun.
if gh auth status >/dev/null 2>&1; then
  if ! gh extension list 2>/dev/null | grep -q 'dlvhdr/gh-dash'; then
    run gh extension install dlvhdr/gh-dash || INCOMPLETE=1
  fi
else
  echo "skip     gh-dash (gh is not logged in; run gh auth login, then ./bootstrap.sh)"
fi

if (( WEZTERM )); then
  if [[ -d /Applications/WezTerm.app ]]; then echo "ok       WezTerm installed"; else run brew install --cask wezterm@nightly; fi
fi

# Commands rendered for Herdr, the WezTerm GUI and agent hooks start outside any configured shell;
# they name this interpreter (BOM.md, Python) instead of trusting PATH's python3.
if ! python3 "$REPO/utils/tools/python_runtime.py" --check >/dev/null; then
  if (( DRY )); then echo "[dry-run] uv python install 3.12 (utils/tools/python_runtime.py --install)"
  else python3 "$REPO/utils/tools/python_runtime.py" --install || INCOMPLETE=1
  fi
fi

if ! omp_status >/dev/null; then
  if (( DRY )); then echo "[dry-run] install the latest OMP to ~/.local/bin"
  else curl -fsSL https://raw.githubusercontent.com/can1357/oh-my-pi/main/scripts/install.sh | bash -s -- --binary
  fi
fi

# Freebuff has no hook host, so its Herdr reporting lives in a locally built binary (BOM.md).
# A failed build leaves the launcher's own download in place, which reports nothing.
if ! bash "$REPO/freebuff/build-herdr.sh" --installed >/dev/null; then
  if (( DRY )); then echo "[dry-run] build Freebuff with the Herdr reporter"
  elif ! bash "$REPO/freebuff/build-herdr.sh"; then
    echo "freebuff: Herdr build failed; see the error above" >&2
    INCOMPLETE=1
  fi
fi

guard_install || INCOMPLETE=1
guard_rules_sync || INCOMPLETE=1

if (( DRY )); then "$REPO/iterm2/install.sh" --dry-run; else "$REPO/iterm2/install.sh"; fi

if login_home; then
  for key in "${MACOS_DEFAULTS[@]}"; do run defaults write -g "$key" -bool false; done
fi

# Only when WezTerm is opted in: the tab bar layout depends on this build (see wezterm_build_status).
(( WEZTERM )) && { wezterm_build_status || true; }

ssh_key_setup
git_global_setup
# Without the local file commits have no author; the tracked config holds no identity.
[[ -e $HOME/.gitconfig.local ]] || echo "git: no ~/.gitconfig.local; copy git/gitconfig.local.example there and set your name and email"
base_links_install

# wezterm.lua runs panes in the app's own mux server so closing a window keeps them alive.
if (( WEZTERM )); then
  [[ -x /Applications/WezTerm.app/Contents/MacOS/wezterm-mux-server ]] \
    || echo "warning: wezterm-mux-server not found; native backup persistence will not work"
fi

run mkdir -p "$HOME/.zshrc.d"

# opencode: the plugin is linked above, but the shared service loads plugins once at start.
if command -v opencode >/dev/null; then
  echo "opencode: restart the service from a fresh shell to load the plugin: opencode service restart"
  echo "opencode: MCP consumers load only named variables via $REPO/skills/shared/credential_exec.py; do not source credential files into the global shell"
fi

if (( REX )); then rex_setup; fi

# Only with --local-llm, and before harness/ below, which writes the provider once the link exists.
if (( LOCAL_LLM )); then
  command -v llama-server >/dev/null || run brew install llama.cpp
  link_to "$REPO/llm/local_llm.py" "$HOME/.local/bin/qwen-38" backup
  if (( DRY )); then echo "[dry-run] python3 llm/local_llm.py pull"
  else python3 "$REPO/llm/local_llm.py" pull || INCOMPLETE=1
  fi
fi

# Phase 3, packs: register (once) and install every pack, in NN order.
[[ -z $ADD_PACK ]] || pack_add "$ADD_PACK" "${ADD_ORDER:-$PACK_DEFAULT_ORDER}" || exit 1
# A failed pack sets INCOMPLETE; the remaining phases still run.
packs_install_all || true
# Repo-scoped MCP servers from the packs' definitions, after their mcp.d links exist.
[[ -z $ADD_REPO ]] || repo_add "$ADD_REPO" || exit 1
repos_render "$ADD_REPO" || INCOMPLETE=1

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
  echo "== agent-sync: skills into each agent"
  # A missing skillshare binary is reported inside skills.sh (Brewfile / wsl/packages.tsv).
  if (( DRY )); then
    "$REPO/utils/lib/skills.sh" apply --dry-run || { echo "WARN     skills.sh apply --dry-run failed"; INCOMPLETE=1; }
  else
    "$REPO/utils/lib/skills.sh" apply || { echo "WARN     skills.sh apply failed; re-run it by hand"; INCOMPLETE=1; }
  fi
  template=$sync/references/mcp.example.json
  if [[ ! -e $master && ! -L $master && ! -f $template ]]; then
    echo "sync: no MCP master at $master or template at $template; MCP setup skipped"
    return
  fi
  (( DRY )) && seed_flag=(--dry-run) || seed_flag=()
  seed_out=$(python3 "$REPO/utils/lib/mcp_seed.py" ${seed_flag[@]+"${seed_flag[@]}"} "$template" "$master" 2>&1) ||
    { echo "WARN     sync: $seed_out" >&2; INCOMPLETE=1; return; }
  [[ -z $seed_out ]] || echo "$seed_out"
  if (( DRY )) && [[ ! -e $master && ! -L $master ]]; then return; fi
  # The bulk writer can overwrite scoped commands and each consumer's reviewed permission choices.
  echo "MCP bindings: reconcile native entries using docs/secrets-summary.md; no automatic rewrite"
}
agent_sync
(( GITHOOKS )) && git_hooks

if (( INCOMPLETE )); then
  echo "Incomplete: setup needs attention; see messages above."
else
  echo "Done. Open a new WezTerm window. Machine-specific shell config goes in ~/.zshrc.d/*.zsh."
fi
echo "Check configuration and pending activation with dt."
secrets_hint
[[ -x $REPO/.git/hooks/pre-commit ]] || (( GITHOOKS )) || echo "The gitleaks pre-commit hook is not enabled in this repo: ./bootstrap.sh --git-hooks"
dt_hooks=$(git -C "$REPO" rev-parse --path-format=absolute --git-path hooks 2>/dev/null || echo "$REPO/.git/hooks")
[[ -e $dt_hooks/post-merge && -e $dt_hooks/post-rewrite ]] || (( GITHOOKS )) || echo "The dt post-merge hook is not enabled in this repo: ./bootstrap.sh --git-hooks"
exit "$INCOMPLETE"
