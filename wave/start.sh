#!/usr/bin/env bash
# Manual launcher: the diagnostics opt-out must be in the environment of the Wave process itself.
set -euo pipefail
app=/Applications/Wave.app/Contents/MacOS/Wave
[[ -x $app ]] || { echo 'Wave is missing. Run wave/install.sh after installing the wave cask.' >&2; exit 1; }
WAVETERM_NOPING=1 nohup "$app" >/dev/null 2>&1 &
