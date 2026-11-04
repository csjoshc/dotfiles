#!/usr/bin/env bash
# Kill WezTerm processes an earlier test run left behind: sandbox GUIs (tests/*/sandbox.lua) and
# private mux servers (a temp mux.lua). The exit traps in run.sh, stress.py and repro.py die with
# their parent when an agent's command timeout SIGKILLs it, so every run reaps first instead.
# A live run's processes are its runner's children, so only orphans (parent pid 1) go.
# Your real WezTerm never matches: it runs wezterm.lua, and its server has no --config-file.
# Usage: reap.sh            prints one line per kill, exits 0
set -u
pids=$( { pgrep -f -- '--config-file [^ ]*/tests/[^ ]*/sandbox\.lua'
         pgrep -f -- 'wezterm-mux-server --config-file [^ ]*/mux\.lua'; } | sort -un)
killed=
for pid in $pids; do
  [[ $pid == "$$" || $pid == "$PPID" ]] && continue
  [[ $(ps -o ppid= -p "$pid") -eq 1 ]] || continue
  echo "reap     killing leftover $(ps -o comm= -p "$pid" 2>/dev/null) ($pid)"
  kill "$pid" 2>/dev/null && killed+=" $pid"
done
# Processes still up after a grace period get the hard kill.
if [[ -n $killed ]]; then
  sleep 1
  for pid in $killed; do kill -9 "$pid" 2>/dev/null; done
fi
exit 0
