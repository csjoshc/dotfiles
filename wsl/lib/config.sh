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

# The inspector's Herdr plugin (docs/agentglass.md); the script holds the pin and skips without Herdr.
wsl_agentglass_plugin() {
  # A GitHub fetch, so it belongs to the package phase: dt up runs --no-packages and never installs it.
  if ((${NO_PACKAGES:-0})); then echo 'agentglass: skipped (--no-packages)'; return 0; fi
  if ((DRY)); then echo '[dry-run] python3 wezterm/herdr/agentglass_plugin.py --install'; return 0; fi
  python3 "$REPO/wezterm/herdr/agentglass_plugin.py" --install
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
  # shellcheck disable=SC2034  # read by bootstrap-wsl.sh
  wsl_agentglass_plugin || INCOMPLETE=1
  secrets_hint
  echo 'Linux setup applied. Start login zsh; attach sessions with: tmux new-session -A -s main'
}

wsl_config_action() { linux_config_action "$@"; }
