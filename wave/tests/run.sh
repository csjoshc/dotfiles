#!/usr/bin/env bash
# Portable configuration plus Linux ownership checks; no desktop automation.
set -euo pipefail
# macOS /var is a symlink and the config code refuses linked paths; use the real temp directory.
export TMPDIR=$(cd "${TMPDIR:-/tmp}" && pwd -P)
here=$(cd "$(dirname "$0")" && pwd)
python3 -m unittest discover -s "$here" -p 'test_*.py' -v
