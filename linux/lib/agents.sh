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
  out=$(python3 "$REPO/utils/lib/mcp_seed.py" ${flag[@]+"${flag[@]}"} "$template" "$master" 2>&1) ||
    { linux_layer_failure "cannot create private MCP starter: $out"; return 1; }
  [[ -z $out ]] || echo "$out"
}

linux_agent_sync() {
  local args=()
  ((SYNC)) || { echo 'sync: skipped (--no-sync)'; return 0; }
  ((!DRY)) || args=(--dry-run)
  if ((DRY)) && [[ ${1:-} == linux ]] &&
    { ! linux_command skillshare || ! linux_command jq || [[ ! -r ${SKILLSHARE_CONFIG:-$HOME/.config/skillshare/config.yaml} ]]; }; then
    echo '[dry-run] sync skills after setup installs skillshare and links its config'
  else
    "$REPO/utils/lib/skills.sh" apply ${args[@]+"${args[@]}"} || { linux_layer_failure 'skills.sh apply failed'; return 1; }
  fi
  linux_mcp_seed || return 1
  echo "MCP bindings: reconcile native entries using docs/secrets-summary.md; no automatic rewrite"
}

linux_git_hooks() { # dt hooks, through utils/lib/admin.sh
  command -v pre-commit >/dev/null || { linux_layer_failure 'pre-commit is required for dt hooks'; return 1; }
  command -v gitleaks >/dev/null && gitleaks version >/dev/null || {
    linux_layer_failure 'working Linux gitleaks is required for dt hooks'; return 1;
  }
  # A tar export has files but no .git and gets no hooks; the pre-commit config ships in every checkout
  # that holds this script, so its existence is not probed here.
  [[ -e $REPO/.git ]] || return 0
  if ((DRY)); then
    echo "[dry-run] pre-commit install in $REPO"
    return
  fi

  local release
  local hooks=(--hook-type pre-commit)
  release=$(uname -r) || return
  # WSL and Windows Git may share the hook directory and use different Python interpreters.
  case ${release,,} in
    *microsoft*|*wsl*) ;;
    *)
      if [[ -z ${WSL_DISTRO_NAME:-}${WSL_INTEROP:-}${BOOTSTRAP_WSL_WINDOWS_HOST:-} ]]; then
        hooks+=(--hook-type pre-push)
      fi ;;
  esac
  hooks+=(--hook-type post-merge --hook-type post-rewrite)
  if ! (cd "$REPO" && pre-commit install "${hooks[@]}"); then
    linux_layer_failure "pre-commit install failed in $REPO"; return 1
  fi
}
