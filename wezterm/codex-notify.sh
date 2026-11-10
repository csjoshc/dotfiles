#!/usr/bin/env bash
# Codex `notify` hook: flag the calling pane done when a turn ends. Codex runs the configured
# command with one JSON argument appended ({"type":"agent-turn-complete",...}) and, like Claude
# Code's hooks, inherits the pane's WEZTERM_PANE / ITERM_SESSION_ID, so wezterm-notify finds it.
# `notify` has no event for approvals or failures: codex_hook.py flags approvals from a hook, and a
# Codex pane never turns red (PARITY.md). Silent no-op outside both terminals.
#
# ~/.codex/config.toml:
#   notify = ["/Users/you/.local/bin/wezterm-notify-codex"]
# `notify` takes one command, so to keep another client, chain it after --then; it gets the same
# arguments Codex sent, JSON last:
#   notify = ["/Users/you/.local/bin/wezterm-notify-codex", "--then", "/path/to/client", "turn-ended"]
set -u
(( $# )) || exit 0
notify=${WEZTERM_NOTIFY_BIN:-$HOME/.local/bin/wezterm-notify}
# Parsed, not grepped: python3 -I ignores a json.py planted in the cwd (see iterm2/tests/notify_test.sh).
kind=$(python3 -I -c 'import json,sys
try:
    print(json.loads(sys.argv[1]).get("type", ""))
except Exception:
    pass' "${*: -1}" 2>/dev/null)
[[ $kind == agent-turn-complete && -x $notify ]] && "$notify" 'done'
if [[ $1 == --then && $# -gt 2 ]]; then
  exec "${@:2}"
fi
exit 0
