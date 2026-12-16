#!/usr/bin/env bash
# Linux-first Ubuntu WSL2 setup behind the native WezTerm frontend.
set -euo pipefail
DRY=0 HOOKS=0 SYNC=1 INCOMPLETE=0 LOCAL_LLM=0 NO_PACKAGES=0 REX=0
usage() { printf '%s\n' 'usage: bootstrap-wsl.sh [--dry-run] [--rex] [--no-packages] [--no-sync] [--agent-hooks] [--local-llm]' 'After the first run: dt setup reruns it; dt pack, dt vault and dt hooks do the rest; dt shows status'; }
bad() { printf '%s\n' "$*" >&2; usage >&2; exit 2; }
while (($#)); do
  # shellcheck disable=SC2034  # DRY is read by lib/shell/common.sh and linux/wsl/packages.sh
  case $1 in
    --dry-run) DRY=1 ;;
    --rex) REX=1 ;;
    --no-packages) NO_PACKAGES=1 ;;
    --no-sync) SYNC=0 ;;
    --agent-hooks) HOOKS=1 ;;
    --local-llm) LOCAL_LLM=1 ;;
    --help|-h) usage; exit 0 ;;
    *) bad "unknown option: $1" ;;
  esac
  shift
done
REPO=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
# shellcheck disable=SC2034  # read by lib/shell/common.sh
STAMP=$(date +%Y%m%d-%H%M%S)
CC_RULES_SRC=$REPO/config/cc-safety-net/rules  # link-ok: the root installer names the rules the base library copies
GITCONFIG_SRC=$REPO/git/gitconfig  # link-ok: the caller names the files the base libraries install
VAULT_IGNORE_SRC=$REPO/obsidian/vault.gitignore  # link-ok: the caller names the files the base libraries install
MCP_TEMPLATE_SRC=$REPO/skills/sync/references/mcp.example.json  # link-ok: the caller names the files the base libraries install
SKILLS_LIB=skills/skills.sh  # link-ok: the caller names the files the base libraries install
PACKS_LIB=$REPO/utils/lib/packs.sh  # link-ok: the caller names the files the base libraries install
FREEBBUFF_BUILD_SRC=$REPO/freebuff/build-herdr.sh  # link-ok: the caller names the files the base libraries install
. "$REPO/linux/wsl/packages.sh"
wsl_platform
((NO_PACKAGES)) || wsl_install_packages
[[ -f $REPO/wsl/config.sh ]] || { echo 'WSL configuration module missing; checkout the complete bootstrap repository' >&2; exit 1; }
. "$REPO/wsl/config.sh"
wsl_configure
# dt ensures its own installed name on dt up/setup, but this run needs it before dt_record below.
link_to "$REPO/utils/tools/dt.py" "$HOME/.local/bin/dt" backup
# Rex is a la carte (BOM.md): its config link is the opt-in, and the Linux server reads it.
if ((REX)); then
  . "$REPO/utils/lib/status.sh"
  . "$REPO/rex/status.sh"  # link-ok: the caller names the files the setup libraries install
  . "$REPO/rex/setup.sh"  # link-ok: the caller names the files the setup libraries install
  rex_setup
fi
# Keep the inference endpoint profile available on every WSL machine; model files remain opt-in.
link_to "$REPO/llm/local_llm.py" "$HOME/.local/bin/qwen-38" backup
link_to "$REPO/llm/local_llm.py" "$HOME/.local/bin/qwen-38-llama" backup

# A la carte (BOM.md, Local model): only an inference host installs the CUDA server and large weights.
if ((LOCAL_LLM)); then
  if ((DRY)); then echo '[dry-run] qwen-38: install llama.cpp fallback and native Windows PolyStrata, configure clients, start the default server'
  else
    fallback=$HOME/.local/bin/qwen-38-llama
    { "$fallback" install-server && "$fallback" pull; } || INCOMPLETE=1
    if [[ -n ${WSL_INTEROP:-} ]]; then
      model_path=$($fallback model-path) || INCOMPLETE=1
      if [[ -n ${model_path:-} ]]; then
        model_windows=$(wslpath -w "$model_path")
        pwsh.exe -NoProfile -ExecutionPolicy Bypass -File "$(wslpath -w "$REPO/llm/windows_local_llm.ps1")" install -ModelPath "$model_windows" || INCOMPLETE=1
      fi
    fi
  fi
fi

# Client providers are available on every WSL bootstrap; auto-up starts an installed local model.
# The base links landed in wsl_configure above, so the installed name is this checkout's apply.py.
args=(--profile wsl --stamp "$STAMP" opencode.provider codex.provider omp.provider)
((DRY)) && args+=(--dry-run)
if ((DRY)); then
  echo "[dry-run] harness-apply ${args[*]}"
else
  harness-apply "${args[@]}" || INCOMPLETE=1
fi
if ((DRY)); then echo '[dry-run] start inference only when model files are present'
else
  "$HOME/.local/bin/qwen-38" auto-up || INCOMPLETE=1
fi
dt_record
((INCOMPLETE == 0))
