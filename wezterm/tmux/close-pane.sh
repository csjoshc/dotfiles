#!/usr/bin/env bash
# Cmd+W: close a pane at once, but ask Claude or Codex to exit first so it can save its session
# (panes.lua close_pane). close-pane.sh SOCKET PANE
set -uo pipefail
socket=$1 pane=$2
# Physical path: the config dir is a symlink, and ../../wsl must resolve inside the checkout.
wsl=$(cd "$(dirname "$0")" && pwd -P)/../../wsl
t() { "${WEZTERM_TMUX_BIN:-tmux}" -S "$socket" "$@"; }
# The foreground program's name from its argv, as panes.lua agent_exit_command reads it. Not
# #{pane_current_command}: that is the kernel name, and Claude Code's native build is "2.1.317".
front() {
  local pid
  pid=$(t display-message -p -t "$pane" '#{pane_pid}' 2>/dev/null) || return 0
  python3 - "$wsl" "$pid" 2>/dev/null <<'PY'
import os, sys
sys.path.insert(0, sys.argv[1])
import procinfo
argv = procinfo.argv(procinfo.stat(sys.argv[2]).tpgid)
stem = lambda path: os.path.splitext(os.path.basename(path))[0]
# npm's codex runs as `node .../codex.js`, so an interpreter's script name counts.
name = stem(argv[1]) if len(argv) > 1 and stem(argv[0]) in {'node', 'bun'} else stem(argv[0])
print(name)
PY
}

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
