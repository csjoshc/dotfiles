#!/usr/bin/env bash
# shellcheck disable=SC2034 # suite files under tests/suites read and set the shared variables
# Entry point for every test in this repo. Six suites, in order:
#   bootstrap  dt lint, then one pytest run (pyproject testpaths): bootstrap.sh,
#              utils/lib/, harness/ and the shared config, against throwaway homes. No terminal emulator
#              involved; they need bash, git, python3, jq and uv (skipped as missing without uv).
#   iterm2     iterm2/tests: Dynamic Profile, daemon against a fake API, notify dual-mode, installer.
#   wezterm    wezterm/tests/run.sh: the Lua config, notify.sh in a private mux, the OMP and opencode
#              checks. The app sections need the WezTerm app (macOS); the tmux, Herdr and node checks run anywhere.
#   wsl        wsl/tests/run.sh: the Ubuntu runtime (zshrc, tmux macros, agent hooks, packages).
#   windows    windows/tests/run.ps1: the PowerShell contracts that do not need native Windows.
#   skills     every tracked skills/**/test_*.py (merge gate, skillsmith, sync, tdd, reviews) via uv,
#              under xdist, in test repos that read no caller git config (the root conftest.py).
# wsl and windows run natively on Linux and elsewhere in a throwaway Ubuntu container
# (tests/container/run.sh), which needs a running Docker engine. The native-only Windows tests
# (skipped off Windows with a reason) run on Windows by hand.
# Usage: tests/run.sh [--strict] [--budgets] [--fast] [--changed[=REF] [--e2e] | --bootstrap | --iterm2 | --wezterm | --wsl | --windows | --skills]
# Suites run at the same time, each one's output held and printed in the order above, so a run takes as long
# as its slowest suite instead of the sum. A pytest suite gets a private --basetemp: two pytest runs on one
# basetemp delete each other's temp dirs.
# --fast is the edit-loop gate: every suite, without the e2e and slow tiers (pytest `-m "not e2e and not slow"`,
# and the real-mux and real-tmux sections of the wezterm suite), and without the wsl and windows suites
# (neither has a fast tier, on Linux too) or wezterm's WSL bridge section, so it starts no container.
# The target is 30 s on a quiet machine; nothing enforces it. When it drifts, `--durations=30` on the
# pytest runs names the tests to tier: one over 1 s that starts processes is `slow`.
# --changed runs only what tests/suites.toml maps the change to: the paths that differ from the
# merge-base with REF (default origin/main), working tree and untracked files included. tests/scope.py
# prints why each path runs what it runs; a path the map does not know runs everything. It also leaves
# out the e2e tier (`-m "not e2e"` on both pytest runs) and prints one
# `changed: left out e2e: ` line naming what it left out. A plain run runs every tier.
# --changed --e2e keeps the e2e tests of the files it selects and prints `changed: included e2e: ` instead;
# an e2e_only path then runs what an edit to bootstrap.sh runs. --e2e needs --changed and contradicts --fast.
# Under --changed the pytest run takes the test files or dirs scope's `pytest:` line names, the skills
# run the files its `skills:` line names (`all`: every tracked one), and both run changed_workers
# xdist workers instead of auto. The edit loop is `uv run pytest -q -p no:xdist <file>`.
# Each suite ends with one line: `pass <suite>`, `fail <suite>` or `skip <suite>: <why>`, then its
# wall time in whole seconds (`pass bootstrap 312s`). A skip is `unsupported` (this OS cannot run
# it), `left out under --fast` (the wsl and windows suites) or `missing: <prerequisite>`; --strict fails on
# `missing` so a run cannot go green by not running, which makes a Docker engine a --strict
# prerequisite off Linux.
# --budgets enforces each test's time budget (TEST_BUDGETS=enforce, the root conftest.py) and runs the
# suites one at a time, since overlap inflates what it measures; a run then takes the sum, about 6 min
# against 2.5 min for the slowest suite. It is its own run, not part of --strict: the push gate reads a
# plain --strict log, and a suite whose only failure is the budget check (pytest exit 7) ends
# `fail <suite> <took> (over budget only)`, which the gate (utils/tools/push_gate.py) excuses.
# Installed-agent tests (wsl/tests/*_live.py) are not part of this run; tests/live.sh runs them
# per module, gated on the agent binaries rather than the OS.
set -u
here=$(cd "$(dirname "$0")" && pwd)
repo=$(dirname "$here")
. "$here/host_env.sh"
# Each suite is tests/suites/<name>.sh defining run_<name>; a new file needs no edit here.
suites=(bootstrap iterm2 wezterm wsl windows skills)
# shellcheck disable=SC1090 # the suite files, by glob
for f in "$here"/suites/*.sh; do . "$f"; done
strict=0 changed="" picked=0 fast=0 e2e=""
usage() { echo "usage: tests/run.sh [--strict] [--budgets] [--fast] [--changed[=REF] [--e2e] | --bootstrap | --iterm2 | --wezterm | --wsl | --windows | --skills]" >&2; exit 2; }
for arg in "$@"; do
  case $arg in
    --fast) fast=1 ;;
    --strict) strict=1 ;;
    --budgets) export TEST_BUDGETS=enforce ;;  # a test over its budget fails; suites then run one at a time
    --changed) changed=origin/main ;;
    --changed=*) changed=${arg#--changed=}; [[ -n $changed ]] || usage ;;
    --e2e) e2e=1 ;;
    --*) n=${arg#--}; [[ -f $here/suites/$n.sh ]] || usage; suites=("$n") picked=1 ;;
    *) usage ;;
  esac
done
[[ -n $changed && $picked == 1 ]] && usage
# --e2e keeps the e2e tests of a --changed selection, and --fast is the run that leaves them out.
[[ -n $e2e && ( -z $changed || $fast == 1 ) ]] && usage
# Without --changed: every suite, pytest over all of pyproject's testpaths and every tier.
# shellcheck disable=SC2034 # read by the suite files
pytest_paths=() not_e2e=()
skills_tests=all workers=auto
# `-n auto` is 16 workers here, and past 8 they only inflate each test's time (skills: 5.1 s at 4 workers, 4.3 s
# at 8, 4.7 s at 16): process starts, not cores, are the limit. xdist reads this for `auto`.
export PYTEST_XDIST_AUTO_NUM_WORKERS=${PYTEST_XDIST_AUTO_NUM_WORKERS:-8}
# --fast skips the slow tier; --changed and a plain run keep it (a slow test runs when its group is selected).
no_slow=$fast
# A --changed selection is mostly small, and auto starts a worker per core; 4 is not yet measured
# against 8 and auto.
changed_workers=4
if [[ -n $changed ]]; then
  plan=$(python3 -B "$here/scope.py" --base "$changed" ${e2e:+--e2e}) || exit 2
  read -r -a suites <<<"$(sed -n 's/^suites: //p' <<<"$plan")"
  read -r -a pytest_paths <<<"$(sed -n 's/^pytest: //p' <<<"$plan")"
  skills_tests=$(sed -n 's/^skills: //p' <<<"$plan") workers=$changed_workers
  if [[ ${#suites[@]} -eq 0 ]]; then
    echo "changed: nothing differs from $changed; nothing to run"
    exit 0
  fi
  runs=""
  ((${#pytest_paths[@]})) && runs=bootstrap
  [[ " ${suites[*]} " == *" skills "* ]] && runs+="${runs:+, }skills"
  if [[ -n $e2e ]]; then
    [[ -z $runs ]] || echo "changed: included e2e: tests marked e2e in the selected files ($runs)"
  else
    not_e2e=(-m "not e2e")
    [[ -z $runs ]] || echo "changed: left out e2e: tests marked e2e ($runs)"
  fi
fi

# --fast also leaves out the slow tier; the suite files read not_e2e as the pytest -m filter.
if ((no_slow)); then
  not_e2e=(-m "not e2e and not slow")
  echo "left out: e2e and slow tests (--fast), and the wsl and windows suites; tests/run.sh without it runs them"
fi
export TESTS_FAST=$no_slow  # the shell-driven suites read this

status=0
passed=0 failed=0 skipped=0
# A test passes when its summary line reports " 0 failed".
suite() {
  local name=$1 out
  shift
  echo "== $name"
  out=$("$@" 2>&1)
  echo "$out" | tail -4
  grep -q " 0 failed" <<<"$out" || status=1
}
# A failing pytest run prints its summary whole, from the budget report or the short test summary to the
# end: the push gate reads every FAILED/ERROR id from the log, and a tail cut the first ones off. A run
# with neither (a crash) prints its last <lines>.
pytest_summary() { # pytest_summary <output> <lines>
  local start
  start=$(grep -nE '^(over budget: |=+ short test summary info)' <<<"$1" | head -1 | cut -d: -f1)
  if [[ -n $start ]]; then tail -n "+$start" <<<"$1"; else tail -n "$2" <<<"$1"; fi
}
report() { # report <suite> pass|fail|skip [reason]
  local took=$((SECONDS - started))s
  case $2 in
    pass) passed=$((passed + 1)); echo "pass $1 $took" ;;
    fail) failed=$((failed + 1)); echo "fail $1 $took" ;;
    budget) failed=$((failed + 1)); echo "fail $1 $took (over budget only)" ;;
    skip)
      skipped=$((skipped + 1)) skip=1; echo "skip $1: $3 $took"
      if [[ $strict -eq 1 && $3 == missing* ]]; then echo "strict: $1 skipped ($3)" >&2; failed=$((failed + 1)); fi ;;
  esac
}
# --fast leaves the wsl and windows suites out on every OS: neither wsl/tests/run.sh nor windows/tests/run.ps1
# has a fast tier, and each alone is past the 30 s (a container pass off Linux, the same work natively).
# A suite file starts with `fast_skip <suite> && return`: it reports the skip and succeeds only under --fast.
fast_skip() {
  [[ $TESTS_FAST == 1 ]] || return 1
  report "$1" skip "left out under --fast (no fast tier)"
}
# The wsl and windows suites off Linux run <command...> in tests/container/run.sh. Exit 3 is no engine;
# the helper's own line saying so is dropped, so the skip line is the one place it shows.
container_suite() { # container_suite <suite> <command...>
  local name=$1
  shift
  "$repo/tests/container/run.sh" "$@" 2>&1 | grep -v '^missing: docker ('
  case ${PIPESTATUS[0]} in
    0) ;;
    3) report "$name" skip "missing: docker (start Docker Desktop or colima start)" ;;
    7) budget=1 ;;
    *) status=1 ;;
  esac
}

# A run_* function either reports its own skip and returns, or lets its tests set `status`.
# A suite whose file never defined its run_* function fails: nothing ran, so it cannot pass (a bare
# "command not found" left status at 0 and reported pass).
# Each suite runs in a subshell writing its output and its counts to a file, so the suites overlap.
results=$(mktemp -d)
# An interrupt stops the suites too; without it they would write into a deleted $results and keep running.
# It stops each suite's whole process tree: killing only the suite subshells left their children running,
# a container helper among them, so its container outlived the run.
# shellcheck disable=SC2046 # one pid per word
process_tree() { local p; for p in "$@"; do echo "$p"; process_tree $(pgrep -P "$p"); done; }
stop_suites() {
  local pids
  # shellcheck disable=SC2046 # one pid per word
  pids=$(process_tree $(jobs -p))
  # shellcheck disable=SC2086 # one pid per word
  [[ -z $pids ]] || kill $pids 2>/dev/null
}
trap 'stop_suites; rm -rf "$results"' EXIT
trap 'exit 130' INT TERM
run_one() {
  local s=$1
  passed=0 failed=0 skipped=0 status=0 skip=0 budget=0 started=$SECONDS
  if ! declare -F "run_$s" >/dev/null; then
    echo "fail $s: tests/suites/$s.sh defines no run_$s"
    report "$s" fail
  else
    "run_$s"
    if [[ $skip -eq 0 ]]; then
      # budget=1: the suite's only failure was pytest's budget check (exit 7); any other failure sets status.
      if [[ $status -ne 0 ]]; then report "$s" fail; elif [[ $budget -eq 1 ]]; then report "$s" budget; else report "$s" pass; fi
    fi
  fi
  echo "$passed $failed $skipped" >"$results/$s.counts"
}
for s in "${suites[@]}"; do
  run_one "$s" >"$results/$s.out" 2>&1 &
  # A budget-enforcing run measures each test's own time, which overlapping suites inflate: one at a time.
  [[ ${TEST_BUDGETS:-} == enforce ]] && wait
done
wait
for s in "${suites[@]}"; do
  cat "$results/$s.out"
  read -r p f k <"$results/$s.counts" || { echo "fail $s: the suite ended without a result"; f=1 p=0 k=0; }
  passed=$((passed + p)) failed=$((failed + f)) skipped=$((skipped + k))
done
echo "$passed passed, $failed failed, $skipped skipped"
[[ $failed -eq 0 ]]
