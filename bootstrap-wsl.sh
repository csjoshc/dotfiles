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
# A la carte (BOM.md, Local model): the qwen-38 link is the opt-in that dt and harness/ look for, so it
# is made after the pinned llama.cpp is in, and before the provider that only an opted-in machine gets.
if ((LOCAL_LLM)); then
  if ((DRY)); then echo '[dry-run] qwen-38: install llama.cpp CUDA, link qwen-38, pull weights, add the opencode and omp providers'
  else
    llm=$REPO/llm/local_llm.py
    { python3 "$llm" install-server && link_to "$llm" "$HOME/.local/bin/qwen-38" backup && python3 "$llm" pull &&
      python3 "$REPO/harness/apply.py" --profile wsl --stamp "$STAMP" opencode.provider omp.provider; } || INCOMPLETE=1
  fi
fi
dt_record
((INCOMPLETE == 0))
