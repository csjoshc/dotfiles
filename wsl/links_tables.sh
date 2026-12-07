# shellcheck shell=bash
# The WSL install rows, read by the WSL shell layer (linux/wsl/shell.sh).
# Needs no variables: paths are repo-relative or $HOME targets.
# shellcheck disable=SC2034  # read by linux/wsl/shell.sh
WSL_LINKS=(
  bin/agent-notify.sh               "$HOME/.local/bin/bootstrap-notify"
  herdr/clone.sh                    "$HOME/.local/bin/bootstrap-clone"
  herdr/fanout.sh                   "$HOME/.local/bin/bootstrap-fanout"
  herdr/jump-agent.py               "$HOME/.local/bin/bootstrap-jump-agent"
  herdr/open-file.py                "$HOME/.local/bin/bootstrap-open-file"  # link-ok: the open-* helpers live with quick-select in herdr/
  herdr/open-image.py               "$HOME/.local/bin/bootstrap-open-image"  # link-ok: the open-* helpers live with quick-select in herdr/
  herdr/quick-select.py             "$HOME/.local/bin/bootstrap-quick-select"
  herdr/scrollback.py               "$HOME/.local/bin/bootstrap-save-scrollback"
  herdr/select-pane.py              "$HOME/.local/bin/bootstrap-select-pane"
  herdr/workspace.py                "$HOME/.local/bin/bootstrap-workspace"
  lib/tmux/base.conf                "$HOME/.tmux.conf"
  linux/zshrc                         "$HOME/.zshrc"
  wsl/inline-image.py               "$HOME/.local/bin/bootstrap-inline-image"
  wsl/omp/bootstrap-notify.js       "$HOME/.omp/agent/extensions/bootstrap-notify.js"
  wsl/opencode/bootstrap-notify.js  "$HOME/.config/opencode/plugins/bootstrap-notify.js"
)
