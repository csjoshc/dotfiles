#!/usr/bin/env bash
# Offline contracts by default; --acceptance additionally builds against real tools.
# --strict fails (instead of skipping) when node is missing; tests/run.sh --strict passes it.
# One test file (wsl/tests/test_appearance.py), or --syntax for the shell syntax gate, runs that check alone, and
# --list prints the files. test-impact.toml makes each a unit inside the `wsl` unit: started in that unit's
# clone with no file, this script hands over to `test-impact run --inside wsl`, which runs only the checks
# whose inputs changed. The linux layer tests live in linux/tests (their own runner, run below on a bare run
# and as inside units of this same container, through their own runner); the tests of other folders that
# also run here are direct units in test-impact.toml, so this runner names no test file outside wsl/ but
# the wezterm-owned overlay.
set -euo pipefail
REPO=$(cd "$(dirname "$0")/../.." && pwd)
. "$REPO/lib/host_env.sh"
. "$REPO/lib/failure_names.sh"
STRICT=0 ACCEPTANCE=0 ONLY=""
for arg in "$@"; do
  case $arg in
    --strict) STRICT=1 ;;
    --acceptance) ACCEPTANCE=1 ;;
    --syntax|--list) ONLY=$arg ;;
    -*) echo 'usage: wsl/tests/run.sh [--strict] [--acceptance] [--syntax | --list | <test file>]' >&2; exit 2 ;;
    *) ONLY=$arg ;;
  esac
done
cd "$REPO"
shopt -s nullglob  # globstar only in the gate: --list also runs on the Mac, whose bash 3.2 has none
# The suite's test files, by how each runs. tests/repo/runner_test.py holds test-impact.toml to --list.
own=(wsl/tests/test_*.py)
# The wezterm suite owns this one, and that suite never runs on Linux, so this suite runs it here.
overlay=wezterm/tests/tmux_wsl_test.py  # link-ok: the wezterm suite owns the overlay test; this suite only runs it on Linux
if [[ $ONLY == --list ]]; then
  printf '%s\n' "${own[@]}" "$overlay"
  exit 0
fi
# The suite drives procfs, Linux tty ioctls and /etc/os-release; elsewhere it hangs instead of failing.
[[ $(uname -s) == Linux ]] || { echo 'wsl/tests/run.sh: Linux only' >&2; exit 2; }
for command in uv python3 git jq zsh tmux; do
  command -v "$command" >/dev/null || { echo "test prerequisite missing: $command" >&2; exit 1; }
done
# Optional: tests that need these skip with a named reason instead of failing.
for command in node fzf zoxide chafa; do
  if [[ $command == node && $STRICT == 1 ]]; then
    command -v node >/dev/null || { echo 'test prerequisite missing under --strict: node' >&2; exit 1; }
    continue
  fi
  command -v "$command" >/dev/null || echo "optional test prerequisite missing: $command (dependent tests skip)" >&2
done
# Deterministic syntax gate: every shell script parses before any test runs.
syntax() {
  local script
  shopt -s globstar
  for script in "$REPO"/*.sh "$REPO"/utils/lib/*.sh "$REPO"/lib/shell/*.sh "$REPO"/herdr/*.sh "$REPO"/lib/platform/*.sh "$REPO"/linux/wsl/*.sh "$REPO"/wsl/*.sh "$REPO"/wsl/tests/*.sh "$REPO"/linux/tests/*.sh "$REPO"/iterm2/**/*.sh; do  # link-ok: base package owns the shared shell library
    bash -n "$script" || { echo "syntax error: $script" >&2; return 1; }
  done
}
# Root conftest isolates fixtures from the caller's Git config and hooks.
pytest() { uv run -q -- python -B -m pytest -q -p no:cacheprovider "$@"; }
if [[ -n $ONLY ]]; then
  [[ $ONLY == --syntax ]] && { syntax; exit; }
  case " ${own[*]} " in *" $ONLY "*) WSL_TEST_STRICT=$STRICT pytest -p no:xdist "$ONLY"; exit ;; esac
  case " $overlay " in *" $ONLY "*) python3 -B -I "$ONLY"; exit ;; esac
  echo "wsl/tests/run.sh: no check runs $ONLY" >&2
  exit 2
fi
if [[ -n ${TEST_IMPACT_READS-} && $REPO -ef ${TEST_IMPACT_ROOT-} ]]; then
  exec python3 -B lib/tools/impact.py run --inside wsl  # link-ok: base package owns the repository tooling
fi
syntax || exit 1
cd "$REPO"
# Every check runs even after one fails, so one run reports all of them.
failed=0
WSL_TEST_STRICT=$STRICT pytest -n auto --maxprocesses 8 "${own[@]}" || failed=1
# The linux layer tests moved to linux/tests: their runner, so a bare run still covers them (the
# hand-over above runs them as inside units of this container instead).
flag=(); ((STRICT)) && flag=(--strict)
"$REPO/linux/tests/run.sh" ${flag[@]+"${flag[@]}"} || failed=1
named "$overlay" python3 -B -I "$overlay" || failed=1
((failed == 0)) || exit 1
((ACCEPTANCE)) || exit 0

# shellcheck disable=SC2034  # read by linux/wsl/packages.sh
DRY=0
. "$REPO/linux/wsl/packages.sh"
wsl_status_packages
scratch=$(mktemp -d)
cleanup() {
  tmux -S "$scratch/tmux.sock" kill-server 2>/dev/null || true
  rm -rf -- "$scratch"
}
trap cleanup EXIT
printf '#include <stdio.h>\nint main(void) { puts("compiler-ready"); return 0; }\n' > "$scratch/check.c"
cc "$scratch/check.c" -o "$scratch/check"
[[ $("$scratch/check") == compiler-ready ]]
tmux -S "$scratch/tmux.sock" -f "$REPO/lib/tmux/base.conf" new-session -d -s acceptance 'sleep 300'
[[ $(tmux -S "$scratch/tmux.sock" display-message -p '#{session_name}') == acceptance ]]
echo 'LIVE ACCEPTANCE PASSED: compiler and tmux'
exit 0
