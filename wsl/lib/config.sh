# shellcheck shell=bash
# Keep shared asset/overlay semantics; only the OS and terminal adapters differ.
. "$REPO/lib/common.sh"
. "$REPO/lib/secrets.sh"
. "$REPO/wsl/lib/packs.sh"
. "$REPO/lib/vaults.sh"
. "$REPO/wsl/lib/shell.sh"
. "$REPO/wsl/lib/agents.sh"
export PATH="$HOME/.local/bin:$PATH"

wsl_configure() {
  local args=(--profile wsl --stamp "$STAMP")
  (( ! DRY )) || args+=(--dry-run)
  wsl_runtime_path || return
  wsl_configure_base || return
  wsl_default_shell || return
  packs_install_all || return
  if ! wsl_linux_command cc-safety-net && ! wsl_linux_command npm; then
    echo 'cc-safety-net: Linux npm is required; initialize the existing Linux Node provider' >&2
    return 1
  fi
  guard_install || INCOMPLETE=1
  guard_rules_sync || INCOMPLETE=1
  python3 "$REPO/harness/apply.py" "${args[@]}" \
    claude.gate claude.deny codex.gate devin.gate opencode.gate opencode.permissions omp.gate omp.defaults \
    claude.safety codex.safety devin.safety opencode.safety omp.safety || return
  wsl_agent_sync || return
  wsl_agent_hooks || return
  wsl_git_hooks || return
  secrets_hint
  echo 'Linux setup applied. Start login zsh; attach sessions with: tmux new-session -A -s main'
}

wsl_config_action() {
  local action=$1 value=$2 order=$3 update=$4
  case $action in
    add-pack) pack_add "$value" "$order" ;;
    remove-pack)
      [[ $value =~ ^[a-z0-9][a-z0-9_-]*$ ]] || { echo 'pack: invalid name' >&2; return 2; }
      pack_remove "$value" ;;
    secrets) wsl_secrets_setup ;;
    add-vault|capture-vault|remove-vault)
      wsl_linux_command git && wsl_linux_command jq || {
        echo 'vault: Linux git and jq are required; run the package setup first' >&2; return 1;
      }
      case $action in
        add-vault)
          if ((update)); then vault_add "$value" update; else vault_add "$value"; fi ;;
        capture-vault) vault_capture "$value" ;;
        remove-vault) vault_remove "$value" ;;
      esac ;;
    *) echo "unknown configuration action: $action" >&2; return 2 ;;
  esac
}

wsl_config_status() {
  local failed=0 vault_status
  wsl_shell_status || failed=1
  wsl_default_shell_status || failed=1
  packs_status || failed=1
  guard_status || failed=1
  if wsl_linux_command jq; then
    vault_status=$(vaults_status) || failed=1
    printf '%s\n' "$vault_status"
    if [[ $vault_status =~ (^|$'\n')DRIFT[[:space:]] ||
          $vault_status =~ missing=[1-9] || $vault_status =~ [[:space:]]MISSING[[:space:]] ]]; then failed=1; fi
  else
    echo 'vault: Linux jq missing; cannot inspect registered vaults'; failed=1
  fi
  return "$failed"
}
