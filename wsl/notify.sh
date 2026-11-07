#!/usr/bin/env bash
# Agent hooks publish their own pane's state; repeated events keep its original age.
set -euo pipefail
case ${1-} in
  waiting|done|processing|idle|error|clear) state=$1 ;;
  ready) state='done' ;;
  *) echo 'usage: bootstrap-notify waiting|done|ready|processing|idle|error|clear' >&2; exit 2 ;;
esac
[[ ${HERDR_ENV:-} == 1 ]] && exit 0
if [[ -z ${TMUX-} || -z ${TMUX_PANE-} ]]; then
  script_dir=$(dirname "$(realpath -- "${BASH_SOURCE[0]}")")
  if [[ ${WEZTERM_PANE-} =~ ^[0-9]+$ && -n ${WEZTERM_WSL_BRIDGE-} && -n ${WEZTERM_AGENT_STATUS_DIR-} ]]; then
    exec python3 "$script_dir/../wezterm/wsl_bridge.py" notify "$state" "$WEZTERM_PANE"
  fi
  [[ -n ${WT_SESSION-} ]] || exit 0
  exec python3 "$script_dir/native-notify.py" "$state"
fi
[[ $TMUX_PANE =~ ^%[0-9]+$ ]] || { echo 'notify: invalid TMUX_PANE' >&2; exit 1; }
frontend=${BOOTSTRAP_TMUX_FRONTEND-}
tint= title=
# A client with terminal focus whose active pane is this one.
pane_in_front() {
  tmux list-clients -F '#{client_flags} #{pane_id}' 2>/dev/null | grep -q "focused.* $TMUX_PANE\$"
}
if [[ $frontend == wezterm ]]; then
  case $state in
    waiting) tint='#4a3524'; title='Agent is waiting' ;;
    error) tint='#4a2430'; title='Agent failed' ;;
    done) tint='#24392a'; title='Agent finished' ;;
  esac
  # The WezTerm theme files carry the light or dark tint; the dark one stays as the fallback.
  if [[ -n $tint ]]; then
    themed=$(tmux show-options -gqv "@th_tint_$state" 2>/dev/null || true)
    tint=${themed:-$tint}
  fi
  # Focused events are already seen. Keep processing and idle state for the status bar.
  if [[ -n $tint ]] && pane_in_front; then
    state=clear
    tint=
  fi
fi
if [[ $state == clear ]]; then
  tmux set-option -pu -t "$TMUX_PANE" @bootstrap_agent
  tmux set-option -pu -t "$TMUX_PANE" @bootstrap_agent_since
else
  previous=$(tmux show-options -pv -t "$TMUX_PANE" @bootstrap_agent 2>/dev/null || true)
  since=$(tmux show-options -pv -t "$TMUX_PANE" @bootstrap_agent_since 2>/dev/null || true)
  if [[ $previous != "$state" || -z $since ]]; then
    # BSD date (macOS) has no %N and prints a literal N; the jump order needs real nanoseconds.
    since=$(date +%s%N)
    [[ $since == *N ]] && since=$(python3 -c 'import time; print(time.time_ns())')
    tmux set-option -p -t "$TMUX_PANE" @bootstrap_agent_since "$since"
  fi
  tmux set-option -p -t "$TMUX_PANE" @bootstrap_agent "$state"
fi
# Cache project metadata on events, never from the pane-border redraw path.
# Status is already published; optional metadata failure must not break a hook.
script_dir=$(dirname "$(realpath -- "${BASH_SOURCE[0]}")")
python3 "$script_dir/pane-context.py" "$TMUX_PANE" >/dev/null 2>&1 || true
if [[ $frontend == wezterm ]]; then
  if [[ -z $tint ]]; then
    tmux set-option -pu -t "$TMUX_PANE" window-style
    tmux set-option -pu -t "$TMUX_PANE" window-active-style
    exit 0
  fi
  dim=$(tmux show-options -gv window-style 2>/dev/null || true)
  tmux set-option -p -t "$TMUX_PANE" window-style "${dim:+$dim,}bg=$tint"
  tmux set-option -p -t "$TMUX_PANE" window-active-style "bg=$tint"
  # Looking at the pane while this ran (the metadata step above takes ~100 ms): pane-focus-in has
  # already cleared its state and styles, so undo what was just set instead of leaving a tint on the
  # pane in front of you. Checked after the writes: a focus-in later than this runs the hook itself.
  if pane_in_front; then
    tmux set-option -pu -t "$TMUX_PANE" @bootstrap_agent
    tmux set-option -pu -t "$TMUX_PANE" @bootstrap_agent_since
    tmux set-option -pu -t "$TMUX_PANE" window-style
    tmux set-option -pu -t "$TMUX_PANE" window-active-style
    exit 0
  fi
  if ! tmux list-clients -t "$TMUX_PANE" -F '#{client_flags}' 2>/dev/null | grep -q focused; then
    body=$(tmux display-message -p -t "$TMUX_PANE" '#{?@bootstrap_repo_label,#{@bootstrap_repo_label},#{window_name}}' |
      tr -d ';\000-\037')
    ttys=$(tmux list-clients -t "$TMUX_PANE" -F '#{client_tty}' 2>/dev/null)
    # A detached session can send one banner through another WezTerm client.
    [[ -n $ttys ]] || ttys=$(tmux list-clients -F '#{client_tty}' 2>/dev/null | sed -n '1p')
    while read -r client_tty; do
      [[ -w $client_tty ]] && printf '\033]777;notify;%s;%s\033\\' "$title" "$body" > "$client_tty" || true
    done <<<"$ttys"
  fi
  exit 0
fi
# Consume focus/freshness observations now; eligible Windows delivery detaches
# its pipes and runs separately, so a slow native call cannot stall the agent.
python3 "$script_dir/toast_agent.py" "$TMUX_PANE" >/dev/null 2>&1 || true
