#!/usr/bin/env bash
# Portable configuration plus Linux ownership checks; no desktop automation.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
python3 -m unittest discover -s "$here" -p 'test_*.py' -v
