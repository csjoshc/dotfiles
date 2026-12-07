#!/usr/bin/env bash
# Dual-mode wezterm-notify: the iTerm path sends a datagram and writes OSC to the pane tty.
# Every iTerm-mode call pins ITERM2_NOTIFY_TTY to a temp file so nothing reaches a real pane.
set -u
here=$(cd "$(dirname "$0")" && pwd)
repo=$(cd "$here/../.." && pwd)
notify=$repo/bin/notify-wezterm.sh
pass=0
failures=()
check() {
  if [[ $2 -eq 0 ]]; then pass=$((pass + 1)); else failures+=("$1"); fi
}

tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
sock=$tmp/agent-notify.sock
tty=$tmp/tty
# Dark tints unless a check writes the appearance file; your own mode must not change results.
export XDG_STATE_HOME=$tmp/state
# Hooks have no tty; the WezTerm branch must not find a live mux either.
export WEZTERM_UNIX_SOCKET=$tmp/no-mux.sock WEZTERM_NOTIFY_MUX_SOCK=$tmp/no-mux.sock

# A loaded host can take over a second to start the fake daemon; if notify.sh ran before the
# socket existed it would paint the tty itself and the delivered checks would fail. Only a hung
# listener should miss this bound.
wait_for_socket() {
  for _ in $(seq 1 200); do [[ -S $1 ]] && return 0; sleep 0.05; done
  echo "fake daemon never bound $1" >&2
}

uservar() { # decode the last SetUserVar=agent_status payload in $1
  python3 - "$1" <<'PY'
import base64, re, sys
data = open(sys.argv[1], "rb").read().decode()
found = re.findall(r"\x1b\]1337;SetUserVar=agent_status=([A-Za-z0-9+/=]*)\x07", data)
print(base64.b64decode(found[-1]).decode() if found else "<none>")
PY
}

python3 - "$sock" "$tmp/got" <<'PY' &
import os, socket, sys
path, dest = sys.argv[1], sys.argv[2]
try:
    os.unlink(path)
except FileNotFoundError:
    pass
s = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
s.bind(path)
s.settimeout(10)
try:
    data, _ = s.recvfrom(4096)
    open(dest, "wb").write(data)
except socket.timeout:
    open(dest, "wb").write(b"")
PY
listener=$!
wait_for_socket "$sock"

# Logs each python3 start; on PATH only for the counted calls, not this suite's own helpers.
mkdir -p "$tmp/bin"
printf '#!/bin/sh\necho x >>"%s"\nexec "%s" "$@"\n' "$tmp/py.log" "$(command -v python3)" >"$tmp/bin/python3"
chmod +x "$tmp/bin/python3"
: >"$tty" && : >"$tmp/py.log"
out=$(PATH=$tmp/bin:$PATH ITERM_SESSION_ID='w0t1p0:ABC' ITERM2_NOTIFY_SOCK=$sock ITERM2_NOTIFY_TTY=$tty "$notify" waiting)
check "iTerm mode keeps stdout empty" "$([[ -z $out ]]; echo $?)"
check "a delivered event starts one python3" "$([[ $(wc -l <"$tmp/py.log") -eq 1 ]]; echo $?)"
wait $listener 2>/dev/null || true
check "datagram names the session" "$(python3 -c 'import json,sys; d=json.load(open(sys.argv[1])); assert d["verb"]=="waiting" and d["session"]=="ABC" and d["ts"]>0' "$tmp/got"; echo $?)"
ts=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["ts"])' "$tmp/got" 2>/dev/null)
check "SetUserVar agent_status matches the datagram" "$([[ $(uservar "$tty") == "waiting:$ts" ]]; echo $?)"
# With the daemon up it owns the paint; a tty tint here would go stale on the focused pane.
check "delivered datagram: no tint on the tty" "$(! grep -q $'\e]11;' "$tty"; echo $?)"
check "delivered datagram: no session status on the tty" "$(! grep -q $'\e]21337' "$tty"; echo $?)"
check "delivered datagram: no attention request on the tty" "$(! grep -q 'RequestAttention' "$tty"; echo $?)"

# Hooks run with the project as cwd; a json.py or socket.py there must not be imported.
planted=$tmp/planted && mkdir -p "$planted"
for mod in json socket; do
  printf 'open("%s", "w").write("ran")\nraise SystemExit(7)\n' "$tmp/hijacked-$mod" >"$planted/$mod.py"
done
sock2=$tmp/planted.sock
python3 -I - "$sock2" "$tmp/got2" <<'PY2' &
import socket, sys
s = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
s.bind(sys.argv[1])
s.settimeout(10)
try:
    open(sys.argv[2], "wb").write(s.recvfrom(4096)[0])
except socket.timeout:
    open(sys.argv[2], "wb").write(b"")
PY2
listener2=$!
wait_for_socket "$sock2"
(cd "$planted" && ITERM_SESSION_ID='w0t1p0:ABC' ITERM2_NOTIFY_SOCK=$sock2 ITERM2_NOTIFY_TTY=$tty "$notify" waiting >/dev/null 2>&1)
wait $listener2 2>/dev/null || true
check "a json.py or socket.py in cwd is never run" "$([[ ! -e $tmp/hijacked-json && ! -e $tmp/hijacked-socket ]]; echo $?)"
check "and the datagram still arrives" "$(python3 -I -c 'import json,sys; assert json.load(open(sys.argv[1]))["verb"]=="waiting"' "$tmp/got2" 2>/dev/null; echo $?)"

