# shellcheck shell=bash
# WSL keeps Windows checkout links, default-shell changes and notifications.
. "$REPO/lib/platform/config.sh"  # link-ok: base package owns the platform library
. "$REPO/wsl/shell.sh"
. "$REPO/linux/wsl/agents.sh"  # link-ok: agent hooks stay in linux/ as a one-way leaf read

wsl_configure() {
  wsl_runtime_path || return
  wsl_configure_base || return
  wsl_default_shell || return
  linux_configure_shared wsl || return
  wsl_agent_hooks || return
  # shellcheck disable=SC2034  # read by bootstrap-wsl.sh
  linux_freebuff_build || INCOMPLETE=1
  echo 'Linux setup applied. Start login zsh; attach sessions with: tmux new-session -A -s main'
}

