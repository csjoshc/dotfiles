#!/usr/bin/env bash
# Report an agent's state to Rex as a program status record (OSC 7501) on the pane's tty.
# Rex draws the tab indicator, the activity list and the notification from the record, and
# init.lua's jump_agent reads it. bin/agent-notify.sh hands a Rex pane's events here.
#
# Usage: notify.sh waiting|done|processing|idle|error|clear
set -u
case ${1-} in
  waiting) state=blocked ;;
  processing) state=working ;;
  done | idle | error | clear) state=$1 ;;
  *) exit 0 ;;
esac
# Hooks capture stdout and have no tty of their own, so the pane's tty comes from an ancestor, the
# same walk as wezterm/notify.sh. REX_NOTIFY_TTY overrides the lookup (tests).
tty=${REX_NOTIFY_TTY-}
pid=$$
for ((i = 0; i < 32 && pid > 1 && ${#tty} == 0; i++)); do
  read -r name parent <<<"$(ps -o tty= -o ppid= -p "$pid" 2>/dev/null)" || break
  [[ $name == ttys* || $name == pts/* ]] && tty=/dev/$name
  [[ ${parent-} =~ ^[0-9]+$ ]] || break
  pid=$parent
done
[[ -n $tty && -w $tty ]] || exit 0
# Its own record id, so a hook's report never replaces one the agent writes on the root record itself.
printf '\e]7501;state=%s:id=agent-hook\e\\' "$state" >"$tty"
