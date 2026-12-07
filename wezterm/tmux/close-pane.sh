#!/usr/bin/env bash
# Cmd+W: close a pane at once, but ask a known agent to exit first so it can save its session
# (panes.lua close_pane). close-pane.sh SOCKET PANE; BOOTSTRAP_WSL comes from tmux.conf.
set -uo pipefail
socket=$1 pane=$2
t() { "${WEZTERM_TMUX_BIN:-tmux}" -S "$socket" "$@"; }
# "PID NAME" of the foreground program, NAME from argv as panes.lua reads it. Not
# #{pane_current_command}: that is the kernel name, and Claude Code's native build is "2.1.317".
front() {
  local pid
  pid=$(t display-message -p -t "$pane" '#{pane_pid}' 2>/dev/null) || return 0
  python3 - "${BOOTSTRAP_WSL:-}" "$pid" 2>/dev/null <<'PY'
import os, sys
sys.path.insert(0, os.path.join(sys.argv[1], "..", "herdr"))
import procinfo
pid = procinfo.stat(sys.argv[2]).tpgid
argv = procinfo.argv(pid)
stem = lambda path: os.path.splitext(os.path.basename(path))[0]
# npm's codex runs as `node .../codex.js`, so an interpreter's script name counts.
name = stem(argv[1]) if len(argv) > 1 and stem(argv[0]) in {'node', 'bun'} else stem(argv[0])
# `devin acp` reads JSON-RPC on stdin; typed text is protocol garbage.
if name == 'devin' and 'acp' in argv[1:]:
    name = ''
print(pid, name)
PY
}

read -r agent command <<<"$(front)"
case ${command:-} in
  claude|devin) quit=/exit ;;
  codex) quit=/quit ;;
  *) quit= ;;
esac
if [[ -n $quit ]]; then
  # Ctrl+C clears typed input or interrupts a turn; a second one would quit Codex outright.
  t send-keys -t "$pane" C-c
  sleep 0.3
  read -r now _ <<<"$(front)"
  if [[ ${now:-} == "$agent" ]]; then
    t send-keys -t "$pane" -l "$quit"
    sleep 0.2
    t send-keys -t "$pane" Enter
  fi
  # Wait on the agent's own pid: no python per poll, and a quick exit ends the wait at once.
  for _ in $(seq 20); do
    kill -0 "$agent" 2>/dev/null || break
    sleep 0.25
  done
fi
t kill-pane -t "$pane" 2>/dev/null || true
