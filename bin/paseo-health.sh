#!/bin/bash
# One run of dotfiles-paseo-health.timer: restart a Paseo daemon that stays up but stops answering.
# Restart=always covers a daemon that exits; a stalled event loop keeps the process and port up, so
# clients time out and nothing brings it back (docs/linux-native.md, Paseo over Tailscale).
set -u

PROBE_TIMEOUT=20 # one request that takes longer is one no client can use
FAILS=10         # checks in a row before the restart: a busy host must not cost every live session
GRACE=120        # seconds after a start in which a failure is warm-up, not a stall
# The count of failures in a row survives a failed run; a probe that answers clears it.
state=${XDG_STATE_HOME:-$HOME/.local/state}/dotfiles-paseo-health
failures=$state/failures

for tool in curl jq systemctl timeout; do
  command -v "$tool" > /dev/null || { echo "$tool is not installed: nothing checked"; exit 0; }
done

# A service someone stopped on purpose is theirs: `systemctl --user stop paseo.service` is not an outage,
# and a service that is already starting again gets its RestartSec before this check counts anything.
active=$(systemctl --user is-active paseo.service 2>/dev/null) || active=
if [[ $active != active ]]; then
  rm -f -- "$failures"
  exit 0
fi

# A daemon a restart just brought back has served no client yet: judge it once it has warmed up.
# The monotonic clock, not the date: a Pi has no clock battery (bin/tailnet-watchdog.sh).
number='^[0-9]{1,19}$'
started=$(systemctl --user show paseo.service -p ActiveEnterTimestampMonotonic --value 2>/dev/null) || started=
uptime=${LINUX_UPTIME:-/proc/uptime}
now=
[[ -r $uptime ]] && read -r now _ < "$uptime"
now=${now%%.*}
if [[ $started =~ $number && $now =~ $number ]] && ((now - started / 1000000 < GRACE)); then
  exit 0
fi

config=${PASEO_CONFIG:-$HOME/.paseo/config.json}
listen=$(jq -r '.daemon.listen // empty | tostring' "$config" 2>/dev/null) || listen=
if [[ -z $listen ]]; then
  echo "no daemon.listen in $config: nothing checked"
  exit 0
fi
# `${paseo ls}` costs seconds of CPU before it asks the daemon anything, and it is what a loaded host
# starves. The daemon's own listener answers in milliseconds, and only its event loop can reply: the
# kernel accepts a connection for a wedged process (the 2026-12-02 stall kept its port and answered nothing).
case $listen in
  :*) listen=127.0.0.1$listen ;;
  0.0.0.0:*) listen=127.0.0.1:${listen#0.0.0.0:} ;;
  \[::\]:*) listen="[::1]:${listen#\[::\]:}" ;;
esac
answer=$(timeout -k 5 "$PROBE_TIMEOUT" curl --silent --show-error --output /dev/null \
  --write-out '%{http_code}' --max-time "$PROBE_TIMEOUT" "http://$listen/" 2> /dev/null) || answer=
# Any HTTP status answers, a 404 and a 401 included: the event loop ran far enough to reply.
[[ $answer =~ ^[1-5][0-9][0-9]$ ]] || answer=
if [[ -n $answer ]]; then
  rm -f -- "$failures"
  exit 0
fi

count=0
[[ -r $failures ]] && read -r count < "$failures"
[[ $count =~ ^[0-9]{1,3}$ ]] || count=0
count=$((count + 1))
mkdir -p -- "$state" || { echo "cannot save the failure count in $state: skipping this check's restart"; exit 0; }
echo "$count" > "$failures" || { echo "cannot save the failure count in $failures: skipping this check's restart"; exit 0; }

if ((count < FAILS)); then
  echo "Paseo did not answer within ${PROBE_TIMEOUT}s ($count of $FAILS); the next check asks again"
  exit 0
fi

rm -f -- "$failures"
echo "Paseo did not answer within ${PROBE_TIMEOUT}s on $FAILS checks in a row: restarting paseo.service"
# --no-block: the stop of a daemon that ignores SIGTERM must not hold up this run; TimeoutStopSec
# ends that daemon, and the next check tests the daemon that replaces it.
systemctl --user --no-block restart paseo.service
