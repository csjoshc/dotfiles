#!/usr/bin/env bash
# Entry point for every test in this repo. Six suites, in order:
#   bootstrap  one pytest run (pyproject testpaths) alongside the *_test.sh files here: bootstrap.sh,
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
# out the e2e tier (`-m "not e2e"` on both pytest runs, and the e2e *_test.sh suites) and prints one
# `changed: left out e2e: ` line naming what it left out. A plain run and CI run every tier.
# The edit loop is `uv run pytest -q -p no:xdist -m pure <dir>`.
# Each suite ends with one line: `pass <suite>`, `fail <suite>` or `skip <suite>: <why>`, then its
# wall time in whole seconds (`pass bootstrap 312s`). A skip is `unsupported` (this OS cannot run
# it) or `missing: <prerequisite>`; --strict fails on `missing` so CI cannot go green by not
# running. Each *_test.sh also runs alone.
# Installed-agent tests (wsl/tests/*_live.py) are not part of this run; tests/live.sh runs them
# per module, gated on the agent binaries rather than the OS.
set -u
here=$(cd "$(dirname "$0")" && pwd)
repo=$(dirname "$here")
suites=(bootstrap iterm2 warp wezterm wsl skills)
strict=0 changed="" picked=0
usage() { echo "usage: tests/run.sh [--strict] [--changed[=REF] | --bootstrap | --iterm2 | --warp | --wezterm | --wsl | --skills]" >&2; exit 2; }
for arg in "$@"; do
  case $arg in
    --strict) strict=1 ;;
    --changed) changed=origin/main ;;
    --changed=*) changed=${arg#--changed=}; [[ -n $changed ]] || usage ;;
    --bootstrap) suites=(bootstrap) picked=1 ;;
    --iterm2) suites=(iterm2) picked=1 ;;
    --warp) suites=(warp) picked=1 ;;
    --wezterm) suites=(wezterm) picked=1 ;;
    --wsl) suites=(wsl) picked=1 ;;
    --skills) suites=(skills) picked=1 ;;
    *) usage ;;
  esac
