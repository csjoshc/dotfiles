# shellcheck shell=bash
# Local-LLM drift checks dispatched by the dt check dispatcher (local-llm, local-llm-installed).
# Needs REPO and link_target_matches from the caller.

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
