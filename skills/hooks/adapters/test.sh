#!/usr/bin/env bash
# Runs the OMP and OpenCode adapter tests (<host>/*.test.ts) on the runtime each host loads them with:
# `BUN_BE_BUN=1 <host> test`, or `bun test` when the host is a Bun script, from skills/ (the paths
# the files' headers name).
# Usage: skills/hooks/adapters/test.sh [file...]; no file runs every tracked one.
# Exit 0 all ran and passed, 1 a test failed, 2 a file no host runs, 3 a host binary is missing (the rest passed):
# each skip prints `skip <file>: missing: <host>`, which tests/run.sh reports and --strict fails.
set -u
skills=$(cd "$(dirname "$0")/../.." && pwd)
cd "$skills" || exit 1
if (($# == 0)); then
  # Tracked files only, like the skills suite: packs link their own skills in.
  files=()
  while IFS= read -r f; do files+=("$f"); done < <(git ls-files 'hooks/adapters/omp/*.test.ts' 'hooks/adapters/opencode/*.test.ts')
else
  files=()
  for f in "$@"; do files+=("${f#skills/}"); done
fi
rc=0
for f in ${files[@]+"${files[@]}"}; do
  case $f in
    hooks/adapters/omp/*.test.ts) host=omp ;;
    hooks/adapters/opencode/*.test.ts) host=opencode ;;
    *) echo "no host runs skills/$f" >&2; exit 2 ;;
  esac
  if ! command -v "$host" >/dev/null; then
    echo "skip skills/$f: missing: $host"
    ((rc == 0)) && rc=3
    continue
  fi
  # BUN_BE_BUN re-enters a compiled host as bun, but a host installed as a Bun script
  # (`#!...bun`, npm's omp) runs no bun CLI of its own: its tests go to the bun that runs it.
  IFS= read -r first < "$(command -v "$host")" || true
  case $first in '#!'*bun*)
    echo "== skills/$f (bun test)"
    bun test "$f" || rc=1 ;;
  *)
    echo "== skills/$f ($host test)"
    BUN_BE_BUN=1 "$host" test "$f" || rc=1 ;;
  esac
done
exit "$rc"
