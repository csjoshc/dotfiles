#!/usr/bin/env bash
# Runs the wsl or windows suite in the container and tells test-impact which files the run read there.
# The container works on a copy of the tree, so the host sees none of its reads: inside, every file and
# directory gets an old access time first, and the ones whose time moved are written to $TEST_IMPACT_READS.
# Usage: tests/container/traced.sh wsl|windows. The suite's own status; 3 when there is no docker engine.
set -uo pipefail
here=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
case ${1:-} in
  wsl) suite=(bash wsl/tests/run.sh) ;;
  windows) suite=(pwsh -NoProfile -File windows/tests/run.ps1) ;;
  *) echo "usage: tests/container/traced.sh wsl|windows" >&2; exit 2 ;;
esac
# relatime moves an access time only when it is older than the modification time, hence the year 2000.
# Without trustctime=false git would take the new change times for edits and read every file to compare.
trace='git config core.trustctime false; sleep 2; git status >/dev/null 2>&1
find . -path ./.git -prune -o -exec touch -a -h -d "2000-01-01 00:00:00" {} + 2>/dev/null
touch /tmp/stamp; sleep 1.1
"$@"; status=$?
echo @@READS
find . -path ./.git -prune -o -type f -anewer /tmp/stamp -printf "%P\n" -o -type d -anewer /tmp/stamp -printf "%P/\n"
exit $status'
out=$("$here/run.sh" bash -c "$trace" trace "${suite[@]}" 2>&1)
status=$?
printf '%s\n' "${out%%@@READS*}"
if [[ -n ${TEST_IMPACT_READS:-} && $out == *@@READS* ]]; then printf '%s\n' "${out#*@@READS}" >"$TEST_IMPACT_READS"; fi
exit "$status"
