#!/usr/bin/env bash
# Cmd+W: close a pane at once, but ask Claude or Codex to exit first so it can save its session
# (panes.lua close_pane). close-pane.sh SOCKET PANE
set -uo pipefail
socket=$1 pane=$2
t() { "${WEZTERM_TMUX_BIN:-tmux}" -S "$socket" "$@"; }
front() { t display-message -p -t "$pane" '#{pane_current_command}' 2>/dev/null; }

command=$(front)
case $command in
  claude) quit=/exit ;;
  codex) quit=/quit ;;
  *) quit= ;;
esac
if [[ -n $quit ]]; then
  # Ctrl+C clears typed input or interrupts a turn; a second one would quit Codex outright.
  t send-keys -t "$pane" C-c
  sleep 0.3
  if [[ $(front) == "$command" ]]; then
    t send-keys -t "$pane" -l "$quit"
    sleep 0.2
    t send-keys -t "$pane" Enter
  fi
  for _ in $(seq 20); do
    [[ $(front) == "$command" ]] || break
    sleep 0.25
  done
fi
t kill-pane -t "$pane" 2>/dev/null || true
