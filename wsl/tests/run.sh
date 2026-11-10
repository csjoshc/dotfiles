#!/usr/bin/env bash
# Offline contracts by default; --acceptance additionally builds against real tools.
# --strict fails (instead of skipping) when node is missing; tests/run.sh --strict passes it.
# --no-shared leaves out the Linux runs of tests other suites own (the Ubuntu checks below, tmux_wsl_test.py
# aside); tests/run.sh passes it on native Linux, where its bootstrap suite runs those files already.
set -euo pipefail
REPO=$(cd "$(dirname "$0")/../.." && pwd)
. "$REPO/tests/host_env.sh"
STRICT=0 SHARED=1 ACCEPTANCE=0
for arg in "$@"; do
  case $arg in
    --strict) STRICT=1 ;;
    --no-shared) SHARED=0 ;;
    --acceptance) ACCEPTANCE=1 ;;
    *) echo 'usage: wsl/tests/run.sh [--strict] [--no-shared] [--acceptance]' >&2; exit 2 ;;
  esac
done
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
shopt -s globstar nullglob
for script in "$REPO"/*.sh "$REPO"/lib/*.sh "$REPO"/wsl/*.sh "$REPO"/linux/lib/*.sh "$REPO"/wsl/lib/*.sh "$REPO"/wsl/tests/*.sh "$REPO"/iterm2/**/*.sh; do
  bash -n "$script" || { echo "syntax error: $script" >&2; exit 1; }
done
cd "$REPO"
# Every check runs even after one fails, so one run reports all of them.
failed=0 budget=0
# pytest exits 7 when tests passed but some ran over budget (conftest.py BUDGET_ONLY); that alone exits 7 here.
pytest_check() { local rc=0; "$@" || rc=$?; case $rc in 0) ;; 7) budget=1 ;; *) failed=1 ;; esac; }
# Root conftest isolates fixtures from the caller's Git config and hooks.
WSL_TEST_STRICT=$STRICT pytest_check uv run -q -- python -B -m pytest -q -p no:cacheprovider -n auto --maxprocesses 8 wsl/tests/test_*.py
# The wezterm suite owns this one, and that suite never runs on Linux, so it stays under --no-shared.
python3 -B -I wezterm/tests/tmux_wsl_test.py || failed=1
if ((SHARED)); then
  # Ubuntu-only checks: Ubuntu's tmux is older than the Mac's, WSL sources utils/lib/common.sh
  # (bash 5, GNU readlink), and git-tidy reads /proc on Linux.
  python3 -B -I tests/terminal/tmux_conf_test.py || failed=1
  uv run -q -- python -B tests/dt/dt_platform_test.py -v || failed=1
  pytest_check uv run -q -- python -B -m pytest -q -p no:cacheprovider \
    tests/bootstrap/commit_msg_guard_test.py tests/bootstrap/link_helpers_test.py tests/git
  python3 -B -I tests/bootstrap/notes_store_test.py || failed=1
fi
((failed == 0)) || exit 1
((ACCEPTANCE)) || exit $((budget ? 7 : 0))

# shellcheck disable=SC2034  # read by wsl/lib/packages.sh
DRY=0
. "$REPO/wsl/lib/packages.sh"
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
tmux -S "$scratch/tmux.sock" -f "$REPO/wsl/tmux.conf" new-session -d -s acceptance 'sleep 300'
[[ $(tmux -S "$scratch/tmux.sock" display-message -p '#{session_name}') == acceptance ]]
echo 'LIVE ACCEPTANCE PASSED: compiler and tmux'
exit $((budget ? 7 : 0))
