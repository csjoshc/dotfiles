#!/usr/bin/env bash
# Types one line and Enter into the pane this shell was started from: the agent's own pane, so a
# finished background job (longrun.sh --notify) arrives as the agent's next message instead of a poll.
#   pane-notify.sh <text>
# Herdr, tmux, WezTerm and iTerm2 panes, found through the environment the job inherited at start;
# exit 1 with the text on stderr when there is no pane to type into. One line only: a newline inside
# the text would submit twice.
set -euo pipefail
text=${1:?usage: pane-notify.sh <text>}
[ $# -eq 1 ] || { echo "pane-notify: one argument" >&2; exit 2; }
case $text in *$'\n'* | *$'\r'*) echo "pane-notify: one line only" >&2; exit 2 ;; esac
root=$(cd "$(dirname "$0")/../../.." && pwd)

# The same order as side-pane.sh: a Herdr pane also sets TMUX on its tmux backend.
if [ -n "${HERDR_SOCKET_PATH:-}" ] && [ -n "${HERDR_ACTIVE_PANE_ID:-${HERDR_PANE_ID:-}}" ]; then
  exec python3 "$root/wsl/herdr_backend.py" send-text "${HERDR_ACTIVE_PANE_ID:-$HERDR_PANE_ID}" "$text"$'\r'
elif [ -n "${TMUX:-}" ] && [ -n "${TMUX_PANE:-}" ]; then
  tmux send-keys -t "$TMUX_PANE" -l "$text"
  tmux send-keys -t "$TMUX_PANE" Enter
elif [ -n "${WEZTERM_PANE:-}" ] && command -v wezterm >/dev/null; then
  printf '%s\r' "$text" | wezterm cli --no-auto-start send-text --pane-id "$WEZTERM_PANE" --no-paste
elif [ -n "${ITERM_SESSION_ID:-}" ]; then
  osascript - "${ITERM_SESSION_ID##*:}" "$text" <<'EOF'
on run argv
  tell application "iTerm2"
    repeat with w in windows
      repeat with t in tabs of w
        repeat with s in sessions of t
          if id of s is (item 1 of argv) then
            tell s to write text (item 2 of argv)
            return
          end if
        end repeat
      end repeat
    end repeat
  end tell
  error "session not found"
end run
EOF
else
  echo "pane-notify: no pane to type into; $text" >&2
  exit 1
fi
