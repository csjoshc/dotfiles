#!/usr/bin/env bash
# Agent hooks publish their own pane's state; repeated events keep its original age.
set -euo pipefail
case ${1-} in
  waiting|done|processing|idle|error|clear) state=$1 ;;
  ready) state=done ;;
  *) echo 'usage: bootstrap-notify waiting|done|ready|processing|idle|error|clear' >&2; exit 2 ;;
esac
if [[ -z ${TMUX-} || -z ${TMUX_PANE-} ]]; then
  script_dir=$(dirname "$(realpath -- "${BASH_SOURCE[0]}")")
  if [[ -n ${WAVETERM_BLOCKID-} && ${WAVETERM_CONN-} == wsl://* ]]; then
    [[ -n ${BOOTSTRAP_WAVE_TARGET-} ]] || { echo 'notify: Wave shell is not registered' >&2; exit 1; }
    exec python3 "$script_dir/../wave/cli.py" status "$state"
  fi
  if [[ ${WEZTERM_PANE-} =~ ^[0-9]+$ && -n ${WEZTERM_WSL_BRIDGE-} && -n ${WEZTERM_AGENT_STATUS_DIR-} ]]; then
    exec python3 "$script_dir/../wezterm/wsl_bridge.py" notify "$state" "$WEZTERM_PANE"
  fi
  [[ -n ${WT_SESSION-} ]] || exit 0
  exec python3 "$script_dir/native-notify.py" "$state"
fi
[[ $TMUX_PANE =~ ^%[0-9]+$ ]] || { echo 'notify: invalid TMUX_PANE' >&2; exit 1; }
if [[ $state == clear ]]; then
  tmux set-option -pu -t "$TMUX_PANE" @bootstrap_agent
  tmux set-option -pu -t "$TMUX_PANE" @bootstrap_agent_since
else
  previous=$(tmux show-options -pv -t "$TMUX_PANE" @bootstrap_agent 2>/dev/null || true)
  since=$(tmux show-options -pv -t "$TMUX_PANE" @bootstrap_agent_since 2>/dev/null || true)
  if [[ $previous != "$state" || -z $since ]]; then
    tmux set-option -p -t "$TMUX_PANE" @bootstrap_agent_since "$(date +%s%N)"
  fi
  tmux set-option -p -t "$TMUX_PANE" @bootstrap_agent "$state"
fi
# Cache project metadata on events, never from the pane-border redraw path.
# Status is already published; optional metadata failure must not break a hook.
script_dir=$(dirname "$(realpath -- "${BASH_SOURCE[0]}")")
python3 "$script_dir/pane-context.py" "$TMUX_PANE" >/dev/null 2>&1 || true
# Consume focus/freshness observations now; eligible Windows delivery detaches
# its pipes and runs separately, so a slow native call cannot stall the agent.
python3 "$script_dir/toast_agent.py" "$TMUX_PANE" >/dev/null 2>&1 || true
