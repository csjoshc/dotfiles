# shellcheck shell=bash
# Shared Ubuntu home/agent setup. Does not import WSL links, shell changes or notifications.
# The native entry point must choose a supported harness profile and call runtime preflight.
. "$REPO/lib/shell/common.sh"  # link-ok: base package owns the shared shell library
. "$REPO/lib/platform/packages.sh"
. "$REPO/lib/platform/packs.sh"
. "$REPO/lib/shell/vaults.sh"
. "$REPO/lib/platform/shell.sh"
. "$REPO/lib/platform/agents.sh"
export PATH="$HOME/.local/bin:$PATH"

# Freebuff has no hook host, so its Herdr and Rex reporting lives in a locally built binary (BOM.md).
# A failed build leaves the launcher's own download in place, which reports nothing.
linux_freebuff_build() {
  # It fetches a checkout, bun and an npm package, so it belongs to the package phase.
  # Defaulted: the bootstrap scripts set it, but a test sourcing this library under set -u may not.
  if ((${NO_PACKAGES:-0})); then echo 'freebuff: skipped (--no-packages)'; return 0; fi
  if ((DRY)); then echo '[dry-run] build Freebuff with the Herdr reporter'; return 0; fi
  if [[ -z ${FREEBBUFF_BUILD_SRC-} ]]; then echo "linux_freebuff_build: FREEBBUFF_BUILD_SRC is not set (the caller names the builder)" >&2; return 1; fi
  # Freebuff is optional: with none installed there is nothing to patch (BOM.md).
  if ! bash "$FREEBBUFF_BUILD_SRC" --present; then echo 'freebuff: skipped (not installed)'; return 0; fi
  bash "$FREEBBUFF_BUILD_SRC" || {
    echo 'freebuff: Herdr build failed; see the error above' >&2
    return 1
  }
}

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
  mwg_install || INCOMPLETE=1
  # shellcheck disable=SC2034  # read by the bootstrap caller
  guard_rules_sync || INCOMPLETE=1
  # omp.herdr links the Herdr state reporter into a WezTerm pane; native Linux has no
  # frontend for it (harness/omp.py gates it to mac and wsl), so it stays off the linux list.
  local parts=(
    claude.gate claude.deny devin.deny codex.gate devin.gate opencode.gate opencode.permissions omp.gate omp.defaults
    claude.safety codex.safety devin.safety opencode.safety omp.safety claude.lint codex.lint devin.lint omp.lint opencode.lint
  )
  [[ $profile == linux ]] || parts+=(omp.herdr)
  # The base links land before this runs (native_linux_setup; wsl_configure_base in
  # wsl/shell.sh), so the installed name is this checkout's apply.py; a dry run installs
  # no links, so it echoes like dt_record.
  if (( DRY )); then
    echo "[dry-run] harness-apply ${args[*]} ${parts[*]}"
  else
    harness-apply "${args[@]}" "${parts[@]}" || return
  fi
  linux_agent_sync "$profile" || return
}
