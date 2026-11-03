#!/usr/bin/env bash
# Flag a pane as waiting, failed (error) or done.
# WezTerm: OSC 11 tint + SetUserVar (wezterm.lua colors the tab).
# iTerm2:  OSC 11 tint + Session Status (tab dot) + a datagram to the AutoLaunch daemon.
# Warp:    OSC 777 desktop notification only; it has no tint, user var or pane API (PARITY.md).
# Silent no-op elsewhere, so it is safe to call from hooks in any terminal.
#
# Usage: wezterm-notify waiting|error|done   (the pane this process runs in)
#        wezterm-notify clear <id>           (drop the tint; wezterm.lua / the daemon call this)
set -u
# wezterm.lua runs this from the GUI, whose PATH is minimal on macOS and lacks jq.
PATH=$PATH:/opt/homebrew/bin:/usr/local/bin
case "${1:-}" in waiting | error | done | clear) ;; *) exit 0 ;; esac

# Dark pane tints, one per kind; the tab colors they echo live in wezterm/lib/agent_status.lua
# and iterm2/lib/agent.py. Orange needs you, red failed, green finished.
tint() {
  case "$1" in
    waiting) printf '#4a3524' ;;
    error) printf '#4a2430' ;;
    done) printf '#24392a' ;;
  esac
}

# Inside tmux the pane belongs to tmux; WEZTERM_PANE is whatever the tmux server inherited, so
# following it would tint some other pane. A clear with an explicit id comes from the GUI instead.
# tmux stores the status (wsl/notify.sh); here only what the WezTerm Lua did on top of it.
if [[ -n ${TMUX:-} && -n ${TMUX_PANE:-} && -z ${2:-} ]]; then
  shared="$(dirname "$(realpath -- "${BASH_SOURCE[0]}")")/../wsl/notify.sh"
  bash "$shared" "$1" || exit $?
  [[ $1 == clear ]] && exit 0
  # Already in front of you (the active pane of a focused client): seen, so no flag at all.
  if tmux list-clients -F '#{client_flags} #{pane_id}' 2>/dev/null | grep -q "focused.* $TMUX_PANE\$"; then
    exec bash "$shared" clear
  fi
  # The pane-focus-in hook drops this tint again when you look at the pane.
  dim=$(tmux show-options -gv window-style 2>/dev/null || true)
  tmux set-option -p -t "$TMUX_PANE" window-style "${dim:+$dim,}bg=$(tint "$1")"
  tmux set-option -p -t "$TMUX_PANE" window-active-style "bg=$(tint "$1")"
  # A banner only when no window of this session is in front, like the WezTerm notification pass.
  # -t: this session's window only; another window must neither hide the banner nor get a copy.
  if ! tmux list-clients -t "$TMUX_PANE" -F '#{client_flags}' 2>/dev/null | grep -q focused; then
    case $1 in waiting) title='Agent is waiting' ;; error) title='Agent failed' ;; *) title='Agent finished' ;; esac
    body=$(tmux display-message -p -t "$TMUX_PANE" '#{?@bootstrap_repo_label,#{@bootstrap_repo_label},#{window_name}}' 2>/dev/null | tr -d ';\000-\037')
    ttys=$(tmux list-clients -t "$TMUX_PANE" -F '#{client_tty}' 2>/dev/null)
    # A detached session (its window was closed) still raises one banner, through another window.
    [[ -n $ttys ]] || ttys=$(tmux list-clients -F '#{client_tty}' 2>/dev/null | head -1)
    while read -r client_tty; do
      [[ -w $client_tty ]] && printf '\033]777;notify;%s;%s\033\\' "$title" "$body" > "$client_tty"
    done <<<"$ttys"
  fi
  exit 0
fi

