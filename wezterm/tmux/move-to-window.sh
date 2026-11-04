#!/usr/bin/env bash
# Cmd+Shift+N: move the pane into its own WezTerm window, keeping its process. The pane goes to
# a new tmux session, and a new WezTerm window attaches to it. move-to-window.sh SOCKET PANE
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
socket=$1 pane=$2
t() { "${WEZTERM_TMUX_BIN:-tmux}" -S "$socket" "$@"; }

gui=$(t show-options -Aqv -t "$pane" @wezterm_gui_sock)  # -A: fall back to the global copy
if [[ -z $gui ]]; then
  t display-message 'move to window: WezTerm GUI socket unknown; reopen the window'
  exit 0
fi
if [[ -n ${WEZTERM_TMUX_DISTRO:-} ]]; then
  launch=(env WSLENV=WEZTERM_UNIX_SOCKET/w "WEZTERM_UNIX_SOCKET=$gui" "$WEZTERM_TMUX_CLI"
    cli spawn --new-window --domain-name "WSL:$WEZTERM_TMUX_DISTRO" --
    /usr/bin/zsh -lc 'exec bash "$@"' zsh "$here/attach.sh")
else
  launch=(env "WEZTERM_UNIX_SOCKET=$gui" "$(command -v wezterm || echo /Applications/WezTerm.app/Contents/MacOS/wezterm)"
    cli spawn --new-window -- "$here/attach.sh")
fi
session=$(t new-session -d -P -F '#{session_id}' -c "$HOME")
placeholder=$(t list-windows -t "$session" -F '#{window_id}')
if ! "${launch[@]}" "$session" >/dev/null 2>&1 || ! t break-pane -d -s "$pane" -t "$session:"; then
  t kill-session -t "$session"
  t display-message 'move to window: could not open the new WezTerm window'
  exit 0
fi
t kill-window -t "$placeholder"
