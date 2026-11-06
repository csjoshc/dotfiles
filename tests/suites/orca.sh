#!/usr/bin/env bash
run_orca() {
  local out rc=0
  if ! command -v node >/dev/null; then
    report orca skip "missing: node (Brewfile)"
    return
  fi
  out=$(node --test "$repo"/orca/tests/*.test.mjs 2>&1) || rc=$?
  if ((rc)); then
    status=1
    printf '%s\n' "$out" | tail -35
  else
    printf '%s\n' "$out" | tail -8
  fi
}
