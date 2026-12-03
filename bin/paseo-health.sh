#!/bin/bash
# One run of dotfiles-paseo-health.timer: restart a Paseo daemon that stays up but stops answering.
# Restart=always covers a daemon that exits; a stalled event loop keeps the process and port up, so
# clients time out and nothing brings it back (docs/linux-native.md, Paseo over Tailscale).
set -u

PROBE_TIMEOUT=20 # one client request that takes longer is one no client can use
FAILS=3          # checks in a row that must find it unanswered before the restart
# The count of failures in a row survives a failed run; a probe that answers clears it.
state=${XDG_STATE_HOME:-$HOME/.local/state}/dotfiles-paseo-health
failures=$state/failures

for tool in timeout jq systemctl; do
  command -v "$tool" > /dev/null || { echo "$tool is not installed: nothing checked"; exit 0; }
done
paseo=${PASEO_BIN:-$HOME/.local/bin/paseo}
[[ -x $paseo ]] || { echo "$paseo is not installed: nothing checked"; exit 0; }

# A service someone stopped on purpose is theirs: `systemctl --user stop paseo.service` is not an outage,
# and a service that is already starting again gets its RestartSec before this check counts anything.
active=$(systemctl --user is-active paseo.service 2>/dev/null) || active=
if [[ $active != active ]]; then
  rm -f -- "$failures"
  exit 0
fi

# `daemon status` answers from the supervisor and still exits 0 when the worker times out, so ask for a
# real request instead: `ls` exits 1 when no daemon answers it, and prints an array when one does.
answer=$(timeout -k 5 "$PROBE_TIMEOUT" "$paseo" ls --json 2> /dev/null | jq -e 'type == "array"' 2> /dev/null) || answer=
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
