#!/usr/bin/env bash
# Open the tmux trial: a separate WezTerm process over a private tmux server, beside your
# normal windows. Closing the window leaves tmux running; start.sh reattaches.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
exec /Applications/WezTerm.app/Contents/MacOS/wezterm --config-file "$here/wezterm.lua" \
  start --always-new-process
