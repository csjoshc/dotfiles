#!/usr/bin/env bash
# Agent hooks flag their pane through here: it picks the one backend that owns the pane, first match wins.
#   tmux pane (no explicit id)        lib/notify-tmux.sh: pane options, tint, banner (Mac and WSL)
#   Rex pane (no explicit id)         bin/notify-rex.sh: a program status record (OSC 7501); REX_BLOCK or TERM_PROGRAM=rex
#   iTerm2 session                    lib/notify-wezterm.sh
#   WezTerm WSL pane                  the bridge the frontend exports as WEZTERM_WSL_BRIDGE (status file)
#   native WezTerm pane               lib/notify-wezterm.sh
# Installed as wezterm-notify (Mac) and bootstrap-notify (WSL); a silent no-op anywhere else and in Herdr.
#
# Usage: wezterm-notify|bootstrap-notify waiting|done|ready|processing|idle|error|clear [pane id]
set -u
case ${1-} in
  waiting | done | processing | idle | error | clear) state=$1 ;;
  ready) state='done' ;;
  *) echo "usage: ${0##*/} waiting|done|ready|processing|idle|error|clear [pane id]" >&2; exit 2 ;;
esac
[[ ${HERDR_ENV:-} == 1 ]] && exit 0
HERE=$(dirname "$(realpath -- "${BASH_SOURCE[0]}")")
explicit=${2-}

# tmux owns the inner pane even when a stale outer WezTerm pane id is present.
if [[ -n ${TMUX-} && -n ${TMUX_PANE-} && -z $explicit ]]; then
  # wezterm/tmux/tmux.conf exports the frontend; a Mac tmux started some other way still gets the WezTerm tint.
  [[ $OSTYPE == darwin* ]] && export BOOTSTRAP_TMUX_FRONTEND=${BOOTSTRAP_TMUX_FRONTEND:-wezterm}
  exec bash "$HERE/../lib/notify-tmux.sh" "$state"
fi

# Rex names its pane in REX_BLOCK; an explicit id is a WezTerm or iTerm2 pane's.
# A launcher that hands the agent only an approved set of variables drops REX_BLOCK and keeps
# TERM_PROGRAM, and notify-rex.sh needs neither: it writes to the tty it finds above itself.
if [[ (-n ${REX_BLOCK-} || ${TERM_PROGRAM-} == rex) && -z $explicit ]]; then
  exec bash "$HERE/notify-rex.sh" "$state"
fi

pane=${explicit:-${WEZTERM_PANE-}}
if [[ $pane =~ ^[0-9]+$ ]]; then
  # A numeric id is WezTerm even if ITERM_SESSION_ID was inherited. A WSL pane belongs to the native GUI,
  # not a Unix mux server, and ConPTY cannot carry SetUserVar reliably; the bridge shares notify.ps1's record.
  if [[ -n ${WEZTERM_WSL_BRIDGE-} && -n ${WEZTERM_AGENT_STATUS_DIR-} ]]; then
    exec python3 "$WEZTERM_WSL_BRIDGE" notify "$state" "$pane"
  fi
  exec bash "$HERE/../lib/notify-wezterm.sh" "$state" ${explicit:+"$explicit"}
fi
# iTerm2: its own session, or a session id passed as the pane (opencode does).
if [[ -n ${ITERM_SESSION_ID-} || $pane == *:* ]]; then
  exec bash "$HERE/../lib/notify-wezterm.sh" "$state" ${explicit:+"$explicit"}
fi
exit 0
