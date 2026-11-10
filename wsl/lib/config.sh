# shellcheck shell=bash
# WSL keeps Windows checkout links, default-shell changes and notifications.
. "$REPO/linux/lib/config.sh"
. "$REPO/wsl/lib/shell.sh"
. "$REPO/wsl/lib/agents.sh"

# Freebuff has no hook host, so its Herdr reporting lives in a locally built binary (BOM.md).
# A failed build leaves the launcher's own download in place, which reports nothing.
wsl_freebuff_build() {
  # It fetches a checkout, bun and an npm package, so it belongs to the package phase.
  # Defaulted: bootstrap-wsl.sh sets it, but a test sourcing this library under set -u may not.
  if ((${NO_PACKAGES:-0})); then echo 'freebuff: skipped (--no-packages)'; return 0; fi
  if ((DRY)); then echo '[dry-run] build Freebuff with the Herdr reporter'; return 0; fi
  bash "$REPO/freebuff/build-herdr.sh" || {
    echo 'freebuff: Herdr build failed; see the error above' >&2
    return 1
  }
}

wsl_configure() {
  wsl_runtime_path || return
  wsl_configure_base || return
  wsl_default_shell || return
  linux_configure_shared wsl || return
  wsl_agent_hooks || return
  wsl_git_hooks || return
  # shellcheck disable=SC2034  # read by bootstrap-wsl.sh
  wsl_freebuff_build || INCOMPLETE=1
  secrets_hint
  echo 'Linux setup applied. Start login zsh; attach sessions with: tmux new-session -A -s main'
}

wsl_config_action() { linux_config_action "$@"; }
