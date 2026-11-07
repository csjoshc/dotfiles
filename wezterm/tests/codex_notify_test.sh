#!/usr/bin/env bash
# codex-notify.sh against a fake wezterm-notify and a fake chained client; nothing reaches a pane.
set -u
here=$(cd "$(dirname "$0")" && pwd)
script=$(dirname "$here")/codex-notify.sh
pass=0
failures=()
check() { if [[ $2 -eq 0 ]]; then pass=$((pass + 1)); else failures+=("$1"); fi; }

tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
printf '#!/bin/sh\nprintf "%%s\\n" "$*" >>"%s"\n' "$tmp/notify.log" >"$tmp/notify" && chmod +x "$tmp/notify"
printf '#!/bin/sh\nprintf "%%s\\n" "$#" "$@" >"%s"\nexit 3\n' "$tmp/client.log" >"$tmp/client" && chmod +x "$tmp/client"
export WEZTERM_NOTIFY_BIN=$tmp/notify
turn='{"type":"agent-turn-complete","thread-id":"t1","cwd":"/x","last-assistant-message":"ok"}'

rc=$("$script" "$turn"; echo $?)
check "turn complete exits 0" "$([[ $rc == 0 ]]; echo $?)"
check "turn complete flags done" "$([[ $(cat "$tmp/notify.log") == 'done' ]]; echo $?)"

: >"$tmp/notify.log"
"$script" '{"type":"something-else"}'
"$script" 'not json'
"$script"
check "other events, bad JSON and no args flag nothing" "$([[ ! -s $tmp/notify.log ]]; echo $?)"

: >"$tmp/notify.log"
"$script" --then "$tmp/client" turn-ended "$turn"; rc=$?
check "--then runs the client and returns its status" "$([[ $rc == 3 ]]; echo $?)"
check "--then still flags done" "$([[ $(cat "$tmp/notify.log") == 'done' ]]; echo $?)"
check "client gets its own args plus the JSON last" "$([[ $(cat "$tmp/client.log") == $'2\nturn-ended\n'"$turn" ]]; echo $?)"

: >"$tmp/notify.log"
rc=$(WEZTERM_NOTIFY_BIN=$tmp/missing "$script" "$turn"; echo $?)
check "a missing wezterm-notify is a quiet no-op" "$([[ $rc == 0 && ! -s $tmp/notify.log ]]; echo $?)"

echo "CODEX NOTIFY TEST: $pass passed, ${#failures[@]} failed"
for f in "${failures[@]+"${failures[@]}"}"; do echo "  FAIL $f"; done
[[ ${#failures[@]} -eq 0 ]]
