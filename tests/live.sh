#!/usr/bin/env bash
# Runs the installed-agent tests (`*_live.py`, by default wsl/tests) one module at a time and
# reports each as `pass`, `fail` or `skip <module>: missing: <tool>` in the tests/run.sh format.
# Ordinary discovery never picks these up; they drive a real claude/codex/devin/omp/opencode binary
# in a private HOME. A module is gated on the tools it names, not on the OS, so the same
# command tells you on macOS and Linux what ran and what could not. A module whose first lines
# carry `# live: linux-only (reason)` also skips off Linux. --strict fails on a skip.
# Usage: tests/live.sh [--strict] [dir]
set -u
strict=0 dir=
for arg in "$@"; do
  case $arg in
    --strict) strict=1 ;;
    -*) echo "usage: tests/live.sh [--strict] [dir]" >&2; exit 2 ;;
    *) dir=$arg ;;
  esac
done
dir=${dir:-$(cd "$(dirname "$0")/.." && pwd)/wsl/tests}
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

logs=$(mktemp -d "${TMPDIR:-/tmp}/bootstrap-live.XXXXXX")
passed=0 failed=0 skipped=0
for file in "$dir"/*_live.py; do
  [[ -e $file ]] || break
  module=$(basename "$file" .py)
  missing=()
  for tool in $(needs "$file"); do command -v "$tool" >/dev/null || missing+=("$tool"); done
  platform=$(sed -n 's/^# live: linux-only *//p' "$file" | head -1)
  if [[ -n $platform && ${LIVE_OS:-$(uname)} != Linux ]]; then
    skipped=$((skipped + 1))
    echo "skip $module: linux-only $platform"
    [[ $strict -eq 1 ]] && failed=$((failed + 1))
    continue
  fi
  if [[ ${#missing[@]} -gt 0 ]]; then
    skipped=$((skipped + 1))
    echo "skip $module: missing: ${missing[*]}"
    [[ $strict -eq 1 ]] && failed=$((failed + 1))
    continue
  fi
  if (cd "$dir" && python3 -B -m unittest "$module" >"$logs/$module.log" 2>&1); then
    passed=$((passed + 1)); echo "pass $module"
  else
    failed=$((failed + 1)); echo "fail $module (log: $logs/$module.log)"
  fi
done
if (( passed + failed + skipped == 0 )); then
  echo "No live test modules found in $dir" >&2
  exit 1
fi
echo "$passed passed, $failed failed, $skipped skipped"
[[ $failed -eq 0 ]]
