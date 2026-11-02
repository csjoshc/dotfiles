# shellcheck shell=bash
wsl_layer_failure() { echo "FAIL     $*" >&2; INCOMPLETE=1; return 1; }

wsl_mcp_seed() {
  local master=$HOME/.secrets/mcp.json template=$REPO/skills/sync/references/mcp.example.json
  if [[ ! -e $master && ! -L $master ]]; then
    [[ -f $template ]] || { echo 'sync: MCP master and template missing; skipped'; return 0; }
    if ((DRY)); then echo "[dry-run] create $master (empty mcpServers, private modes)"; return 0; fi
  fi
  python3 "$REPO/lib/mcp_seed.py" "$template" "$master" || { wsl_layer_failure 'cannot create private MCP starter'; return 1; }
}

wsl_agent_sync() {
  local sync=$REPO/skills/sync
  local args=()
  ((SYNC)) || { echo 'sync: skipped (--no-sync)'; return 0; }
  if [[ ! -f $sync/sync.py ]]; then
    wsl_layer_failure 'sync.py missing'; return 1
  fi
  ((!DRY)) || args=(--audit)
  python3 "$sync/sync.py" ${args[@]+"${args[@]}"} || { wsl_layer_failure 'sync.py failed'; return 1; }
  wsl_mcp_seed || return 1
  echo "MCP bindings: reconcile native entries using docs/operations.md#secrets; no automatic rewrite"
}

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
  if ! python3 "$REPO/lib/claude_hooks.py" "$HOME/.claude/settings.json" "$HOME/.local/bin/bootstrap-notify" \
    "$STAMP" "$DRY" UserPromptSubmit=processing PermissionRequest=waiting Notification=waiting \
    Stop=done StopFailure=waiting PostToolBatch=processing
  then wsl_layer_failure 'Claude hook merge failed; settings preserved'; return 1; fi
  if ((DRY)); then
    echo '[dry-run] install local Claude interruption-status mod when supported'
  else
    python3 "$REPO/wsl/claude-status/install.py" || {
      wsl_layer_failure 'Claude interruption-status mod install failed'; return 1;
    }
  fi
  python3 "$REPO/wsl/codex_hooks.py" "${CODEX_HOME:-$HOME/.codex}/hooks.json" \
    "$REPO/wsl/codex_notify.py" "$STAMP" "$DRY" || {
      wsl_layer_failure 'Codex hook merge failed'; return 1;
    }
}

wsl_git_hooks() {
  ((GITHOOKS)) || return 0
  command -v pre-commit >/dev/null || { wsl_layer_failure 'pre-commit is required for --git-hooks'; return 1; }
  command -v gitleaks >/dev/null && gitleaks version >/dev/null || {
    wsl_layer_failure 'working Linux gitleaks is required for --git-hooks'; return 1;
  }
  [[ -e $REPO/.git && -f $REPO/.pre-commit-config.yaml ]] || return 0
  if ((DRY)); then echo "[dry-run] pre-commit install in $REPO";
  elif ! (cd "$REPO" && pre-commit install); then wsl_layer_failure "pre-commit install failed in $REPO"; return 1; fi
}
