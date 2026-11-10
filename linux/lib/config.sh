# shellcheck shell=bash
# Shared Ubuntu home/agent setup. Does not import WSL links, shell changes or notifications.
# The native entry point must choose a supported harness profile and call runtime preflight.
. "$REPO/utils/lib/common.sh"
. "$REPO/utils/lib/secrets.sh"
. "$REPO/linux/lib/packages.sh"
. "$REPO/linux/lib/packs.sh"
. "$REPO/utils/lib/vaults.sh"
. "$REPO/linux/lib/shell.sh"
. "$REPO/linux/lib/agents.sh"
export PATH="$HOME/.local/bin:$PATH"

# Run after platform-specific runtime/base setup. Caller owns optional hooks,
# login-shell policy and final hints, keeping WSL's established operation order.
linux_configure_shared() {
  local profile=$1
  local args=(--profile "$profile" --stamp "$STAMP")
  (( ! DRY )) || args+=(--dry-run)
  packs_install_all || return
  if ! linux_command cc-safety-net && ! linux_command npm; then
    echo 'cc-safety-net: Linux npm is required; initialize the existing Linux Node provider' >&2
    return 1
  fi
  # shellcheck disable=SC2034  # read by the bootstrap caller
  guard_install || INCOMPLETE=1
  # shellcheck disable=SC2034  # read by the bootstrap caller
  guard_rules_sync || INCOMPLETE=1
  python3 "$REPO/harness/apply.py" "${args[@]}" \
    claude.gate claude.deny codex.gate devin.gate opencode.gate opencode.permissions omp.gate omp.defaults omp.herdr \
    claude.safety codex.safety devin.safety opencode.safety omp.safety claude.lint devin.lint omp.lint opencode.lint || return
  linux_agent_sync || return
}

linux_config_action() {
  local action=$1 value=$2 order=$3 update=$4
  case $action in
    add-pack) pack_add "$value" "$order" ;;
    remove-pack)
      [[ $value =~ ^[a-z0-9][a-z0-9_-]*$ ]] || { echo 'pack: invalid name' >&2; return 2; }
      pack_remove "$value" ;;
    secrets) linux_secrets_setup ;;
    add-vault|capture-vault|remove-vault)
      linux_command git && linux_command jq || {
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
