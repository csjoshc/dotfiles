#!/bin/sh
# Codex registration entry point for the merge gate (see ~/.codex/hooks.json).
#
# Codex fails open: a hook that cannot start, exits non-zero or prints garbage lets the tool
# run. So this wrapper finds a working interpreter, and answers deny itself when there is
# none. The adapter prints deny JSON and always exits 0; an empty answer means allow.
# ../../merge-gate-filter.sh answers a call the gate would allow unread without starting one.
set -u
here=$(CDPATH= cd -- "${0%/*}" && pwd)  # builtins only: a broken PATH must not hide the adapter
filter=$here/../../merge-gate-filter.sh

deny() {  # $1: a reason without quotes or backslashes, so it needs no JSON escaping
  printf '%s\n' "{\"hookSpecificOutput\":{\"hookEventName\":\"PreToolUse\",\"permissionDecision\":\"deny\",\"permissionDecisionReason\":\"BLOCKED [merge-gate]: $1\"}}"
}

# A missing file makes `.` end the shell with an error, which Codex would ignore.
[ -r "$filter" ] || { deny "the hook adapter is missing merge-gate-filter.sh."; exit 0; }
# shellcheck source=SCRIPTDIR/../../merge-gate-filter.sh
. "$filter"
gate_filter
case $? in
  1) exit 0 ;;
  2) deny "the hook adapter could not read its input, so this call was not checked. Nothing ran; retry the same command."
     exit 0 ;;
esac
for python in "${MERGE_GATE_PYTHON:-}" python3 /usr/bin/python3; do
  [ -n "$python" ] || continue
  command -v "$python" >/dev/null 2>&1 || continue
  if out=$(gate_run "$python" "$here/merge-gate.py"); then
    [ -n "$out" ] && printf '%s\n' "$out"
    exit 0
  fi
done
deny "the hook adapter could not start. It needs python3; set MERGE_GATE_PYTHON if it is not on PATH."
