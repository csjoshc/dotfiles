#!/usr/bin/env bash
# Offline contracts by default; --acceptance additionally builds against real tools.
set -euo pipefail
REPO=$(cd "$(dirname "$0")/../.." && pwd)
case ${1:-} in
  '') ;;
  --acceptance) ;;
  *) echo 'usage: wsl/tests/run.sh [--acceptance]' >&2; exit 2 ;;
esac
(( $# <= 1 )) || { echo 'too many arguments' >&2; exit 2; }
# The suite drives procfs, Linux tty ioctls and /etc/os-release; elsewhere it hangs instead of failing.
[[ $(uname -s) == Linux ]] || { echo 'wsl/tests/run.sh: Linux only' >&2; exit 2; }
for command in python3 git jq zsh tmux; do
  command -v "$command" >/dev/null || { echo "test prerequisite missing: $command" >&2; exit 1; }
done
# Optional: tests that need these skip with a named reason instead of failing.
for command in node fzf zoxide chafa; do
  command -v "$command" >/dev/null || echo "optional test prerequisite missing: $command (dependent tests skip)" >&2
done
# Deterministic syntax gate: every shell script parses before any test runs.
shopt -s globstar nullglob
for script in "$REPO"/*.sh "$REPO"/lib/*.sh "$REPO"/wsl/*.sh "$REPO"/wsl/lib/*.sh "$REPO"/wsl/tests/*.sh "$REPO"/iterm2/**/*.sh; do
  bash -n "$script" || { echo "syntax error: $script" >&2; exit 1; }
done
python3 -m unittest discover -s "$REPO/wsl/tests" -p 'test_*.py' -v
[[ ${1:-} == --acceptance ]] || exit 0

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
