# shellcheck shell=bash
# Keep WSL entry points while native Linux shares skill sync and MCP seeding.
. "$REPO/linux/lib/agents.sh"
wsl_layer_failure() { linux_layer_failure "$@"; }
wsl_mcp_seed() { linux_mcp_seed "$@"; }
wsl_agent_sync() { linux_agent_sync "$@"; }

# The shared helper uses BSD stat. Scope the compatibility function to a subshell.
wsl_secrets_setup() (
  stat() {
    if [[ ${1:-} == -f && ${2:-} == %Lp ]]; then shift 2; command stat -c %a -- "$@";
    else command stat "$@"; fi
  }
  secrets_setup
)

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

wsl_git_hooks() {
  ((GITHOOKS)) || return 0
  command -v pre-commit >/dev/null || { wsl_layer_failure 'pre-commit is required for --git-hooks'; return 1; }
  command -v gitleaks >/dev/null && gitleaks version >/dev/null || {
    wsl_layer_failure 'working Linux gitleaks is required for --git-hooks'; return 1;
  }
  [[ -e $REPO/.git && -f $REPO/.pre-commit-config.yaml ]] || return 0
  if ((DRY)); then echo "[dry-run] pre-commit install in $REPO";
  elif ! (cd "$REPO" && pre-commit install --hook-type pre-commit --hook-type post-merge --hook-type post-rewrite); then
    wsl_layer_failure "pre-commit install failed in $REPO"; return 1
  fi
}
