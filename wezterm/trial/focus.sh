#!/usr/bin/env bash
# Tell WezTerm the focused tmux pane's directory (OSC 7), so Cmd+click resolves relative file
# paths against it. tmux does not pass a pane's own OSC 7 through. focus.sh CLIENT_TTY PATH
[[ -w ${1:-} && -n ${2:-} ]] || exit 0
printf '\033]7;file://%s%s\033\\' "$(hostname)" "$2" > "$1"
