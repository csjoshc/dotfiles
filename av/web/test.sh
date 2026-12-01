#!/usr/bin/env bash
# Run the board client's pure units: vitest from the runtime `dt up av-runtime` installs, on the test files named.
#   av/web/test.sh <file>... [vitest options]
# A unit imports no package and takes describe, it and expect as globals, so a checkout or a clone of one needs
# no node_modules. test-impact runs them all at once through tests/av/web_units_test.py, not this way.
set -euo pipefail
unset CDPATH # an exported CDPATH makes cd print the directory, into the paths resolved below

[[ $# -gt 0 ]] || { echo "usage: av/web/test.sh <file>... [vitest options]" >&2; exit 2; }
runtime="$HOME/.local/share/av/web"
vitest="$runtime/node_modules/.bin/vitest"
if [[ ! -x "$vitest" ]]; then
  echo "av/web/test.sh: no vitest in $runtime: run dt up av-runtime" >&2
  exit 1
fi

# vitest takes a file by its physical path, and a relative one would be read against the root below.
# The first option ends the file list; its values belong to vitest even when they name files.
args=()
while [[ $# -gt 0 && $1 != -* ]]; do
  [[ -f $1 ]] || { echo "av/web/test.sh: no such test file: $1" >&2; exit 2; }
  args+=("$(cd "$(dirname "$1")" && pwd -P)/$(basename "$1")")
  shift
done
[[ ${#args[@]} -gt 0 ]] || { echo "usage: av/web/test.sh <file>... [vitest options]" >&2; exit 2; }

# The root is src because vitest loads a config found in its root, and av/web's imports packages a clone does
# not have. No cache: vitest keeps both kinds in a node_modules it makes in av/web, and a cached module answers
# a read that test-impact then never sees.
exec "$vitest" run --globals --no-cache --no-fsModuleCache --root "$(cd "$(dirname "$0")" && pwd -P)/src" "${args[@]}" "$@"
