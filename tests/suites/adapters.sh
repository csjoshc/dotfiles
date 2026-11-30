# shellcheck shell=bash disable=SC2154,SC2034 # run.sh defines and reads the shared variables
# Sourced by tests/run.sh, which defines repo, status and report.
# The OMP and OpenCode adapter tests (skills/hooks/adapters/*/*.test.ts) on each host's own runtime. About 13 s a
# host and hundreds of process starts, so --fast leaves them out; a missing host is a skip that --strict fails.
run_adapters() {
  fast_skip adapters && return
  local out rc=0
  out=$("$repo/skills/hooks/adapters/test.sh" 2>&1) || rc=$?
  case $rc in
    0) echo "$out" | grep -E '^(==| [0-9]+ (pass|fail)$)' ;;
    3) report adapters skip "missing: $(sed -n 's/^skip .*: missing: //p' <<<"$out" | sort -u | paste -sd, -)" ;;
    *) status=1; echo "$out" | grep -vE '^\(pass\)'; name_failure skills/hooks/adapters/test.sh ;;
  esac
}
