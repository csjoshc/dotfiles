#!/usr/bin/env bash
# Runs the installed-agent tests (`*_live.py`) one module at a time and reports each as `pass`,
# `fail` or `skip <module>: missing: <tool>` in the tests/run.sh format. Ordinary discovery never
# picks these up; they drive a real claude/codex/devin/omp/opencode binary in a private HOME. A
# module is gated on the tools it names, not on the OS, so the same command tells you on macOS and
# Linux what ran and what could not. A module whose first lines carry `# live: linux-only (reason)`
# also skips off Linux, and so does one that exits 0 with no test run or every test skipped: it
# tested nothing. --strict fails on a skip.
# Default dirs are wsl/tests (the installed agents) and linux/tests (the git-hook acceptance).
# Usage: tests/live.sh [--strict] [dir ...]
set -u
strict=0 dirs=()
for arg in "$@"; do
  case $arg in
    --strict) strict=1 ;;
    -*) echo "usage: tests/live.sh [--strict] [dir ...]" >&2; exit 2 ;;
    *) dirs+=("$arg") ;;
  esac
done
root=$(cd "$(dirname "$0")/.." && pwd)
(( ${#dirs[@]} )) || dirs=("$root/wsl/tests" "$root/linux/tests")
tools=(claude codex devin omp opencode treehouse tmux agent-browser)

# The tools a module needs: its name prefix, plus any tool named as a string literal in it or in
# a sibling module it imports (the live tests share pty and tmux helpers through plain imports).
needs() { # needs <module file>
  python3 - "$1" "${tools[@]}" <<'PY'
import pathlib, re, sys
root, tools = pathlib.Path(sys.argv[1]), sys.argv[2:]
seen, queue, text = set(), [root], ''
while queue:
    path = queue.pop()
    if path in seen or not path.exists():
        continue
    seen.add(path)
    source = path.read_text()
    text += source
    for name in re.findall(r'^(?:import|from)\s+(\w+)', source, re.M):
        queue.append(path.parent / f'{name}.py')
for tool in tools:
    if root.stem.startswith(tool + '_') or f"'{tool}'" in text:
        print(tool)
PY
}

# Why a module that exited 0 tested nothing, from its unittest -v log: no test ran, or every test
# skipped (a live test skips in setUp when it finds no login or adapter). Empty when a test ran.
untested() { # untested <log>
  local line ran=0 skips=0 reason=
  local ran_re='^Ran ([0-9]+) tests? in '
  local ok_re='^OK \(skipped=([0-9]+)'
  local skip_re="skipped ['\"](.*)['\"]\$"
  while IFS= read -r line; do
    if [[ $line =~ $ran_re ]]; then ran=${BASH_REMATCH[1]}
    elif [[ $line =~ $ok_re ]]; then skips=${BASH_REMATCH[1]}
    elif [[ -z $reason && $line =~ $skip_re ]]; then reason=${BASH_REMATCH[1]}
    fi
  done <"$1"
  if (( ran == 0 )); then echo "no test ran"
  elif (( skips == ran )); then echo "all $ran tests skipped: $reason"
  fi
}

logs=$(mktemp -d "${TMPDIR:-/tmp}/bootstrap-live.XXXXXX")
passed=0 failed=0 skipped=0 files=()
for dir in "${dirs[@]}"; do
  shopt -s nullglob
  files+=("$dir"/*_live.py)
  shopt -u nullglob
done
dirs_named=${dirs[*]}
skip() { # skip <module> <reason>
  skipped=$((skipped + 1))
  echo "skip $1: $2"
  [[ $strict -eq 1 ]] && failed=$((failed + 1))
}
for file in ${files[@]+"${files[@]}"}; do
  dir=$(dirname "$file")
  module=$(basename "$file" .py)
  missing=()
  for tool in $(needs "$file"); do command -v "$tool" >/dev/null || missing+=("$tool"); done
  platform=$(sed -n 's/^# live: linux-only *//p' "$file" | head -1)
  if [[ -n $platform && ${LIVE_OS:-$(uname)} != Linux ]]; then
    skip "$module" "linux-only $platform"
    continue
  fi
  if [[ ${#missing[@]} -gt 0 ]]; then
    skip "$module" "missing: ${missing[*]}"
    continue
  fi
  if (cd "$dir" && python3 -B -m unittest -v "$module" >"$logs/$module.log" 2>&1); then
    why=$(untested "$logs/$module.log")
    if [[ -n $why ]]; then
      skip "$module" "$why"
    else
      passed=$((passed + 1)); echo "pass $module"
    fi
  else
    failed=$((failed + 1)); echo "fail $module (log: $logs/$module.log)"
  fi
done
if (( passed + failed + skipped == 0 )); then
  echo "No live test modules found in $dirs_named" >&2
  exit 1
fi
echo "$passed passed, $failed failed, $skipped skipped"
[[ $failed -eq 0 ]]
