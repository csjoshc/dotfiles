#!/usr/bin/env bash
set -euo pipefail

skills=$(cd "$(dirname "$0")/../../.." && pwd)
run=$(cd "${1:?usage: baseline.sh RUN_DIRECTORY}" && pwd)
test -f "$run/run.json"
longrun="$skills/../lib/tools/longrun.sh"  # link-ok: base package owns the repository tooling
for case in digest recovery; do
  repo="$run/$case"
  feature="$repo/.worktrees/$case-feature"
  reports="$repo/.agent-local/plan/$case/reports"
  test "$(git -C "$repo" branch --show-current)" = main
  test "$(git -C "$feature" rev-parse HEAD)" = "$(git -C "$repo" rev-parse main)"
  test -z "$(git -C "$feature" status --porcelain)"
  for log in "$reports"/baseline*.log; do
    if test -e "$log"; then
      printf 'Baseline already attempted: %s; inspect it instead of overwriting.\n' "$log" >&2
      exit 1
    fi
  done
done
for case in digest recovery; do
  feature="$run/$case/.worktrees/$case-feature"
  reports="$run/$case/.agent-local/plan/$case/reports"
  (
    cd "$feature"
    "$longrun" start baseline --dir "$reports" -- python3 -B -m unittest discover -s tests -v
    for log in "$reports"/baseline-*.log; do
      "$longrun" wait "$log" --max 0
      cp "$log" "$reports/baseline.log"
      cp "$log.exit" "$reports/baseline.log.exit"
    done
  )
done
