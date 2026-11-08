# shellcheck shell=bash
# Keep WSL entry points while native Linux shares skill sync and MCP seeding.
. "$REPO/linux/lib/agents.sh"
wsl_layer_failure() { linux_layer_failure "$@"; }
wsl_mcp_seed() { linux_mcp_seed "$@"; }
wsl_agent_sync() { linux_agent_sync "$@"; }

wsl_secrets_setup() { linux_secrets_setup "$@"; }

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

wsl_git_hooks() { linux_git_hooks "$@"; }
