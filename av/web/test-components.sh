#!/usr/bin/env bash
# Run the client's component tests (a riddle note's page, the board): each av/web/src/**/*.test.jsx draws one view in a
# DOM that node holds (happy-dom), on the vitest of the runtime `dt up av-runtime` installs. No server, no
# browser, and no node_modules in the checkout: vitest.components.config.js finds every package in the runtime.
#   av/web/test-components.sh [file]... [vitest options]     with no file, every one
#   av/web/test-components.sh --coverage [file]...           and how much of each view the tests ran
# A coverage run writes coverage.txt (a line a file) and coverage-summary.json into the folder AV_WEB_COVERAGE
# names, or into a temporary one, and says which. Nothing is written into the checkout. When
# VITEST_COVERAGE_FILE names a file, the coverage-final.json report is moved there (test-impact reads it).
set -euo pipefail
unset CDPATH # an exported CDPATH makes cd print the directory, into the paths resolved below

web="$(cd "$(dirname "$0")" && pwd -P)"
runtime="$HOME/.local/share/av/web"
for needed in vitest happy-dom @testing-library/react; do
  if [[ ! -e "$runtime/node_modules/$needed/package.json" ]]; then
    echo "av/web/test-components.sh: no $needed in $runtime: run dt up av-runtime" >&2
    exit 1
  fi
done

# vitest takes a file by its physical path, and a relative one would be read against the config's root.
# Every other argument is one of vitest's options and reaches it unchanged, in its place.
args=()
files=()
for arg in "$@"; do
  if [[ -f $arg ]]; then
    arg="$(cd "$(dirname "$arg")" && pwd -P)/$(basename "$arg")"
    files+=("$arg")
  fi
  args+=("$arg")
done
# One file named: the config's include is that file alone, so vitest does not crawl the whole
# web/src tree (listing every directory) to find it. A directory listing is a recorded test-impact
# input of the unit, so the crawl made every component directory an input of every unit here.
if [[ ${#files[@]} -eq 1 ]]; then
  export AV_WEB_INCLUDE="${files[0]}"
fi

# The native loader imports the config as it is: the default one writes a bundle of it beside it first.
# Vitest cleans its reports directory before running, including for dotted coverage options.
scratch="${TMPDIR:-/tmp}"
coverage="$(mktemp -d "${scratch%/}/av-web-coverage-XXXXXX")"
trap 'if [[ -d $coverage ]] && ! rmdir "$coverage" 2>/dev/null; then echo "coverage output: $coverage"; fi' EXIT
status=0
AV_WEB_RUNTIME="$runtime" AV_WEB_COVERAGE="$coverage" "$runtime/node_modules/.bin/vitest" run \
  --config "$web/vitest.components.config.js" --configLoader native ${args[@]+"${args[@]}"} || status=$?
if [[ -n ${VITEST_COVERAGE_FILE:-} && -f $coverage/coverage-final.json ]]; then
  mkdir -p -- "$(dirname -- "$VITEST_COVERAGE_FILE")"
  mv -- "$coverage/coverage-final.json" "$VITEST_COVERAGE_FILE"
  echo "coverage: $VITEST_COVERAGE_FILE"
fi
if [[ -n ${AV_WEB_COVERAGE:-} && -f $coverage/coverage-summary.json && -f $coverage/coverage.txt ]]; then
  mkdir -p -- "$AV_WEB_COVERAGE"
  mv -- "$coverage/coverage.txt" "$coverage/coverage-summary.json" "$AV_WEB_COVERAGE/"
  [[ ! -f $coverage/coverage-final.json ]] || mv -- "$coverage/coverage-final.json" "$AV_WEB_COVERAGE/"
  echo "coverage: $AV_WEB_COVERAGE/coverage.txt and $AV_WEB_COVERAGE/coverage-summary.json"
fi
exit "$status"
