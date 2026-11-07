# shellcheck shell=bash
# shellcheck disable=SC2034  # read by bootstrap-wsl.sh
wsl_layer_failure() { echo "FAIL     $*" >&2; INCOMPLETE=1; return 1; }

wsl_mcp_seed() {
  local out flag master=$HOME/.secrets/mcp.json template=$REPO/skills/sync/references/mcp.example.json
  if [[ ! -e $master && ! -L $master ]]; then
    [[ -f $template ]] || { echo 'sync: MCP master and template missing; skipped'; return 0; }
  fi
  ((DRY)) && flag=(--dry-run) || flag=()
  out=$(python3 "$REPO/lib/mcp_seed.py" ${flag[@]+"${flag[@]}"} "$template" "$master" 2>&1) ||
    { wsl_layer_failure "cannot create private MCP starter: $out"; return 1; }
  [[ -z $out ]] || echo "$out"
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
