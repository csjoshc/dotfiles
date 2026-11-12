#!/usr/bin/env bash
# Open a pane beside the agent's, starting in $PWD.
#   run   <cmd> [<cmd>...]  runs the commands there and keeps the pane open afterwards.
#   stage <cmd> [<cmd>...]  types them joined with && without Enter, so the user reviews and
#                           runs them (merges, sudo, auth): one pane and one shell, so a cd
#                           or env var in an earlier command still applies. One action per
#                           argument, under 80 chars: a wrapped block pasted into Warp ran as two
#                           commands. A `gh pr merge` is refused (exit 3) unless GitHub reports the
#                           PR MERGEABLE; on conflicts fix and push them, then stage again. A staged
#                           squash merge passes --body-file with the branch's commit messages minus
#                           agent trailers: GitHub's default squash body concatenates them and main
#                           can't be force-pushed to fix it.
#   close <id>              closes a pane an earlier call opened, in the same terminal;
#                           quiet if it is gone.
# Prints "side-pane: <terminal> <id> (<mode>)"; exit 1 = nothing opened (the command is printed).
set -euo pipefail

mode=${1:-}
case $mode in run|stage|close) ;; *) echo "usage: side-pane.sh run|stage <cmd> [<cmd> ...] | close <id>" >&2; exit 2 ;; esac
shift || true
if [ "$mode" = close ]; then
  [ "$#" -eq 1 ] || { echo "side-pane: close takes one pane id" >&2; exit 2; }
  cmd=$1
else
  # Extra arguments join into one && chain: a sequence shares one pane and one shell, so a cd
  # or env var in one step holds for the next. An arg using &, ; or | gets braces so it stays
  # a single step of the chain.
  cmd=
  for arg in "$@"; do
    step=$arg
    if [[ $arg == *['&;|']* ]]; then step="{ $arg; }"; fi
    cmd=${cmd:+$cmd && }$step
  done
fi
[ -n "$cmd" ] || { echo "side-pane: empty command" >&2; exit 2; }
# A typed newline is an Enter, so staged text must be one line or it would run unreviewed.
if [ "$mode" = stage ] && [[ $cmd == *$'\n'* || $cmd == *$'\r'* ]]; then
  echo "side-pane: stage takes a single line" >&2; exit 2
fi
# A staged `gh pr merge` must be proven conflict-free first, so the user never gets a merge that
# GitHub would refuse. UNKNOWN means GitHub is still computing it; retry, then refuse (fail closed).
check_mergeable() {
  local -a words sel=()
  local i state picked=
  read -ra words <<<"${1#*gh pr merge}"
  for ((i = 0; i < ${#words[@]}; i++)); do
    case ${words[i]} in
      -R|--repo) sel+=(-R "${words[++i]:-}") ;;
      -*) ;;
      *) [ -n "$picked" ] || { sel+=("${words[i]}"); picked=1; } ;;
    esac
  done
  for _ in 1 2 3 4 5; do
    state=$(gh pr view "${sel[@]}" --json mergeable --jq .mergeable 2>&1) || break
    case $state in
      MERGEABLE) return 0 ;;
      CONFLICTING) echo "side-pane: PR has merge conflicts; resolve them, then stage the merge" >&2; return 1 ;;
    esac
    sleep "${SIDE_PANE_MERGEABLE_WAIT:-2}"
  done
  echo "side-pane: could not prove the PR is conflict-free (${state:-no answer}); not staged" >&2
  return 1
}
if [ "$mode" = stage ]; then
  for arg in "$@"; do
    if [[ $arg == *"gh pr merge"* ]]; then check_mergeable "$arg" || exit 3; fi
  done
fi
if [[ -n ${HERDR_SOCKET_PATH:-} && -n ${HERDR_ACTIVE_PANE_ID:-${HERDR_PANE_ID:-}} ]]; then
  root=$(dirname "$(realpath -- "${BASH_SOURCE[0]}")")/../../..
  exec python3 "$root/wsl/herdr_backend.py" side-pane "$mode" "$cmd"
fi
# A tmux (or, above, Herdr) session started inside a Rex pane owns the inner pane, so it wins, as in
# bin/agent-notify.sh. A bare Rex pane goes before WezTerm and iTerm2: a pane id of theirs in a Rex
# pane was inherited from wherever Rex was started.
in_rex=
if [[ -n ${REX_BLOCK:-} && -n ${REX_SESSION:-} && -z ${TMUX:-} ]] && command -v rex >/dev/null; then in_rex=1; fi

# Every wezterm cli call passes --no-auto-start: with the mux gone, it would wait ~5 s for one.
if [ "$mode" = close ]; then
  # rex resolves a block argument as a label too, so anything but an id could close another pane.
  if [ -n "$in_rex" ]; then [[ $cmd =~ ^block:[0-9a-f-]+$ ]] && rex block close -s "$REX_SESSION" "$cmd"
  elif [ -n "${WEZTERM_PANE:-}" ]; then wezterm cli --no-auto-start kill-pane --pane-id "$cmd"
  elif [ -n "${TMUX:-}" ]; then tmux kill-pane -t "$cmd"
  elif [ -n "${ITERM_SESSION_ID:-}" ]; then
    osascript - "$cmd" <<'EOF'
on run argv
  tell application "iTerm2"
    repeat with w in windows
      repeat with t in tabs of w
        repeat with s in sessions of t
          if id of s is (item 1 of argv) then
            close s
            return
          end if
        end repeat
      end repeat
    end repeat
  end tell
end run
EOF
  fi 2>/dev/null || true
  exit 0
fi

sh=${SHELL:-/bin/sh}
held="$cmd; exec $(printf %q "$sh")"

