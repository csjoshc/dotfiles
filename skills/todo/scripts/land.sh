#!/usr/bin/env bash
# Land one VERIFIED ticket in one command: the scratch candidate, its check, the leftover processes, the landing.
#   land.sh <dag> <id> -- <check command...>
# Runs `todo.py land` for the candidate, the check inside the scratch through longrun.sh with its log in
# the plan's reports/, `todo.py reap`, then `todo.py land --log`. Prints the helper's last line; the
# steps' own output goes to stderr. Exit 0: the ticket is COMPLETE. Exit 1: a step refused, or the
# check failed and the ticket was ejected. Exit 2: usage.
# Safe to run again after an interruption: a candidate that exists is kept, a check of the same tree
# that runs or finished is reused, and a check that died without an exit record is started again once.
# A COMPLETE ticket is left as it is.
# For a hung check whose leader died, run todo.py reap <dag> <id> in another session.
# The check is run as the argv given, never through a shell.
# Runs on macOS /bin/bash 3.2.
set -u
unset CDPATH

here=$(cd "$(dirname "$0")" && pwd)
todo=$here/todo.py
longrun=$here/../../../lib/tools/longrun.sh  # link-ok: base package owns the repository tooling

usage() {
  echo "usage: land.sh <dag> <id> -- <check command...>" >&2
  exit 2
}

[ $# -ge 4 ] && [ "$3" = -- ] || usage
dag=$1 id=$2
shift 3
case $id in '' | [!A-Za-z0-9]* | *[!A-Za-z0-9_-]*) usage ;; esac
[ -f "$dag" ] || { echo "land.sh: no DAG at $dag" >&2; exit 1; }
dag=$(cd "$(dirname "$dag")" && pwd)/$(basename "$dag")
reports=$(dirname "$dag")/reports

# The newest log of this ticket's check whose first line names the tree: longrun.sh writes state=<tree> there.
check_log() { # check_log <tree> [abandoned log to skip]
  local log
  # shellcheck disable=SC2012 # the names are longrun.sh's own: land-<id>-<stamp>.log
  ls -t "$reports"/land-"$id"-*.log 2>/dev/null | while IFS= read -r log; do
    if [ "$log" != "${2:-}" ] && [ "$(head -n 1 "$log")" = "state=$1" ] && [ -f "$log.pid" ]; then
      echo "$log"
      break
    fi
  done
}

wait_for_check() {
  "$longrun" wait "$1" --max 0 >&2
  case $? in
    0 | 1) return 0 ;; # land reads the exit record, if the job left one
    *) echo "land.sh: could not wait on the check: $1" >&2; return 1 ;;
  esac
}

out=$(python3 "$todo" land "$dag" "$id") || exit 1
last=$(printf '%s\n' "$out" | tail -n 1)
scratch=$(printf '%s\n' "$out" | sed -n 's/^Scratch: //p')
if [ -z "$scratch" ]; then
  # No check is due: the ticket is COMPLETE, or an earlier call ejected it.
  echo "$last"
  case $last in "$id: COMPLETE"*) exit 0 ;; *) exit 1 ;; esac
fi

mkdir -p "$reports" || exit 1
tree=$(git -C "$scratch" rev-parse 'HEAD^{tree}') || exit 1
log=$(check_log "$tree")
if [ -n "$log" ]; then
  wait_for_check "$log" || exit 1
fi
if [ -z "$log" ] || [ ! -s "$log.exit" ]; then
  [ -z "$log" ] || echo "land.sh: restarting the interrupted check: $log" >&2
  (cd "$scratch" && "$longrun" start "land-$id" --dir "$reports" -- "$@") >&2 || exit 1
  log=$(check_log "$tree" "$log")
  [ -n "$log" ] || { echo "land.sh: the check left no log of tree $tree in $reports" >&2; exit 1; }
  wait_for_check "$log" || exit 1
fi
[ -s "$log.exit" ] || { echo "land.sh: the check left no exit record: $log" >&2; exit 1; }

reaped=$(python3 "$todo" reap "$dag" "$id") || exit 1
if [ -n "$reaped" ]; then
  echo "$reaped" >&2
  sleep 1 # a process ended a moment ago may still be listed
fi

out=$(python3 "$todo" land "$dag" "$id" --log "$log") || exit 1
last=$(printf '%s\n' "$out" | tail -n 1)
echo "$last"
case $last in "$id: COMPLETE"*) exit 0 ;; *) exit 1 ;; esac
