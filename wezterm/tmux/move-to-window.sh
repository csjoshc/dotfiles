#!/usr/bin/env bash
# Cmd+Shift+N: move the pane into its own WezTerm window, keeping its process. The pane goes to
# a new tmux session, and a new WezTerm window attaches to it. move-to-window.sh SOCKET PANE
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
socket=$1 pane=$2
t() { "${WEZTERM_TMUX_BIN:-tmux}" -S "$socket" "$@"; }

gui=$(t show-options -gv @wezterm_gui_sock 2>/dev/null || true)
[[ -S $gui ]] || { t display-message 'move to window: WezTerm GUI socket unknown; reopen the window'; exit 0; }
session=$(t new-session -d -P -F '#{session_id}' -c "$HOME")
placeholder=$(t list-windows -t "$session" -F '#{window_id}')
t break-pane -d -s "$pane" -t "$session:"
t kill-window -t "$placeholder"
WEZTERM_UNIX_SOCKET=$gui "$(command -v wezterm || echo /Applications/WezTerm.app/Contents/MacOS/wezterm)" cli spawn --new-window \
  -- "$here/attach.sh" "$session" >/dev/null
