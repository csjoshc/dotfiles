#!/usr/bin/env bash
# shellcheck disable=SC2034 # suite files under tests/suites read and set the shared variables
# Entry point for every test in this repo. Six suites, in order:
#   bootstrap  dt lint, then one pytest run (pyproject testpaths): bootstrap.sh,
#              lib/, harness/ and the shared config, against throwaway homes. No terminal emulator
#              involved; they need bash, git, python3, jq and uv (skipped as missing without uv).
#   iterm2     iterm2/tests: Dynamic Profile, daemon against a fake API, notify dual-mode, installer.
#   warp       warp/tests: the settings/keybindings merge, the installer and notify.sh's Warp
#              branch, against a throwaway home. Needs no Warp app.
#   wezterm    wezterm/tests/run.sh: the Lua config, notify.sh in a private mux, the OMP and opencode
#              checks. Needs the WezTerm app; skipped with a note when it is not installed.
#   wsl        wsl/tests/run.sh: the Ubuntu runtime (zshrc, tmux macros, agent hooks, packages).
#   skills     every tracked skills/**/test_*.py (merge gate, skillsmith, sync, tdd, reviews) via uv,
#              under xdist, in test repos that read no caller git config (the root conftest.py).
# windows/tests needs PowerShell and runs from Windows by hand.
# Usage: tests/run.sh [--strict] [--changed[=REF] | --bootstrap | --iterm2 | --warp | --wezterm | --wsl | --skills]
# --changed runs only what tests/suites.toml maps the change to: the paths that differ from the
# merge-base with REF (default origin/main), working tree and untracked files included. tests/scope.py
# prints why each path runs what it runs; a path the map does not know runs everything. It also leaves
# out the e2e tier (`-m "not e2e"` on both pytest runs) and prints one
# `changed: left out e2e: ` line naming what it left out. A plain run and CI run every tier.
# Under --changed the pytest run takes the test files or dirs scope's `pytest:` line names, the skills
# run the files its `skills:` line names (`all`: every tracked one), and both run changed_workers
# xdist workers instead of auto. The edit loop is `uv run pytest -q -p no:xdist <file>`.
# Each suite ends with one line: `pass <suite>`, `fail <suite>` or `skip <suite>: <why>`, then its
# wall time in whole seconds (`pass bootstrap 312s`). A skip is `unsupported` (this OS cannot run
# it) or `missing: <prerequisite>`; --strict fails on `missing` so CI cannot go green by not
# running.
# Installed-agent tests (wsl/tests/*_live.py) are not part of this run; tests/live.sh runs them
# per module, gated on the agent binaries rather than the OS.
set -u
here=$(cd "$(dirname "$0")" && pwd)
repo=$(dirname "$here")
# Each suite is tests/suites/<name>.sh defining run_<name>; a new file needs no edit here.
suites=(bootstrap iterm2 warp wezterm wsl skills)
# shellcheck disable=SC1090 # the suite files, by glob
for f in "$here"/suites/*.sh; do . "$f"; done
strict=0 changed="" picked=0
usage() { echo "usage: tests/run.sh [--strict] [--changed[=REF] | --bootstrap | --iterm2 | --warp | --wezterm | --wsl | --skills]" >&2; exit 2; }
for arg in "$@"; do
  case $arg in
    --strict) strict=1; [[ -n ${CI:-} ]] || export TEST_BUDGETS=enforce ;;  # local runs fail a test over budget
    --changed) changed=origin/main ;;
    --changed=*) changed=${arg#--changed=}; [[ -n $changed ]] || usage ;;
    --*) n=${arg#--}; [[ -f $here/suites/$n.sh ]] || usage; suites=("$n") picked=1 ;;
    *) usage ;;
  esac
done
[[ -n $changed && $picked == 1 ]] && usage
# Without --changed: every suite, pytest over all of pyproject's testpaths and every tier.
# shellcheck disable=SC2034 # read by the suite files
pytest_paths=() not_e2e=()
skills_tests=all workers=auto
# A --changed selection is mostly small, and auto starts a worker per core; 4 is not yet measured
# against 8 and auto.
changed_workers=4
if [[ -n $changed ]]; then
  plan=$(python3 -B "$here/scope.py" --base "$changed") || exit 2
  read -r -a suites <<<"$(sed -n 's/^suites: //p' <<<"$plan")"
  read -r -a pytest_paths <<<"$(sed -n 's/^pytest: //p' <<<"$plan")"
  skills_tests=$(sed -n 's/^skills: //p' <<<"$plan") workers=$changed_workers
  if [[ ${#suites[@]} -eq 0 ]]; then
    echo "changed: nothing differs from $changed; nothing to run"
    exit 0
  fi
  not_e2e=(-m "not e2e")
  runs=""
  ((${#pytest_paths[@]})) && runs=bootstrap
  [[ " ${suites[*]} " == *" skills "* ]] && runs+="${runs:+, }skills"
  [[ -z $runs ]] || echo "changed: left out e2e: tests marked e2e ($runs)"
fi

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

# A run_* function either reports its own skip and returns, or lets its tests set `status`.
for s in "${suites[@]}"; do
  status=0 skip=0 started=$SECONDS
  "run_$s"
  [[ $skip -eq 1 ]] && continue
  if [[ $status -eq 0 ]]; then report "$s" pass; else report "$s" fail; fi
done
echo "$passed passed, $failed failed, $skipped skipped"
[[ $failed -eq 0 ]]