# Typing before the prompt draws makes the tty echo the text once above it; wait up to 3s.
# Read the whole capture: piping into grep -q made the CLI die on EPIPE, which pipefail counted
# as "no prompt", so every wait ran the full 3s.
wait_for_prompt() {
  local text
  for _ in $(seq 30); do
    text=$("$@" 2>/dev/null) || text=
    [[ $text == *[![:space:]]* ]] && return
    sleep 0.1
  done
}

if [ -n "$in_rex" ]; then
  split=(rex split -s "$REX_SESSION" -b "$REX_BLOCK" --split=right --ratio 50 --focus=false --cwd "$PWD" --json)
  if [ "$mode" = run ]; then split+=(-- "$sh" -lc "$held"); fi
  if ! reply=$("${split[@]}"); then
    echo "side-pane: rex split failed; run this yourself:" >&2
    echo "  $cmd" >&2
    exit 1
  fi
  # The reply names the anchor block too, so take the id from "block_ids" only.
  new_block='"block_ids":[[:space:]]*\[[[:space:]]*"(block:[0-9a-f-]+)"'
  if [[ ! $reply =~ $new_block ]]; then
    echo "side-pane: rex split printed no block id; a pane may have opened" >&2
    exit 1
  fi
  pane=${BASH_REMATCH[1]}
  if [ "$mode" = stage ]; then
    # Rex starts the shell through login(1), whose "Last login" line lands before the prompt
    # draws, so that line alone must not end the wait.
    rex_screen() { rex capture -s "$REX_SESSION" -b "$pane" --trim | grep -v '^Last login: '; }
    wait_for_prompt rex_screen
    rex send -s "$REX_SESSION" -b "$pane" -- "$cmd"
  fi
  echo "side-pane: Rex pane $pane ($mode)"
# Windows panes expose only the interop wezterm.exe, and its cli cannot reach the mux-less GUI
# (issue #187), so those panes skip this branch and print the command instead. Adding wezterm.exe
# here would fail the split rather than fall back.
elif [ -n "${WEZTERM_PANE:-}" ] && command -v wezterm >/dev/null; then
  # The split focuses the new pane and activate-pane also switches tabs, so remember where the
  # user really was (maybe another tab) and go back there, not to the agent's pane.
  focused=$(wezterm cli --no-auto-start list-clients --format json 2>/dev/null | sed -n 's/.*"focused_pane_id": *\([0-9]*\).*/\1/p' | head -1)
  split=(wezterm cli --no-auto-start split-pane --pane-id "$WEZTERM_PANE" --right --percent 50 --cwd "$PWD")
  if [ "$mode" = run ]; then
    pane=$("${split[@]}" -- "$sh" -lc "$held")
  else
    pane=$("${split[@]}")
  fi
  # Hand focus back before any waiting; typing into a pane does not need it focused.
  wezterm cli --no-auto-start activate-pane --pane-id "${focused:-$WEZTERM_PANE}"
  if [ "$mode" = stage ]; then
    wait_for_prompt wezterm cli --no-auto-start get-text --pane-id "$pane"
    printf '%s' "$cmd" | wezterm cli --no-auto-start send-text --pane-id "$pane" --no-paste
  fi
  echo "side-pane: WezTerm pane $pane ($mode)"
elif [ -n "${TMUX:-}" ]; then
  if [ "$mode" = run ]; then
    pane=$(tmux split-window -h -d -c "$PWD" -P -F '#{pane_id}' "$sh -lc $(printf %q "$held")")
  else
    pane=$(tmux split-window -h -d -c "$PWD" -P -F '#{pane_id}')
    wait_for_prompt tmux capture-pane -p -t "$pane"
    tmux send-keys -t "$pane" -l "$cmd"
  fi
  echo "side-pane: tmux pane $pane ($mode)"
elif [ -n "${ITERM_SESSION_ID:-}" ]; then
  # ITERM_SESSION_ID is "w0t0p0:<uuid>"; the uuid is the AppleScript session id.
  pane=$(osascript - "${ITERM_SESSION_ID##*:}" "cd $(printf %q "$PWD") && clear" "$cmd" "$mode" <<'EOF'
on run argv
  tell application "iTerm2"
    -- Splitting selects the new session and select also switches tabs, so put focus back
    -- where the user was, not on the agent session.
    set orig to current session of current window
    repeat with w in windows
      repeat with t in tabs of w
        repeat with s in sessions of t
          if id of s is (item 1 of argv) then
            tell s to set p to (split vertically with default profile)
            tell p to write text (item 2 of argv)
            tell p to write text (item 3 of argv) newline ((item 4 of argv) is "run")
            tell orig to select
            return id of p
          end if
        end repeat
      end repeat
    end repeat
  end tell
end run
EOF
)
  echo "side-pane: iTerm2 session $pane ($mode)"
elif [ "$(uname)" = Darwin ] && [ "$mode" = run ]; then
  # Outside a known terminal (IDE, desktop app): a new Terminal.app window.
  osascript -e 'on run argv' -e 'tell application "Terminal" to do script (item 1 of argv)' -e 'end run' \
    "cd $(printf %q "$PWD") && $cmd" >/dev/null
  echo "side-pane: Terminal.app window (run)"
elif [ "$(uname)" = Darwin ]; then
  # Terminal.app can only run a command, never type one, so staging falls back to the clipboard.
  printf '%s' "$cmd" | pbcopy
  echo "side-pane: copied to clipboard (stage); paste it into a terminal"
else
  echo "side-pane: no supported terminal; run this yourself:" >&2
  echo "  $cmd" >&2
  exit 1
fi
