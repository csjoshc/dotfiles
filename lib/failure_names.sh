# shellcheck shell=bash
# Sourced by the suite runners. The push gate reads a failing suite's failures by name, and lets a push
# through when every name is in utils/tools/known-failures.toml. A check that fails and names no test
# (a Lua or shell section, a script that crashed before its summary) was invisible beside failures the
# list excuses, so each gets a name here: `FAILED <file>::failed-naming-no-test`, the form the gate reads.

# name_failure <file> [output]: name the failure, unless its output holds unittest's own summary
# (`FAILED (failures=1)`), which comes with the names of the tests that failed.
name_failure() {
  grep -q '^FAILED (' <<<"${2-}" || echo "FAILED $1::failed-naming-no-test"
}

# named <file> <command...>: run a check that is one unittest file, print what it printed, and name its
# failure when it names none. Its status is the command's.
named() {
  local file=$1 out rc
  shift
  out=$("$@" 2>&1)
  rc=$?
  printf '%s\n' "$out"
  ((rc == 0)) || name_failure "$file" "$out"
  return $rc
}
