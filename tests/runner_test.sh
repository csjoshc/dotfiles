#!/usr/bin/env bash
# Tests for tests/run.sh's result reporting: every suite ends as pass, fail or skip with a reason,
# then its duration, and --strict turns a missing-prerequisite skip into a failure so CI cannot
# pass by not running.
set -u
here=$(cd "$(dirname "$0")" && pwd)
pass=0
failures=()
fakes=$(mktemp -d)
trap 'rm -rf "$fakes"' EXIT

check() { # check <name> <condition exit status>
  if [[ $2 -eq 0 ]]; then pass=$((pass + 1)); else failures+=("$1"); fi
}

if [[ $(uname -s) != Linux ]]; then
  out=$("$here/run.sh" --wsl 2>&1); rc=$?
  check "wsl suite off Linux is an unsupported skip" "$(grep -q '^skip wsl: unsupported' <<<"$out"; echo $?)"
  check "an unsupported skip keeps its reason, then its duration" "$(grep -qE '^skip wsl: unsupported \(.+\) [0-9]+s$' <<<"$out"; echo $?)"
  check "an unsupported skip exits 0" "$(( rc == 0 ? 0 : 1 ))"
  out=$("$here/run.sh" --strict --wsl 2>&1); rc=$?
  check "an unsupported skip still exits 0 under --strict" "$(( rc == 0 ? 0 : 1 ))"
fi

out=$(WEZTERM_BIN=/nonexistent/wezterm "$here/run.sh" --wezterm 2>&1); rc=$?
check "wezterm suite without the app is a missing skip" "$(grep -q '^skip wezterm: missing' <<<"$out"; echo $?)"
check "a missing skip keeps its reason, then its duration" "$(grep -qE '^skip wezterm: missing: .+\) [0-9]+s$' <<<"$out"; echo $?)"
check "a missing skip exits 0 by default" "$(( rc == 0 ? 0 : 1 ))"
check "the summary counts the skip" "$(grep -q '0 passed, 0 failed, 1 skipped' <<<"$out"; echo $?)"

out=$(WEZTERM_BIN=/nonexistent/wezterm "$here/run.sh" --strict --wezterm 2>&1); rc=$?
check "a missing skip exits 1 under --strict" "$(( rc == 1 ? 0 : 1 ))"
check "--strict names the skip as the failure" "$(grep -q 'strict: wezterm skipped' <<<"$out"; echo $?)"

# A fake uv stands in for the skills suite's pytest run, so pass and fail cost no real tests.
printf '#!/bin/sh\nexit 0\n' >"$fakes/uv"; chmod +x "$fakes/uv"
out=$(PATH="$fakes:$PATH" "$here/run.sh" --skills 2>&1)
check "a passing suite ends with its duration" "$(grep -qE '^pass skills [0-9]+s$' <<<"$out"; echo $?)"
printf '#!/bin/sh\nsleep 1\nexit 1\n' >"$fakes/uv"
out=$(PATH="$fakes:$PATH" "$here/run.sh" --skills 2>&1)
check "a failing suite ends with the seconds it ran" "$(grep -qE '^fail skills [1-9][0-9]*s$' <<<"$out"; echo $?)"

out=$("$here/run.sh" --bogus 2>&1); rc=$?
check "an unknown flag exits 2" "$(( rc == 2 ? 0 : 1 ))"

echo "TEST RUNNER TEST: $pass passed, ${#failures[@]} failed"
for f in ${failures[@]+"${failures[@]}"}; do echo "  FAIL: $f"; done
[[ ${#failures[@]} -eq 0 ]]
