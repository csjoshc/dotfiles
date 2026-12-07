#!/usr/bin/env bash
# Idempotent Mac bootstrap. Phases, in order, each owning one layer:
#   1 base    brew, iTerm2, zsh, git, fresh, links to the global agent memory file
#   2 skills  use the shared skills/ directory in this repository
#   3 packs   install every registered pack, in NN order                     (private repos)
#   4 sync    skill links and MCP definitions; native bindings are agent-reconciled
# Usage: ./bootstrap.sh [--dry-run] [--no-sync] [--wezterm] [--rex] [--orca] [--local-llm]
#   After the first run, `dt setup` reruns this with the same options, and dt owns the admin actions:
#   dt guard update, dt pack, dt repo, dt vault and dt hooks (utils/lib/admin.sh). It ends with dt up --record.
#   --dry-run      show every step; change nothing.
#   --no-sync      skip phase 4.
#   --wezterm      also install WezTerm nightly (iTerm2 is the default terminal).
#   --rex          a la carte Rex frontend (a beta Mac app, installed by hand; BOM.md, Rex): link
#                  rex/init.lua, write the app settings, check and reload the config, import the
#                  themes. The link is the opt-in that dt looks for; a plain run touches none of it.
#   --orca         a la carte Orca host for the Herdr client (BOM.md, Orca): install the app, merge
#                  orca/keybindings.json into the user's shortcuts, turn Orca's agent hooks off and
#                  load the forwarding plugin. Approving the plugin and the settings stay by hand.
#   --local-llm    install the local Qwen inference engine: brew install llama.cpp and pull its weights
#                  for this machine's memory (llm/models.json, about 17 GB, resumable, sha256-checked).
#   (harness)      on Mac every harness/apply.py part is applied each run, no opt-out; WSL still
#                  gates its notify parts behind --agent-hooks.
# Existing files are moved aside (*.pre-bootstrap.<timestamp>), never deleted.
set -euo pipefail

DRY=0
WEZTERM=0
REX=0
ORCA=0
LOCAL_LLM=0
SYNC=1
INCOMPLETE=0
usage="accepts --dry-run, --no-sync, --wezterm, --rex, --orca and --local-llm; dt guard update, dt pack, dt repo, dt vault and dt hooks do the rest, and dt shows status"
while (( $# )); do
  case $1 in
    --dry-run) DRY=1 ;;
    --wezterm) WEZTERM=1 ;;
    --rex) REX=1 ;;
    --orca) ORCA=1 ;;
    --local-llm) LOCAL_LLM=1 ;;
    --no-sync) SYNC=0 ;;
    *) echo "unknown option: $1 ($usage)"; exit 2 ;;
  esac
  shift
done
REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
STAMP="$(date +%Y%m%d-%H%M%S)"
. "$REPO/lib/shell/common.sh"  # link-ok: base package owns the shared shell library
. "$REPO/lib/shell/git_setup.sh"  # link-ok: base package owns the shared shell library
. "$REPO/utils/lib/packs.sh"
. "$REPO/utils/lib/vscode.sh"
. "$REPO/utils/lib/links.sh"
. "$REPO/utils/lib/rex.sh"
. "$REPO/utils/lib/orca.sh"
. "$REPO/utils/lib/status.sh"
# The base libraries name no folder's files; the root caller names the ones they install.
CC_RULES_SRC=$REPO/config/cc-safety-net/rules  # link-ok: the root installer names the rules the base library copies
GITCONFIG_SRC=$REPO/git/gitconfig  # link-ok: the caller names the files the base libraries install
GH_GUARD_SRC=$REPO/git/gh-guard.sh  # link-ok: the caller names the files the base libraries install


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
if ! run brew bundle --no-upgrade --file="$REPO/packages/Brewfile"; then
  echo "brew bundle: failed; resolve missing packages or existing app conflicts shown above."
  INCOMPLETE=1
fi

# gh-dash is a gh extension, not a formula; its config is linked from config/gh-dash/. Installing needs
# a logged-in gh, so a new Mac without one skips it until `gh auth login` and a rerun.
if gh auth status >/dev/null 2>&1; then
  if ! grep -q 'dlvhdr/gh-dash' < <(gh extension list 2>/dev/null); then
    run gh extension install dlvhdr/gh-dash || INCOMPLETE=1
  fi
else
  echo "skip     gh-dash (gh is not logged in; run gh auth login, then dt setup)"
fi

if (( WEZTERM )); then
  if [[ -d /Applications/WezTerm.app ]]; then echo "ok       WezTerm installed"; else run brew install --cask wezterm@nightly; fi
fi

