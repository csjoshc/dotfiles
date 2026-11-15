#!/bin/sh
# SessionStart check for Claude Code and Devin: `/bin/sh safety-check.sh <cc-safety-net> <flag>`
# (merge_safety in harness/harnesslib.py). Both harnesses run a tool call whose guard hook failed
# to start, so a guard with no node on this session's PATH, or a broken install, checks nothing
# without a word. The user chose a warning over a block (2026-11-14): this runs the guard once, in
# the session's own environment, on a command it must block, and tells the session when it does not.
# It always exits 0, so the session still runs.
set -u
guard=${1:?usage: safety-check.sh <cc-safety-net> <flag>} flag=${2:?usage: safety-check.sh <cc-safety-net> <flag>}
# The shell tool each harness sends: the guard answers nothing for a tool name it does not know.
case $flag in --devin) tool='exec' ;; *) tool='Bash' ;; esac
answer=$({
  printf '{"hook_event_name":"PreToolUse","tool_name":"%s","tool_input":{"command":"git reset --hard"},"session_id":"safety-check"}' "$tool" |
    "$guard" hook "$flag"
} 2>/dev/null)
status=$?
# --coding-cli answers permissionDecision deny, --devin answers decision block.
case $answer in *'"deny"'* | *'"block"'*) exit 0 ;; esac
if [ "$status" -eq 0 ]; then
  why="it ran but did not block a test command"
else
  why="it could not run (exit $status)"
fi
text="WARNING [safety-net]: cc-safety-net is not checking this session: $why. Commands here run unchecked. Tell the user now, before other work; running dt in a terminal shows why."
# Claude Code shows systemMessage to the user; Devin documents no such field.
case $flag in --devin) shown= ;; *) shown="\"systemMessage\":\"$text\"," ;; esac
printf '{%s"hookSpecificOutput":{"hookEventName":"SessionStart","additionalContext":"%s"}}\n' "$shown" "$text"
