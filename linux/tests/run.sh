#!/usr/bin/env bash
# The linux layer tests: the Ubuntu installs and layers under linux/ (native, wsl), moved out of
# wsl/tests. The shared layers live in lib/platform. They run natively on Linux, and off Linux in the
# Ubuntu container (tests/container/run.sh linux/tests/run.sh ...), which is also where test-impact
# runs them: test-impact.toml makes each file a unit inside the `wsl` container unit, whose run
# hands over to `test-impact run --inside wsl`.
# One test file, or --list for the files, runs that check alone. --strict is accepted for that unit's
# uniform run string; the prerequisites below fail either way.
set -euo pipefail
REPO=$(cd "$(dirname "$0")/../.." && pwd)
ONLY=""
for arg in "$@"; do
  case $arg in
    --strict) ;;
    --list) ONLY=$arg ;;
    -*) echo 'usage: linux/tests/run.sh [--strict] [--list | <test file>]' >&2; exit 2 ;;
    *) ONLY=$arg ;;
  esac
done
cd "$REPO"
shopt -s nullglob
own=(linux/tests/test_*.py)
if [[ $ONLY == --list ]]; then
  printf '%s\n' "${own[@]}"
  exit 0
fi
# The suites drive Linux shell behaviour, tmux and /proc-adjacent tools; elsewhere they hang or lie.
[[ $(uname -s) == Linux ]] || { echo 'linux/tests/run.sh: Linux only (off Linux: tests/container/run.sh linux/tests/run.sh ...)' >&2; exit 2; }
for command in uv python3 git jq zsh tmux; do
  command -v "$command" >/dev/null || { echo "test prerequisite missing: $command" >&2; exit 1; }
done
pytest() { uv run -q -- python -B -m pytest -q -p no:xdist "$@"; }
if [[ -n $ONLY ]]; then
  case " ${own[*]} " in *" $ONLY "*) pytest "$ONLY"; exit ;; esac
  echo "linux/tests/run.sh: no check runs $ONLY" >&2
  exit 2
fi
# The +alternate form: bash 3.2 under set -u rejects an empty array (a fixture repo with no files).
uv run -q -- python -B -m pytest -q -p no:cacheprovider -n auto --maxprocesses 8 ${own[@]+"${own[@]}"}
