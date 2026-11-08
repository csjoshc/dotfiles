# shellcheck shell=bash
# Shared Linux skill-sync/MCP setup; caller supplies REPO, DRY, SYNC and INCOMPLETE.
# Terminal notification hooks and the Claude interruption-status mod remain WSL-owned.
# shellcheck disable=SC2034  # INCOMPLETE is read by the bootstrap caller.
linux_layer_failure() { echo "FAIL     $*" >&2; INCOMPLETE=1; return 1; }

linux_mcp_seed() {
  local out flag master=$HOME/.secrets/mcp.json template=$REPO/skills/sync/references/mcp.example.json
  if [[ ! -e $master && ! -L $master ]]; then
    [[ -f $template ]] || { echo 'sync: MCP master and template missing; skipped'; return 0; }
  fi
  ((DRY)) && flag=(--dry-run) || flag=()
  out=$(python3 "$REPO/lib/mcp_seed.py" ${flag[@]+"${flag[@]}"} "$template" "$master" 2>&1) ||
    { linux_layer_failure "cannot create private MCP starter: $out"; return 1; }
  [[ -z $out ]] || echo "$out"
}

linux_agent_sync() {
  local sync=$REPO/skills/sync
  local args=()
  ((SYNC)) || { echo 'sync: skipped (--no-sync)'; return 0; }
  if [[ ! -f $sync/sync.py ]]; then
    linux_layer_failure 'sync.py missing'; return 1
  fi
  ((!DRY)) || args=(--audit)
  python3 "$sync/sync.py" ${args[@]+"${args[@]}"} || { linux_layer_failure 'sync.py failed'; return 1; }
  linux_mcp_seed || return 1
  echo "MCP bindings: reconcile native entries using docs/operations.md#secrets; no automatic rewrite"
}

# The shared helper uses BSD stat. Scope the compatibility function to a subshell.
linux_secrets_setup() (
  stat() {
    if [[ ${1:-} == -f && ${2:-} == %Lp ]]; then shift 2; command stat -c %a -- "$@";
    else command stat "$@"; fi
  }
  secrets_setup
)

linux_git_hooks() {
  ((GITHOOKS)) || return 0
  command -v pre-commit >/dev/null || { linux_layer_failure 'pre-commit is required for --git-hooks'; return 1; }
  command -v gitleaks >/dev/null && gitleaks version >/dev/null || {
    linux_layer_failure 'working Linux gitleaks is required for --git-hooks'; return 1;
  }
  [[ -e $REPO/.git && -f $REPO/.pre-commit-config.yaml ]] || return 0
  if ((DRY)); then echo "[dry-run] pre-commit install in $REPO";
  elif ! (cd "$REPO" && pre-commit install --hook-type pre-commit --hook-type post-merge --hook-type post-rewrite); then
    linux_layer_failure "pre-commit install failed in $REPO"; return 1
  fi
}
