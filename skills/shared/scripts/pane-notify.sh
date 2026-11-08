#!/usr/bin/env bash
# Types one line and Enter into the pane this shell was started from: the agent's own pane, so a
# finished background job (longrun.sh --notify) arrives as the agent's next message instead of a poll.
#   pane-notify.sh <text>
# Herdr, tmux, WezTerm and iTerm2 panes, found through the environment the job inherited at start;
# exit 1 with the text on stderr when there is no pane to type into. One line only: a newline inside
# the text would submit twice.
# A human may be typing in that pane. The Enter goes only when the input line is empty or shows its
# placeholder; otherwise this waits, polling every 5 s for up to PANE_NOTIFY_WAIT seconds (600), and
# then gives up without typing (exit 1), since text dropped into a draft is as bad as submitting it.
set -euo pipefail
text=${1:?usage: pane-notify.sh <text>}
[ $# -eq 1 ] || { echo "pane-notify: one argument" >&2; exit 2; }
case $text in *$'\n'* | *$'\r'*) echo "pane-notify: one line only" >&2; exit 2 ;; esac
root=$(cd "$(dirname "$0")/../../.." && pwd)
# The input line: the last line that opens with a prompt glyph (Devin ❭, Claude Code and OpenCode >,
# Codex ›, shells ❯ $ %). Empty after the glyph, or one of the harnesses' idle placeholders (dim, but
# text on the screen), means nothing is being composed. A screen with no such line (a program with no
# prompt, as in the tests) counts as free. Alternations, not brackets: the job's locale may be C.
prompt_re='^([[:space:]]|│)*(❭|❯|›|>|\$|%)( |$)'
placeholder_re='^(Guide Devin while it works|Ask (Devin|Codex|Claude)|Try "|Type a message|\? for shortcuts)'

input_free() { # input_free <screen text>
  local line rest
  line=$(printf '%s\n' "$1" | awk 'NF' | grep -E "$prompt_re" | tail -n 1) || return 0
  rest=$(printf '%s' "$line" | sed -E "s/$prompt_re//; s/[[:space:]]+\$//")
  [ -z "$rest" ] || printf '%s' "$rest" | grep -qE "$placeholder_re"
}

# The same order as side-pane.sh: a Herdr pane also sets TMUX on its tmux backend.
if [ -n "${HERDR_SOCKET_PATH:-}" ] && [ -n "${HERDR_ACTIVE_PANE_ID:-${HERDR_PANE_ID:-}}" ]; then
  pane=${HERDR_ACTIVE_PANE_ID:-$HERDR_PANE_ID}
  screen() { python3 "$root/wsl/herdr_backend.py" read-visible "$pane"; }
  type_line() { python3 "$root/wsl/herdr_backend.py" send-text "$pane" "$text"$'\r'; }
elif [ -n "${TMUX:-}" ] && [ -n "${TMUX_PANE:-}" ]; then
  screen() { tmux capture-pane -p -t "$TMUX_PANE"; }
  type_line() { tmux send-keys -t "$TMUX_PANE" -l "$text"; tmux send-keys -t "$TMUX_PANE" Enter; }
elif [ -n "${WEZTERM_PANE:-}" ] && command -v wezterm >/dev/null; then
  screen() { wezterm cli --no-auto-start get-text --pane-id "$WEZTERM_PANE"; }
  type_line() { printf '%s\r' "$text" | wezterm cli --no-auto-start send-text --pane-id "$WEZTERM_PANE" --no-paste; }
elif [ -n "${ITERM_SESSION_ID:-}" ]; then
  iterm() { # iterm <verb> [<text>]: contents | write, on this session
    osascript - "${ITERM_SESSION_ID##*:}" "$1" "${2:-}" <<'EOF'
on run argv
  tell application "iTerm2"
    repeat with w in windows
      repeat with t in tabs of w
        repeat with s in sessions of t
          if id of s is (item 1 of argv) then
            if (item 2 of argv) is "contents" then return contents of s
            tell s to write text (item 3 of argv)
            return
          end if
        end repeat
      end repeat
    end repeat
  end tell
  error "session not found"
end run
EOF
  }
  screen() { iterm contents; }
  type_line() { iterm write "$text"; }
else
  echo "pane-notify: no pane to type into; $text" >&2
  exit 1
fi

deadline=$(($(date +%s) + ${PANE_NOTIFY_WAIT:-600}))
while :; do
  if input_free "$(screen)"; then
    type_line
    exit 0
  fi
  if [ "$(date +%s)" -ge "$deadline" ]; then
    echo "pane-notify: the input line held a draft for ${PANE_NOTIFY_WAIT:-600}s; not typed: $text" >&2
    exit 1
  fi
  sleep 5
done
