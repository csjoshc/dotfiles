# shellcheck shell=bash
# WSL keeps Windows checkout links, default-shell changes and notifications.
. "$REPO/linux/lib/config.sh"
. "$REPO/wsl/lib/shell.sh"
. "$REPO/wsl/lib/agents.sh"

wsl_configure() {
  wsl_runtime_path || return
  wsl_configure_base || return
  wsl_default_shell || return
  linux_configure_shared wsl || return
  wsl_agent_hooks || return
  wsl_git_hooks || return
  secrets_hint
  echo 'Linux setup applied. Start login zsh; attach sessions with: tmux new-session -A -s main'
}

wsl_config_action() { linux_config_action "$@"; }