: >"$tty" && : >"$tmp/py.log"
PATH=$tmp/bin:$PATH ITERM_SESSION_ID='w0t1p0:ABC' ITERM2_NOTIFY_SOCK=$tmp/missing.sock ITERM2_NOTIFY_TTY=$tty "$notify" waiting >/dev/null
check "no daemon socket starts no python3" "$([[ $(wc -l <"$tmp/py.log") -eq 0 ]]; echo $?)"
check "no daemon: waiting OSC 11 tint reaches the tty" "$(grep -q $'\e]11;#4a3524' "$tty"; echo $?)"
check "no daemon: waiting session status reaches the tty" "$(grep -q 'status=Waiting' "$tty"; echo $?)"
check "no daemon: waiting requests attention" "$(grep -q 'RequestAttention=once' "$tty"; echo $?)"
check "no daemon: waiting SetUserVar still written" "$([[ $(uservar "$tty") =~ ^waiting:[0-9]+$ ]]; echo $?)"

# A stale socket file with no listener must count as undelivered.
python3 -c 'import socket,sys; s=socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM); s.bind(sys.argv[1])' "$tmp/dead.sock"
: >"$tty"
ITERM_SESSION_ID='w0t1p0:ABC' ITERM2_NOTIFY_SOCK=$tmp/dead.sock ITERM2_NOTIFY_TTY=$tty "$notify" waiting >/dev/null
check "dead socket falls back to the tty tint" "$(grep -q $'\e]11;#4a3524' "$tty"; echo $?)"

mkdir -p "$XDG_STATE_HOME/dotfiles" && echo light >"$XDG_STATE_HOME/dotfiles/appearance"
: >"$tty"
ITERM_SESSION_ID='w0t1p0:ABC' ITERM2_NOTIFY_SOCK=$tmp/missing.sock ITERM2_NOTIFY_TTY=$tty "$notify" waiting >/dev/null
check "light mode: waiting takes the light tint" "$(grep -q $'\e]11;#f8e0c8' "$tty"; echo $?)"
rm "$XDG_STATE_HOME/dotfiles/appearance"

: >"$tty"
out=$(ITERM_SESSION_ID='w0t1p0:ABC' ITERM2_NOTIFY_SOCK=$tmp/missing.sock ITERM2_NOTIFY_TTY=$tty "$notify" 'done')
check "done tints the tty green without a daemon" "$(grep -q $'\e]11;#24392a' "$tty"; echo $?)"
check "done sets green indicator" "$(grep -q '#a6e3a1' "$tty"; echo $?)"
check "done SetUserVar is done:<ts>" "$([[ $(uservar "$tty") =~ ^done:[0-9]+$ ]]; echo $?)"
check "done keeps stdout empty" "$([[ -z $out ]]; echo $?)"

: >"$tty"
ITERM_SESSION_ID='w0t1p0:ABC' ITERM2_NOTIFY_SOCK=$tmp/missing.sock ITERM2_NOTIFY_TTY=$tty "$notify" error >/dev/null
check "error tints the tty red without a daemon" "$(grep -q $'\e]11;#4a2430' "$tty"; echo $?)"
check "error sets red indicator" "$(grep -q 'status=Failed;indicator=#f38ba8' "$tty"; echo $?)"
check "error requests attention" "$(grep -q 'RequestAttention=once' "$tty"; echo $?)"
check "error SetUserVar is error:<ts>" "$([[ $(uservar "$tty") =~ ^error:[0-9]+$ ]]; echo $?)"

: >"$tty"
ITERM_SESSION_ID='w0t1p0:ABC' ITERM2_NOTIFY_SOCK=$tmp/missing.sock ITERM2_NOTIFY_TTY=$tty "$notify" clear >/dev/null
check "clear restores background" "$(grep -q $'\e]111' "$tty"; echo $?)"
check "clear drops status" "$(grep -q 'status=;' "$tty"; echo $?)"
check "clear empties agent_status" "$([[ -z $(uservar "$tty") ]]; echo $?)"

# The daemon or another pane may clear a different session; our own tty is the wrong pane.
: >"$tty"
ITERM_SESSION_ID='w0t1p0:ABC' ITERM2_NOTIFY_SOCK=$tmp/missing.sock ITERM2_NOTIFY_TTY=$tty "$notify" clear 'w0t2p0:OTHER' >/dev/null
check "clearing another session leaves this tty alone" "$([[ ! -s $tty ]]; echo $?)"

rc=$(ITERM_SESSION_ID='w0t1p0:ABC' ITERM2_NOTIFY_SOCK=$tmp/missing.sock ITERM2_NOTIFY_TTY=$tmp/absent/tty "$notify" waiting >/dev/null 2>&1; echo $?)
check "no tty exits 0" "$([[ $rc -eq 0 ]]; echo $?)"
check "no tty creates nothing" "$([[ ! -e $tmp/absent ]]; echo $?)"

out=$(env -u ITERM_SESSION_ID -u WEZTERM_PANE "$notify" waiting)
check "no pane is a silent no-op" "$([[ -z $out ]]; echo $?)"
rc=$("$notify" bogus; echo $?)
check "unknown verb exits 0" "$([[ $rc -eq 0 ]]; echo $?)"

: >"$tty"
out=$(ITERM_SESSION_ID='w0t1p0:ABC' WEZTERM_PANE=42 ITERM2_NOTIFY_SOCK=$tmp/missing.sock ITERM2_NOTIFY_TTY=$tty "$notify" waiting)
check "numeric WezTerm pane wins over inherited ITERM_SESSION_ID" "$([[ -z $out && ! -s $tty ]]; echo $?)"

echo "ITERM2 NOTIFY TEST: $pass passed, ${#failures[@]} failed"
for f in ${failures[@]+"${failures[@]}"}; do echo "  FAIL $f"; done
[[ ${#failures[@]} -eq 0 ]]
