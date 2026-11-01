#!/usr/bin/env bash
# wezterm-notify in Warp: a desktop notification over OSC 777 on the pane tty, nothing else.
# Every call pins ITERM2_NOTIFY_TTY to a temp file so nothing reaches a real pane.
set -u
here=$(cd "$(dirname "$0")" && pwd)
repo=$(cd "$here/../.." && pwd)
notify=$repo/wezterm/notify.sh
pass=0
failures=()
check() {
  if [[ $2 -eq 0 ]]; then pass=$((pass + 1)); else failures+=("$1"); fi
}

tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
tty=$tmp/tty
export WEZTERM_UNIX_SOCKET=$tmp/no-mux.sock WEZTERM_NOTIFY_MUX_SOCK=$tmp/no-mux.sock
warp() { env -u ITERM_SESSION_ID -u WEZTERM_PANE TERM_PROGRAM=WarpTerminal ITERM2_NOTIFY_TTY=$tty "$notify" "$@"; }

: >"$tty"
out=$(cd "$tmp" && warp waiting)
check "waiting keeps stdout empty" "$([[ -z $out ]]; echo $?)"
check "waiting posts an OSC 777 notification" "$(grep -q $'\e]777;notify;Agent waiting;'"${tmp##*/}"$'\a' "$tty"; echo $?)"
check "no tint: Warp ignores OSC 11" "$(! grep -q $'\e]11;' "$tty"; echo $?)"
check "no iTerm2 or WezTerm status escapes" "$(! grep -q '1337' "$tty"; echo $?)"

: >"$tty"
warp error >/dev/null
check "error notification" "$(grep -q $'\e]777;notify;Agent failed;' "$tty"; echo $?)"
: >"$tty"
warp done >/dev/null
check "done notification" "$(grep -q $'\e]777;notify;Agent done;' "$tty"; echo $?)"

: >"$tty"
warp clear >/dev/null
check "clear writes nothing" "$([[ ! -s $tty ]]; echo $?)"

rc=$(env -u ITERM_SESSION_ID -u WEZTERM_PANE TERM_PROGRAM=WarpTerminal ITERM2_NOTIFY_TTY=$tmp/absent/tty "$notify" waiting >/dev/null 2>&1; echo $?)
check "no tty exits 0" "$([[ $rc -eq 0 ]]; echo $?)"
check "no tty creates nothing" "$([[ ! -e $tmp/absent ]]; echo $?)"

: >"$tty"
out=$(env -u ITERM_SESSION_ID TERM_PROGRAM=WarpTerminal WEZTERM_PANE=42 ITERM2_NOTIFY_TTY=$tty "$notify" waiting)
check "a WezTerm pane id inside Warp's env is WezTerm" "$([[ -z $out && ! -s $tty ]]; echo $?)"

echo "WARP NOTIFY TEST: $pass passed, ${#failures[@]} failed"
for f in ${failures[@]+"${failures[@]}"}; do echo "  FAIL $f"; done
[[ ${#failures[@]} -eq 0 ]]
