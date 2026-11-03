#!/usr/bin/env bash
# What each trial WezTerm window runs: one tmux session per window. A new window reattaches the
# most recently used detached session (closing a window detaches, like the mux server did) after
# pruning tabs that hold only idle shells in $HOME (prune.lua). attach.sh SESSION attaches one.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
server=${TRIAL_TMUX:-trial}  # tests pass their own server name
t() { /opt/homebrew/bin/tmux -L "$server" -f "$here/tmux.conf" "$@"; }

t start-server
# The trial GUI's own socket, so a tmux binding can open a new WezTerm window.
[[ -n ${WEZTERM_UNIX_SOCKET:-} ]] && t set-option -g @trial_gui_sock "$WEZTERM_UNIX_SOCKET"

if (( $# )); then
  exec /opt/homebrew/bin/tmux -L "$server" attach-session -t "$1"
fi

while read -r attached window; do
  [[ $attached == 0 ]] || continue
  busy=$(t list-panes -t "$window" -F '#{pane_current_command}	#{pane_current_path}' |
    awk -F '\t' -v home="$HOME" '!($1 ~ /^-?(zsh|bash|sh|fish)$/ && $2 == home)')
  [[ -n $busy ]] || t kill-window -t "$window"
done < <(t list-windows -a -F '#{session_attached} #{window_id}' 2>/dev/null)

target=$(t list-sessions -F '#{session_attached} #{session_activity} #{session_id}' 2>/dev/null |
  awk '$1 == 0' | sort -k2 -nr | awk 'NR == 1 {print $3}')
if [[ -n $target ]]; then
  exec /opt/homebrew/bin/tmux -L "$server" attach-session -t "$target"
fi
exec /opt/homebrew/bin/tmux -L "$server" new-session -c "$HOME"
