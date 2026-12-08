#!/usr/bin/env bash
# shellcheck disable=SC2034 # suite files under tests/suites read and set the shared variables
# Entry point for every test in this repo. Eight suites, in order:
#   bootstrap  dt lint, then two pytest runs (pyproject testpaths; the e2e tier apart): bootstrap.sh,
#              utils/lib/, harness/ and the shared config, against throwaway homes. No terminal emulator
#              involved; they need bash, git, python3, jq and uv (skipped as missing without uv).
#   iterm2     iterm2/tests: Dynamic Profile, daemon against a fake API, notify dual-mode, installer.
#   wezterm    wezterm/tests/run.sh: the Lua config, notify.sh in a private mux, the OMP and opencode
#              checks. The app sections need the WezTerm app (macOS); the tmux, Herdr and node checks run anywhere.
#   wsl        wsl/tests/run.sh: the Ubuntu runtime (zshrc, tmux macros, agent hooks, packages).
#   windows    windows/tests/run.ps1: the PowerShell contracts that do not need native Windows.
#   skills     every tracked skills/**/test_*.py (merge gate, skillsmith, sync, tdd, reviews) via uv,
#              under xdist, in test repos that read no caller git config (the root conftest.py).
#   adapters   skills/hooks/adapters/test.sh: the OMP and OpenCode adapter .test.ts files, on omp and opencode.
#   components av/web/test-components.sh: the board client's component tests, one vitest run for all of them.
#              --fast keeps it: a browser test split into a component test moves its cost here.
# wsl and windows run natively on Linux and elsewhere in a throwaway Ubuntu container
# (tests/container/run.sh), which needs a running Docker engine. The native-only Windows tests
# (skipped off Windows with a reason) run on Windows by hand.
# Usage: tests/run.sh [--strict] [--fast] [--bootstrap | --iterm2 | --wezterm | --wsl | --windows | --skills
#                      | --adapters | --components]
# Suites run at the same time, each one's output held and printed in the order above, so a run takes as long
# as its slowest suite instead of the sum; a host under 6 GiB runs them in turn instead (see small_host).
# A pytest suite gets a private --basetemp: two pytest runs on one
# basetemp delete each other's temp dirs.
# --fast is the edit-loop gate and it is scoped: it runs the test-impact units this checkout's change
# reaches (lib/tools/impact.py), and nothing else. A unit records the files its last passing
# run read, so an untouched suite costs nothing and a touched one runs because the change reached it.
# That is the same evidence a push needs (lib/tools/push_gate.py takes no other), so the fast run and
# the gate cannot disagree. It leaves out the e2e tier (the browser journeys) as a unit does.
# --fast --all runs every suite's fast tier instead, without e2e and slow, which is the worst case an
# edit can wait on and what `tdd --budget <file> --runner <runner> fast` times; it is not what a push needs.
# The edit loop itself is `uv run pytest -q -p no:xdist <file>`.
# Each suite ends with one line: `pass <suite>`, `fail <suite>` or `skip <suite>: <why>`, then its
# wall time in whole seconds (`pass bootstrap 312s`). A skip is `unsupported` (this OS cannot run
# it), `left out under --fast` (the wsl, windows and adapters suites) or `missing: <prerequisite>`; --strict fails on
# `missing` so a run cannot go green by not running, which makes a Docker engine a --strict
# prerequisite off Linux.
# Installed-agent tests (wsl/tests/*_live.py) are not part of this run; tests/live.sh runs them
# per module, gated on the agent binaries rather than the OS.
set -u
# Seven pytest suites at once oversubscribed this 4 GiB host's four cores and its slice; the agents
# need the memory more than the suites need to overlap.
small_host() {
  local kb
  kb=$(awk '/^MemTotal:/ {print $2}' /proc/meminfo 2>/dev/null) || return 1
  [[ -n $kb && $kb -lt 6000000 ]]
}
# A full run on the Pi put the agents into the kernel's memory killer: seven suites at once filled
# the login user's slice, and the largest process in it was an agent, then Paseo. A small host runs
# the suites in their own capped scope, so a test worker is the victim. UBUNTU.md, "Before large
# builds", has the caps and the sums.
# What the slice has left, less a reserve for the agents' own growth. The budget counts the agents'
# committed memory (`anon`), not memory.current: that carries the page cache the kernel reclaims under
# pressure, so 1.4 GiB of it left the bootstrap suite 256 MiB and the kernel killed it (pi400,
# 2026-12-02). The floor is above the largest suite measured there, 380 MiB (docs/linux-pi-host.md).
scope_cap() {
  local dir=${TESTS_SLICE_CGROUP:-/sys/fs/cgroup/user.slice/user-$UID.slice}
  local max anon
  max=$(cat "$dir/memory.max" 2>/dev/null) || return 1
  anon=$(awk '$1 == "anon" {print $2}' "$dir/memory.stat" 2>/dev/null) || return 1
  [[ $max =~ ^[0-9]+$ && $anon =~ ^[0-9]+$ ]] || return 1
  local mib=$(( (max - anon - 134217728) / 1048576 ))
  (( mib < 512 )) && mib=512
  printf '%sM\n' "$mib"
}
scope_self() {
  local mode=${TESTS_SCOPE:-auto}
  [[ $mode == 0 || ${TESTS_SCOPED:-} == 1 ]] && return 0
  if [[ $mode != 1 ]]; then
    small_host || return 0
    [[ $(uname -s) == Linux ]] || return 0
    [[ -S /run/user/$UID/systemd/private ]] || return 0
    local controllers=/sys/fs/cgroup/user.slice/user-$UID.slice/user@$UID.service/cgroup.controllers
    grep -qw memory "$controllers" 2>/dev/null || return 0
  fi
  command -v systemd-run >/dev/null 2>&1 || return 0
  local cap
  cap=${TESTS_MEMORY_MAX:-$(scope_cap)} || return 0
  local self=$0
  [[ $self == */* ]] || self=$(command -v "$self") || return 0
  exec systemd-run --user --scope --quiet --unit="tests-$UID-$$" -p MemoryMax="$cap" \
    -- env TESTS_SCOPED=1 "$self" "$@"
}
scope_self "$@"
here=$(cd "$(dirname "$0")" && pwd)
repo=$(dirname "$here")
# A checkout on a Windows drive measures the mount, not the suite: WSL's drvfs crosses the VM boundary per
# file, so `--fast --all` took 62.7 s there against 20.2 s on ext4, and a 1,778-file copy 42.7 s against 0.51.
# Refuse it where every suite and the `tdd` fast run arrive, rather than print a number that means nothing.
windows_mount() {
  local fs
  # GNU stat; macOS has no -c, so it answers non-zero and nothing is refused there.
  fs=$(stat -f -c %T -- "$repo" 2>/dev/null) || return 1
  [[ $fs == v9fs || $fs == drvfs ]] || return 1
  echo "$fs"
}
if fs=$(windows_mount); then
  echo "refused: $repo is on a Windows drive ($fs); a time here is the mount's, not the suite's." >&2
  echo "Run from the checkout on the Linux filesystem: ~/dotfiles (worktrees too)." >&2
  exit 2
fi
. "$repo/lib/host_env.sh"
. "$repo/lib/failure_names.sh"
# Each suite is tests/suites/<name>.sh defining run_<name>; a new file needs no edit here.
suites=(bootstrap iterm2 wezterm wsl windows skills adapters components)
# shellcheck disable=SC1090 # the suite files, by glob
for f in "$here"/suites/*.sh; do . "$f"; done
strict=0 fast=0 all=0 chosen=0 profile=0
usage() {
  echo "usage: tests/run.sh [--strict] [--fast [--all]] [--profile] [--bootstrap | --iterm2 | --wezterm | --wsl" \
    "| --windows | --skills | --adapters | --components]" >&2
  exit 2
}
for arg in "$@"; do
  case $arg in
    --fast) fast=1 ;;
    --all) all=1 ;;
    --strict) strict=1 ;;
    --profile) profile=1 ;;
    --*) n=${arg#--}; [[ -f $here/suites/$n.sh ]] || usage; suites=("$n"); chosen=1 ;;
    *) usage ;;
  esac
done
# One meaning each: the scoped fast run is a whole change's units, so a suite flag or --strict beside it
# names two different runs, and --all on its own asks for nothing.
((all && !fast)) && usage
((fast && (chosen || strict))) && usage
# A scoped fast run is the units, not a suite, so there is no pytest run to profile.
((profile && fast && !all)) && usage
# A bare run is the whole suite, and it is the owner's call: a PR runs only its blast-radius units
# (test-impact), so the edit loop is --fast and a full run needs DT_FULL_SUITE_OK=1. An explicit suite
# target is the scoped run the impact registry makes (--strict --wsl), so it is not guarded. The token is
# read from the environment only, never a repo file, so a branch cannot self-authorize. Every attempt is
# appended to .agent-local/logs/cost-guard.log for post-merge or `dt` to surface; logging never blocks.
token_state() { case ${DT_FULL_SUITE_OK:-} in 1) echo 1 ;; '') echo unset ;; *) echo other ;; esac; }
cost_guard_log() { # cost_guard_log <accepted|refused> <argv...>
  local result=$1 dir=$repo/.agent-local/logs
  shift
  mkdir -p "$dir" 2>/dev/null || return 0
  { printf '%s pid=%s result=%s token=%s argv=' "$(date '+%Y-%m-%dT%H:%M:%S%z')" "$$" "$result" "$(token_state)"
    printf '%q ' "$0" "$@"; echo
  } >>"$dir/cost-guard.log" 2>/dev/null || true
}
if ((!fast && !chosen)); then
  if [[ ${DT_FULL_SUITE_OK:-} == 1 ]]; then
    cost_guard_log accepted "$@"
  else
    cost_guard_log refused "$@"
    echo "refused: a full or --strict suite run needs the owner's token DT_FULL_SUITE_OK=1 in the environment." >&2
    echo "The rule is in AGENTS.md, Tests: a PR runs only its blast-radius units; use tests/run.sh --fast or test-impact run." >&2
    exit 2
  fi
fi
# The scoped fast run, before any suite starts: the units this change reaches, and only those.
if ((fast)) && ((!all)); then
  echo "== the test-impact units this change reaches"
  started=$SECONDS
  if (cd "$repo" && python3 -B lib/tools/impact.py run); then  # link-ok: base package owns the repository tooling
    echo "pass fast $((SECONDS - started))s"
    exit 0
  fi
  echo "fail fast $((SECONDS - started))s"
  exit 1
fi
# Every suite, pytest over all of pyproject's testpaths; every tier unless --fast --all.
# shellcheck disable=SC2034 # read by the suite files
not_e2e=()
workers=auto
# `-n auto` is 16 workers here, and past 8 they only inflate each test's time (skills: 5.1 s at 4 workers, 4.3 s
# at 8, 4.7 s at 16): process starts, not cores, are the limit. xdist reads this for `auto`.
# A small host keeps to one: eight workers used 1.14 GiB of RAM and swap for the bootstrap suite,
# four peaked at 807 MiB, and two hit the 558 MiB cap the agents left; one fits that cap.
if small_host; then
  export PYTEST_XDIST_AUTO_NUM_WORKERS=${PYTEST_XDIST_AUTO_NUM_WORKERS:-1}
else
  export PYTEST_XDIST_AUTO_NUM_WORKERS=${PYTEST_XDIST_AUTO_NUM_WORKERS:-8}
fi
# --profile prints spawn_profile's census after the bootstrap pytest run, in process so one report covers
# the whole run rather than each xdist worker printing its share (skills/tdd/FAST.md, "The model").
((profile)) && workers=1
# --fast skips the e2e and slow tiers, which the suite files read as the pytest -m filter; a plain run keeps both.
no_slow=$fast
((no_slow)) && not_e2e=(-m "not e2e and not slow")
if ((no_slow)); then
  echo "left out: e2e and slow tests (--fast), and the wsl, windows and adapters suites; tests/run.sh without it runs them"
fi
export TESTS_FAST=$no_slow  # the shell-driven suites read this
export TESTS_PROFILE=$profile  # the bootstrap suite adds the spawn census

status=0
passed=0 failed=0 skipped=0
# A failing pytest run prints its summary whole, from the short test summary to the
# end: the push gate reads every FAILED/ERROR id from the log, and a tail cut the first ones off. A run
# with neither (a crash) prints its last <lines>.
pytest_summary() { # pytest_summary <output> <lines>
  local start
  start=$(grep -nE '^=+ short test summary info' <<<"$1" | head -1 | cut -d: -f1)
  if [[ -n $start ]]; then tail -n "+$start" <<<"$1"; else tail -n "$2" <<<"$1"; fi
}
report() { # report <suite> pass|fail|skip [reason]
  local took=$((SECONDS - started))s
  case $2 in
    pass) passed=$((passed + 1)); echo "pass $1 $took" ;;
    fail) failed=$((failed + 1)); echo "fail $1 $took" ;;
    skip)
      skipped=$((skipped + 1)) skip=1; echo "skip $1: $3 $took"
      if [[ $strict -eq 1 && $3 == missing* ]]; then echo "strict: $1 skipped ($3)" >&2; failed=$((failed + 1)); fi ;;
  esac
}
# --fast leaves the wsl and windows suites out on every OS: neither wsl/tests/run.sh nor windows/tests/run.ps1
# has a fast tier, and each alone is past the fast tier's minute (a container pass off Linux, the same work natively).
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
  passed=0 failed=0 skipped=0 status=0 skip=0 started=$SECONDS
  if ! declare -F "run_$s" >/dev/null; then
    echo "fail $s: tests/suites/$s.sh defines no run_$s"
    report "$s" fail
  else
    "run_$s"
    if [[ $skip -eq 0 ]]; then
      if [[ $status -ne 0 ]]; then report "$s" fail; else report "$s" pass; fi
    fi
  fi
  echo "$passed $failed $skipped" >"$results/$s.counts"
}
if small_host; then
  for s in "${suites[@]}"; do
    run_one "$s" >"$results/$s.out" 2>&1 &
    wait
  done
else
  for s in "${suites[@]}"; do
    run_one "$s" >"$results/$s.out" 2>&1 &
  done
  wait
fi
for s in "${suites[@]}"; do
  cat "$results/$s.out"
  read -r p f k <"$results/$s.counts" || { echo "fail $s: the suite ended without a result"; f=1 p=0 k=0; }
  passed=$((passed + p)) failed=$((failed + f)) skipped=$((skipped + k))
done
echo "$passed passed, $failed failed, $skipped skipped"
[[ $failed -eq 0 ]]
