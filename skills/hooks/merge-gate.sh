#!/bin/sh
# Claude Code and Devin entry point for merge-gate.py: `/bin/sh merge-gate.sh <python>`
# (harness/claude.py, harness/devin.py). merge-gate-filter.sh answers a call the gate would
# allow unread, so most shell calls start no interpreter. Exit 2 blocks in both harnesses;
# Devin runs the call on any other exit, so a lost payload blocks here.
set -u
here=$(CDPATH= cd -- "${0%/*}" && pwd)
# A missing file makes `.` end the shell with a status Devin would ignore.
[ -r "$here/merge-gate-filter.sh" ] || {
  echo "BLOCKED [merge-gate]: $here/merge-gate-filter.sh is missing, so this call was not checked." >&2
  exit 2
}
. "$here/merge-gate-filter.sh"

gate_filter
case $? in
  1) exit 0 ;;
  2) echo "BLOCKED [merge-gate]: the hook could not read its input, so this call was not checked. Nothing ran; retry the same command." >&2
     exit 2 ;;
esac
gate_run "${1:-python3}" "$here/merge-gate.py"
status=$?
case $status in 0|2) exit "$status" ;; esac
# A missing interpreter (127) or a crash before the gate's main() would let Devin run the call.
echo "BLOCKED [merge-gate]: the gate could not run (exit $status), so this call was not checked. Nothing ran; tell the user." >&2
exit 2
