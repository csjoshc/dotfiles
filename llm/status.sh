#!/usr/bin/env bash
# shellcheck shell=bash
# Local-LLM drift checks dt runs for the local-llm component (llm/component.json).
# Executed, REPO is forced from this file's folder so an inherited wrong REPO cannot
# redirect the audit; sourced, the caller's REPO stands. Needs link_target_matches then.
if [[ ${BASH_SOURCE[0]} == "$0" ]]; then
  # Resolve a linked execution to the physical script first (the ~/.local/bin shape), with
  # plain readlink only: readlink -f is absent on macOS. Physical runs never reach the loop.
  _src=${BASH_SOURCE[0]}
  _n=0
  while [[ -L $_src && $_n -lt 40 ]]; do
    _dst=$(readlink "$_src") || break
    [[ $_dst == /* ]] || _dst="$(dirname "$_src")/$_dst"
    _src=$_dst
    _n=$((_n + 1))
  done
  REPO="$(cd "$(dirname "$_src")/.." && pwd -P)"
fi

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

if [[ ${BASH_SOURCE[0]} == "$0" ]]; then
  # shellcheck disable=SC2034  # read by the shared shell library
  STAMP=none DRY=0
  . "$REPO/lib/shell/common.sh"  # link-ok: base package owns the shared shell library
  case ${1:-} in
    local-llm) local_llm_status ;;
    local-llm-installed) local_llm_installed ;;
    *) echo "usage: llm/status.sh <local-llm|local-llm-installed>" >&2; exit 2 ;;
  esac
fi
