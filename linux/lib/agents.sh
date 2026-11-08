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