iterm_session=${ITERM_SESSION_ID:-}
wez_pane=${2:-${WEZTERM_PANE:-}}
# opencode may pass the iTerm session id through WEZTERM_PANE.
[[ $wez_pane == *:* ]] && iterm_session=${iterm_session:-$wez_pane}
[[ $iterm_session == *:* ]] && iterm_session=${iterm_session#*:}
# A numeric pane id is WezTerm even if this process inherited ITERM_SESSION_ID.
[[ $wez_pane =~ ^[0-9]+$ ]] && iterm_session=
# Hooks capture stdout and have no tty of their own, so find the pane's tty on an ancestor.
# ITERM2_NOTIFY_TTY overrides the lookup (tests); set but unwritable means "no tty". Warp uses it too.
iterm_tty() {
  local pid=$$ line t ppid i
  if [[ -n ${ITERM2_NOTIFY_TTY+x} ]]; then
    [[ -w $ITERM2_NOTIFY_TTY ]] && printf '%s' "$ITERM2_NOTIFY_TTY"
    return 0
  fi
  for ((i = 0; i < 32 && pid > 1; i++)); do
    line=$(ps -o tty= -o ppid= -p "$pid" 2>/dev/null) || return 0
    read -r t ppid <<<"$line"
    if [[ $t == ttys* && -w /dev/$t ]]; then
      printf '/dev/%s' "$t"
      return 0
    fi
    [[ $ppid =~ ^[0-9]+$ ]] || return 0
    pid=$ppid
  done
}

iterm_flag() {
  local sock payload ts tty status delivered
  sock=${ITERM2_NOTIFY_SOCK:-$HOME/Library/Application Support/iTerm2/agent-notify.sock}
  ts=$(date +%s)
  payload=$(python3 -I -c 'import json,sys; print(json.dumps({"verb":sys.argv[1],"session":sys.argv[2],"ts":int(sys.argv[3])}))' "$1" "$2" "$ts")
  # Exit 0 only when the daemon took the datagram; a stale socket file refuses it.
  delivered=0
  if [[ -S $sock ]] && python3 -I -c 'import socket,sys
s=socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
try:
    s.sendto(sys.argv[1].encode(), sys.argv[2])
except OSError:
    sys.exit(1)
' "$payload" "$sock" 2>/dev/null; then
    delivered=1
  fi
  # Our ancestor's tty is only this pane; an event aimed at another session gets the datagram only.
  [[ $3 == self ]] || return 0
  tty=$(iterm_tty)
  [[ -n $tty ]] || return 0
  # agent_status (kind:ts, as parse_status reads it) lets the daemon rebuild after lost datagrams.
  status=
  [[ $1 == clear ]] || status="$1:$ts"
  {
    # Paint only when the daemon is down: it owns the paint and marks the focused pane seen,
    # so a tty tint written alongside it would stay stale on that pane.
    ((delivered)) || case "$1" in
      waiting)
        printf '\e]11;%s\e\\' "$(tint waiting)"
        printf '\e]21337;status=Waiting;indicator=#f5a142;status-color=#f5a142\a'
        printf '\e]1337;RequestAttention=once\a'
        ;;
      error)
        printf '\e]11;%s\e\\' "$(tint error)"
        printf '\e]21337;status=Failed;indicator=#f38ba8;status-color=#f38ba8\a'
        printf '\e]1337;RequestAttention=once\a'
        ;;
      done)
        printf '\e]11;%s\e\\' "$(tint done)"
        printf '\e]21337;status=Done;indicator=#a6e3a1;status-color=#a6e3a1\a'
        ;;
      clear)
        printf '\e]111\e\\'
        printf '\e]21337;status=;indicator=;status-color=\a'
        printf '\e]1337;RequestAttention=no\a'
        ;;
    esac
    printf '\e]1337;SetUserVar=agent_status=%s\a' "$(printf '%s' "$status" | base64)"
  } 2>/dev/null >"$tty"
}

if [[ -n $iterm_session ]]; then
  # An explicit id that is not our own session names some other pane.
  target=self
  explicit=${2:-}
  own=${ITERM_SESSION_ID:-}
  [[ -n $explicit && ${explicit#*:} != "${own#*:}" ]] && target=other
  iterm_flag "$1" "$iterm_session" "$target"
  exit 0
fi

# Warp parses OSC 777 (rxvt notify) and nothing else this script sends, so there is no tint to
# clear. Warp's own Notifications setting decides whether it is shown.
if [[ -z $wez_pane && ${TERM_PROGRAM:-} == WarpTerminal ]]; then
  [[ $1 == clear ]] && exit 0
  tty=$(iterm_tty)
  [[ -n $tty ]] || exit 0
  case "$1" in
    waiting) title='Agent waiting' ;;
    error) title='Agent failed' ;;
    done) title='Agent done' ;;
  esac
  printf '\e]777;notify;%s;%s\a' "$title" "${PWD##*/}" 2>/dev/null >"$tty"
  exit 0
fi

[[ -n $wez_pane ]] || exit 0

# A WSL pane is owned by the native GUI, not a Unix mux server. ConPTY cannot
# carry SetUserVar reliably; share the same status record as notify.ps1.
if [[ -n ${WEZTERM_WSL_BRIDGE:-} && -n ${WEZTERM_AGENT_STATUS_DIR:-} ]]; then
  exec python3 "$WEZTERM_WSL_BRIDGE" notify "$1" "$wez_pane"
fi

wez=/Applications/WezTerm.app/Contents/MacOS/wezterm
command -v wezterm >/dev/null && wez=wezterm

# Pane ids from WEZTERM_PANE belong to the mux server, so the CLI must talk to that server. Inside
# a pane WEZTERM_UNIX_SOCKET already names it. Run from the GUI the variable is unset or points
# at the GUI's own gui-sock-*, which numbers panes differently, so use the mux socket instead.
mux_sock=${WEZTERM_NOTIFY_MUX_SOCK:-$HOME/.local/share/wezterm/sock}
case "${WEZTERM_UNIX_SOCKET:-}" in
  "" | */gui-sock-*) [[ -S $mux_sock ]] && export WEZTERM_UNIX_SOCKET=$mux_sock ;;
esac

tty=$("$wez" cli list --format json 2>/dev/null \
  | jq -r --argjson p "$wez_pane" '.[] | select(.pane_id == $p) | .tty_name')
[[ -w $tty ]] || exit 0

# OSC 11 sets the pane's default background; OSC 111 restores it. Only apps that paint the
# default background tint.
if [[ $1 == clear ]]; then
  printf '\e]111\e\\' > "$tty"
  exit 0
fi
printf '\e]11;%s\e\\' "$(tint "$1")" > "$tty"

# The GUI numbers mux panes differently from the server and the CLI. Publish the CLI's id so
# wezterm.lua can pass the right one to "clear". Sent first: the status var is what triggers it.
printf '\e]1337;SetUserVar=agent_pane=%s\e\\' "$(printf '%s' "$wez_pane" | base64)" > "$tty"
# The timestamp makes every event a new value, so a repeat of the same state re-flags the tab.
value=$(printf '%s:%s' "$1" "$(date +%s)" | base64)
printf '\e]1337;SetUserVar=agent_status=%s\e\\' "$value" > "$tty"