# Commands rendered for Herdr, the WezTerm GUI and agent hooks start outside any configured shell;
# they name this interpreter (BOM.md, Python) instead of trusting PATH's python3.
if ! python3 "$REPO/lib/python_runtime.py" --check >/dev/null; then
  if (( DRY )); then echo "[dry-run] uv python install 3.12 (lib/python_runtime.py --install)"
  else python3 "$REPO/lib/python_runtime.py" --install || INCOMPLETE=1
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
mwg_install || INCOMPLETE=1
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
# dt ensures its own installed name on dt up/setup, but this run needs it before dt_record below.
link_to "$REPO/utils/tools/dt.py" "$HOME/.local/bin/dt" backup

# wezterm.lua runs panes in the app's own mux server so closing a window keeps them alive.
if (( WEZTERM )); then
  [[ -x /Applications/WezTerm.app/Contents/MacOS/wezterm-mux-server ]] \
    || echo "warning: wezterm-mux-server not found; native backup persistence will not work"
fi

run mkdir -p "$HOME/.zshrc.d"

# opencode: the plugin is linked above, but the shared service loads plugins once at start.
if command -v opencode >/dev/null; then
  echo "opencode: restart the service from a fresh shell to load the plugin: opencode service restart"
  echo "opencode: MCP consumers load only named variables via $REPO/lib/credential_exec.py; do not source credential files into the global shell"
fi

if (( REX )); then rex_setup; fi
if (( ORCA )); then orca_setup; fi

# Keep the inference endpoint profile available on every machine; model files remain opt-in.
link_to "$REPO/llm/local_llm.py" "$HOME/.local/bin/qwen-38" backup
link_to "$REPO/llm/qwen40.py" "$HOME/.local/bin/qwen-40" backup

# Only with --local-llm; model files are large and remote clients do not need them.
if (( LOCAL_LLM )); then
  command -v llama-server >/dev/null || run brew install llama.cpp
  if (( DRY )); then
    echo "[dry-run] python3 llm/local_llm.py pull"
    echo "[dry-run] pull Qwen model files and start the inference server"
  else python3 "$REPO/llm/local_llm.py" pull || INCOMPLETE=1
  fi
fi

# Phase 3, packs: install every registered pack (dt pack add), in NN order.
# A failed pack sets INCOMPLETE; the remaining phases still run.
packs_install_all || true
# Repo-scoped MCP servers from the packs' definitions, after their mcp.d links exist.
repos_render || INCOMPLETE=1

# harness/ owns the keys this repo sets in agent configs (harness/managed.json): notify hooks, the
# merge gate, the cc-safety-net guard, the secret-store denies and OMP defaults. JSON edits are
# backed up; the rest is the user's. It runs after every agent install above and after packs, so a
# fresh machine and a new pack's profiles get the merge gate in this run, not the next one.
harness_args=(--profile mac --stamp "$STAMP")
(( DRY )) && harness_args+=(--dry-run)
python3 "$REPO/harness/apply.py" "${harness_args[@]}" || INCOMPLETE=1

# Bootstrap starts local inference when its files are present.
if (( DRY )); then echo "[dry-run] qwen-38 up when model files are present"
else "$HOME/.local/bin/qwen-38" auto-up || INCOMPLETE=1
fi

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
  seed_out=$(python3 "$REPO/lib/shell/mcp_seed.py" ${seed_flag[@]+"${seed_flag[@]}"} "$template" "$master" 2>&1) ||  # link-ok: base package owns the shared shell library
    { echo "WARN     sync: $seed_out" >&2; INCOMPLETE=1; return; }
  [[ -z $seed_out ]] || echo "$seed_out"
  if (( DRY )) && [[ ! -e $master && ! -L $master ]]; then return; fi
  # The bulk writer can overwrite scoped commands and each consumer's reviewed permission choices.
  echo "MCP bindings: reconcile native entries using docs/secrets-summary.md; no automatic rewrite"
}
agent_sync
dt_record

if (( INCOMPLETE )); then
  echo "Incomplete: setup needs attention; see messages above."
else
  echo "Done. Open a new WezTerm window. Machine-specific shell config goes in ~/.zshrc.d/*.zsh."
fi
echo "Check configuration and pending activation with dt."
[[ -x $REPO/.git/hooks/pre-commit ]] || echo "The gitleaks pre-commit hook is not enabled in this repo: dt hooks"
dt_hooks=$(git -C "$REPO" rev-parse --path-format=absolute --git-path hooks 2>/dev/null || echo "$REPO/.git/hooks")
[[ -e $dt_hooks/post-merge && -e $dt_hooks/post-rewrite ]] || echo "The dt post-merge hook is not enabled in this repo: dt hooks"
exit "$INCOMPLETE"
