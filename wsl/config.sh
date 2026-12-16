# shellcheck shell=bash
# WSL keeps Windows checkout links, default-shell changes and notifications.
# This file is the declared exception to wsl/shell.sh's no-linux-import rule: it is the WSL
# composition root bootstrap-wsl.sh sources to sequence its steps, so it legitimately sequences
# the shared linux_*-named platform delegates (linux_configure_shared, linux_freebuff_build)
# against the WSL base. The rule binds layer files such as shell.sh, which must not import
# linux/; the sequencer that the caller sources is where the layers are composed.
# INCOMPLETE policy: a sequencing step that fails returns at once (later steps depend on it, and
# bootstrap-wsl.sh runs under set -e, so the run stops either way). The freebuff build is the
# last step and the one exception: it is optional (lib/platform/config.sh keeps the launcher's
# download in place on failure), so its failure sets INCOMPLETE=1 and sequencing continues to
# the final hint, while bootstrap-wsl.sh's closing ((INCOMPLETE == 0)) still fails the run.
# wsl/check.sh differs on purpose: it writes nothing and its checks are independent, so it runs
# them all, folds failures into its exit code and never touches INCOMPLETE.
. "$REPO/lib/platform/config.sh"  # link-ok: base package owns the platform library
. "$REPO/wsl/shell.sh"
. "$REPO/wsl/agents.sh"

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

