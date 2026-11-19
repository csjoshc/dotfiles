#!/usr/bin/env bash
# Run the board client's pure units: vitest from the runtime `dt up av-runtime` installs, on the test files named.
#   av/web/test.sh <file>...
# A unit imports no package and takes describe, it and expect as globals, so a checkout or a clone of one needs
# no node_modules; test-impact runs each av/web/src/**/*.test.js this way (test-impact.toml).
set -euo pipefail
unset CDPATH # an exported CDPATH makes cd print the directory, into the paths resolved below

[[ $# -gt 0 ]] || { echo "usage: av/web/test.sh <file>..." >&2; exit 2; }
runtime="$HOME/.local/share/av/web"
vitest="$runtime/node_modules/.bin/vitest"
if [[ ! -x "$vitest" ]]; then
  echo "av/web/test.sh: no vitest in $runtime: run dt up av-runtime" >&2
  exit 1
fi

# vitest takes a file by its physical path, and a relative one would be read against the root below.
files=()
for file in "$@"; do
  files+=("$(cd "$(dirname "$file")" && pwd -P)/$(basename "$file")")
done
# The root is src because vitest loads a config found in its root, and av/web's imports packages a clone does
# not have. No cache: vitest keeps both kinds in a node_modules it makes in av/web, and a cached module answers
# a read that test-impact then never sees.
exec "$vitest" run --globals --no-cache --no-fsModuleCache --root "$(cd "$(dirname "$0")" && pwd -P)/src" "${files[@]}"
