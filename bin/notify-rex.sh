#!/usr/bin/env bash
# Report an agent's state to Rex as a program status record (OSC 7501) on the pane's tty.
# Rex draws the tab indicator, the activity list and the notification from the record, and
# init.lua's jump_agent reads it. bin/agent-notify.sh hands a Rex pane's events here.
#
# Usage: notify-rex.sh waiting|done|processing|idle|error|clear   (a hook's JSON event on stdin is optional)
set -u
case ${1-} in
  waiting) state=blocked ;;
  processing) state=working ;;
  done | idle | error | clear) state=$1 ;;
  *) exit 0 ;;
esac
# Hooks capture stdout and have no tty of their own, so the pane's tty comes from an ancestor, the
# same walk as lib/notify-wezterm.sh. REX_NOTIFY_TTY overrides the lookup: the tests, and the opencode
# plugin under its shared service, which is no process of the pane's and reads the tty from Rex.
# The walk also names the agent, the nearest ancestor that is one: the harnesses of
# harness/managed.json (tests/terminal/rex_test.py keeps the two lists in step), found the way
# agent_quit_command (herdr/herdr_commands.py) finds one, by the script when node or bun runs it.
tty=${REX_NOTIFY_TTY-} pane='' app=''
pid=$$
for ((i = 0; i < 32 && pid > 1 && (${#tty} == 0 || ${#app} == 0); i++)); do
  # -ww: ps cuts the command at the width of a terminal it finds on its stdin.
  read -r name parent program script _ <<<"$(ps -ww -o tty= -o ppid= -o command= -p "$pid" 2>/dev/null)" || break
  [[ -z $pane && ($name == ttys* || $name == pts/*) ]] && pane=$name
  # Above the pane's processes is whatever started the Rex server, which can be an agent in another terminal.
  [[ -n $pane && $name != "$pane" ]] && break
  tty=${tty:-${pane:+/dev/$pane}}
  program=${program##*/}
  [[ $program == node || $program == bun ]] && program=${script##*/}
  case $program in
    claude | codex | devin | opencode | omp) app=$program ;;
  esac
  [[ ${parent-} =~ ^[0-9]+$ ]] || break
  pid=$parent
done
[[ -n $tty && -w $tty ]] || exit 0

# What the agent waits for. Claude Code's Notification hook gets its event as JSON on stdin, with the
# prompt's type and one line for the user; the other callers send nothing, and the OMP and opencode
# plugins (node's execFile) leave a pipe open that never ends. So the read stops at 0.1 s or 64 KiB,
# whichever comes first, and anything but one JSON object adds nothing to the record. A closed stdin
# is not read at all: the next file python3 opened would take its number.
detail=''
if [[ $state == blocked && ! -t 0 ]] && { : <&0; } 2>/dev/null; then
  # elicitation_url_dialog and agent_needs_input get no kind: neither says what the user has to do.
  # 2048 bytes is the protocol's limit for msg; Rex drops a whole report that is one byte over.
  detail=$(python3 -IS -c '
import base64, json, os, re, select, time
end, data = time.monotonic() + 0.1, b""
while len(data) <= 65536:
    left = end - time.monotonic()
    if left <= 0 or not select.select([0], [], [], left)[0]:
        break
    chunk = os.read(0, 65537 - len(data))
    if not chunk:
        break
    data += chunk
try:
    event = json.loads(data)
    kind = {"permission_prompt": "permission", "elicitation_dialog": "question"}.get(event.get("notification_type"))
    text = event.get("message")
    text = " ".join(re.sub("[\x00-\x1f\x7f-\x9f]", " ", text).split()) if isinstance(text, str) else ""
    text = text.encode("utf-8", "ignore")[:2048].decode("utf-8", "ignore")
    print((":kind=" + kind if kind else "") + (":msg=" + base64.b64encode(text.encode()).decode() if text else ""))
except Exception:
    pass  # a traceback costs 25 ms even when nobody reads it
' 2>/dev/null)
  # Only whole pairs reach the tty, whatever python3 printed.
  pairs='^(:kind=(permission|question))?(:msg=[A-Za-z0-9+/]+=?=?)?$'
  [[ $detail =~ $pairs ]] || detail=''
fi
# Its own record id, so a hook's report never replaces one the agent writes on the root record itself.
printf '\e]7501;state=%s:id=agent-hook%s%s\e\\' "$state" "${app:+:app=$app}" "$detail" >"$tty"