done
[[ -n $changed && $picked == 1 ]] && usage
# Without --changed: every suite, pytest over all of pyproject's testpaths, every *_test.sh and every tier.
pytest_paths=() shell=("$here"/*_test.sh) not_e2e=()
if [[ -n $changed ]]; then
  plan=$(python3 -B "$here/scope.py" --base "$changed") || exit 2
  read -r -a suites <<<"$(sed -n 's/^suites: //p' <<<"$plan")"
  read -r -a pytest_paths <<<"$(sed -n 's/^pytest: //p' <<<"$plan")"
  read -r -a shell <<<"$(sed -n 's/^shell: //p' <<<"$plan")"
  read -r -a shell_e2e <<<"$(sed -n 's/^shell e2e: //p' <<<"$plan")"
  if [[ ${#suites[@]} -eq 0 ]]; then
    echo "changed: nothing differs from $changed; nothing to run"
    exit 0
  fi
  shell=(${shell[@]+"${shell[@]/#/$here/}"})
  not_e2e=(-m "not e2e")
  runs=""
  ((${#pytest_paths[@]})) && runs=bootstrap
  [[ " ${suites[*]} " == *" skills "* ]] && runs+="${runs:+, }skills"
  left=${runs:+tests marked e2e ($runs)}
  for f in ${shell_e2e[@]+"${shell_e2e[@]}"}; do left+="${left:+, }$f"; done
  [[ -z $left ]] || echo "changed: left out e2e: $left"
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

run_bootstrap() {
  local out f
  # Half this suite is pytest; running only the shell half would pass by not running.
  if ! command -v uv >/dev/null; then
    report bootstrap skip "missing: uv (Brewfile)"
    return
  fi
  # Every tests/*_test.sh runs at once, alongside pytest: each makes its own mktemp HOME and dirs and
  # writes nothing into this checkout. Output is buffered per file and printed below in name order.
  # A file ported to pytest drops out with no edit here; the last port deletes these lines.
  # --changed runs only the unmarked ones, and only when the bootstrap group covers the change.
  if ((${#shell[@]})); then
    shell_out=$(mktemp -d)
    # A script starts & jobs with SIGINT ignored, so Ctrl-C alone would leave them running. set -m
    # gives each job its own process group, so the kill also stops the command a suite is in.
    stop_shell() { local p; for p in $(jobs -p); do kill -- -"$p" 2>/dev/null; done; rm -rf "$shell_out"; }
    trap stop_shell EXIT
    set -m
    for f in "${shell[@]}"; do "$f" >"$shell_out/${f##*/}" 2>&1 & done
    set +m
  fi
  echo "== dt lint"
  # DT_REPO unset: lint this repo, not a fixture.
  env -u DT_REPO -u DT_MANIFEST python3 -B "$repo/tools/dt.py" lint || status=1

  echo "== Python tests (pytest, pyproject testpaths)"
  # pyproject.toml's testpaths finds every file, so a new one needs no edit here. A file another
  # suite runs by name is ignored, one per line, or it runs twice.
  local ignore=(
    --ignore=tests/terminal_bindings_test.py # wezterm suite
  )
  if [[ -n $changed && ${#pytest_paths[@]} -eq 0 ]]; then
    echo "no pytest group covers this change"
  elif out=$(cd "$repo" && uv run -q -- python -B -m pytest -q -n auto ${not_e2e[@]+"${not_e2e[@]}"} \
               "${ignore[@]}" ${pytest_paths[@]+"${pytest_paths[@]}"} 2>&1)
  then echo "$out" | tail -1
  else status=1; echo "$out" | tail -25
  fi
  ((${#shell[@]})) || return 0
  wait
  for f in "${shell[@]}"; do suite "${f##*/}" cat "$shell_out/${f##*/}"; done
}

run_iterm2() {
  local out
  echo "== iTerm2 mapping"
  out=$(python3 -B -I "$repo/iterm2/tests/logic_test.py" 2>&1) || status=1
  echo "$out" | tail -6
  echo "== iTerm2 daemon (fake API)"
  out=$(python3 -B -I "$repo/iterm2/tests/daemon_test.py" 2>&1) || status=1
  echo "$out" | tail -6
  # notify.sh detects the hosting terminal; a WezTerm-launched run must not look like WezTerm.
  suite "iTerm2 notify dual-mode" env -u WEZTERM_PANE "$repo/iterm2/tests/notify_test.sh"
  suite "iTerm2 installer" "$repo/iterm2/tests/install_test.sh"
}

run_warp() {
  local out
  echo "== Warp merge rules"
  out=$(python3 -B -I "$repo/warp/tests/config_test.py" 2>&1) || status=1
  echo "$out" | tail -3
  suite "Warp installer" "$repo/warp/tests/install_test.sh"
  suite "Warp notify" "$repo/warp/tests/notify_test.sh"
}

# A run_* function either reports its own skip and returns, or lets its tests set `status`.
run_wezterm() {
  if [[ ! -x ${WEZTERM_BIN:-/Applications/WezTerm.app/Contents/MacOS/wezterm} ]]; then
    report wezterm skip "missing: WezTerm.app (./bootstrap.sh --wezterm)"
    return
  fi
  echo "== terminal binding reference"
  python3 -B -I "$repo/tests/terminal_bindings_test.py" || status=1
  "$repo/wezterm/tests/run.sh" || status=1
}

run_wsl() {
  if [[ $(uname -s) != Linux ]]; then
    report wsl skip "unsupported (Linux only; run wsl/tests/run.sh in Ubuntu)"
    return
  fi
  local flag=(); [[ $strict -eq 1 ]] && flag=(--strict)
  "$repo/wsl/tests/run.sh" "${flag[@]}" || status=1
}

run_skills() {
  if ! command -v uv >/dev/null; then
    report skills skip "missing: uv (Brewfile)"
    return
  fi
  local out tests
  # Tracked files only: packs link their own skills into skills/, and those are not ours to run.
  tests=$(git -C "$repo" ls-files 'skills/**/test_*.py')
  # importlib mode: two test files share the basename test_merge_gate.py. xdist is safe because the
  # root conftest.py gives each worker a HOME and git config of its own.
  # shellcheck disable=SC2086 # one path per word; tracked paths have no spaces
  out=$(cd "$repo" && uv run -q -- python -B -m pytest -q -p no:cacheprovider -n auto ${not_e2e[@]+"${not_e2e[@]}"} \
    --import-mode=importlib $tests 2>&1) || status=1
  echo "$out" | tail -3
}

for s in "${suites[@]}"; do
  status=0 skip=0 started=$SECONDS
  "run_$s"
  [[ $skip -eq 1 ]] && continue
  if [[ $status -eq 0 ]]; then report "$s" pass; else report "$s" fail; fi
done
echo "$passed passed, $failed failed, $skipped skipped"
[[ $failed -eq 0 ]]
