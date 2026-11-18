# shellcheck shell=bash
# Shared Ubuntu home/agent setup. Does not import WSL links, shell changes or notifications.
# The native entry point must choose a supported harness profile and call runtime preflight.
. "$REPO/utils/lib/common.sh"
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
  if (( ! DRY )) && ! linux_command cc-safety-net && ! linux_command npm; then
    echo 'cc-safety-net: Linux npm is required; initialize the existing Linux Node provider' >&2
    return 1
  fi
  # shellcheck disable=SC2034  # read by the bootstrap caller
  guard_install || INCOMPLETE=1
  # shellcheck disable=SC2034  # read by the bootstrap caller
  guard_rules_sync || INCOMPLETE=1
  # omp.herdr links the Herdr state reporter into a WezTerm pane; native Linux has no
  # frontend for it (harness/omp.py gates it to mac and wsl), so it stays off the linux list.
  local parts=(
    claude.gate claude.deny devin.deny codex.gate devin.gate opencode.gate opencode.permissions omp.gate omp.defaults
    claude.safety codex.safety devin.safety opencode.safety omp.safety claude.lint devin.lint omp.lint opencode.lint
  )
  [[ $profile == linux ]] || parts+=(omp.herdr)
  python3 "$REPO/harness/apply.py" "${args[@]}" "${parts[@]}" || return
  linux_agent_sync "$profile" || return
}
