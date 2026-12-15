# shellcheck shell=bash
# WSL agent hooks: this file owns WSL agent-hook state (the notify merges and the
# Claude interruption-status mod), so it lives in wsl/ beside its owner.
# Purity rule: pure delegates stay in linux/; logic owning WSL data/state lives in wsl/.
# Native Linux shares skill sync and MCP seeding via lib/platform/agents.sh.
. "$REPO/lib/platform/agents.sh"  # link-ok: base package owns the platform library
wsl_layer_failure() { linux_layer_failure "$@"; }
wsl_mcp_seed() { linux_mcp_seed "$@"; }
wsl_agent_sync() { linux_agent_sync "$@"; }

wsl_agent_hooks() {
  ((HOOKS)) || return 0
  local args=(--profile wsl --stamp "$STAMP")
  ((!DRY)) || args+=(--dry-run)
  python3 "$REPO/harness/apply.py" "${args[@]}" claude.notify codex.notify || {
    wsl_layer_failure 'agent hook merge failed; settings preserved'; return 1;
  }
  if ((DRY)); then
    echo '[dry-run] install local Claude interruption-status mod when supported'
  else
    python3 "$REPO/wsl/claude-status/install.py" || {
      wsl_layer_failure 'Claude interruption-status mod install failed'; return 1;
    }
  fi
}

