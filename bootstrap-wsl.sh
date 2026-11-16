#!/usr/bin/env bash
# Linux-first Ubuntu WSL2 setup behind the native WezTerm frontend.
set -euo pipefail
DRY=0 HOOKS=0 SYNC=1 INCOMPLETE=0 LOCAL_LLM=0 NO_PACKAGES=0
usage() { printf '%s\n' 'usage: bootstrap-wsl.sh [--dry-run] [--no-packages] [--no-sync] [--agent-hooks] [--local-llm]' 'After the first run: dt setup reruns it; dt pack, dt vault and dt hooks do the rest; dt shows status'; }
bad() { printf '%s\n' "$*" >&2; usage >&2; exit 2; }
while (($#)); do
  # shellcheck disable=SC2034  # DRY is read by utils/lib/common.sh and linux/wsl/packages.sh
  case $1 in
    --dry-run) DRY=1 ;;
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
# shellcheck disable=SC2034  # read by utils/lib/common.sh
STAMP=$(date +%Y%m%d-%H%M%S)
. "$REPO/linux/wsl/packages.sh"
wsl_platform
((NO_PACKAGES)) || wsl_install_packages
[[ -f $REPO/linux/wsl/config.sh ]] || { echo 'WSL configuration module missing; checkout the complete bootstrap repository' >&2; exit 1; }
. "$REPO/linux/wsl/config.sh"
wsl_configure
# Keep the inference endpoint profile available on every WSL machine; model files remain opt-in.
link_to "$REPO/llm/local_llm.py" "$HOME/.local/bin/qwen-38" backup

# A la carte (BOM.md, Local model): only an inference host installs the CUDA server and large weights.
if ((LOCAL_LLM)); then
  if ((DRY)); then echo '[dry-run] qwen-38: install llama.cpp CUDA, pull weights, configure OpenCode, OMP and Codex, start the server'
  else
    llm=$REPO/llm/local_llm.py
    { python3 "$llm" install-server && python3 "$llm" pull; } || INCOMPLETE=1
  fi
fi

# Client providers are available on every WSL bootstrap; only a host with local model files starts it.
args=(--profile wsl --stamp "$STAMP" opencode.provider codex.provider omp.provider)
((DRY)) && args+=(--dry-run)
python3 "$REPO/harness/apply.py" "${args[@]}" || INCOMPLETE=1
if ((DRY)); then echo '[dry-run] start inference only when model files are present'
else
  if "$HOME/.local/bin/qwen-38" has-model; then "$HOME/.local/bin/qwen-38" up || INCOMPLETE=1; fi
fi
dt_record
((INCOMPLETE == 0))
