#!/bin/bash
# One run of dotfiles-tailnet-watchdog.timer, as root: when the tailnet stays down, restart tailscaled,
# then reboot. The host runs a root-owned copy of this file (docs/linux-native.md, Tailnet watchdog).
set -u

RESTART_AFTER=300      # seconds down before tailscaled is restarted, once per outage
REBOOT_AFTER=900       # seconds down before a reboot; doubles with each watchdog reboot in a row
REBOOT_AFTER_MAX=21600 # six hours
# What bash arithmetic reads as written: no leading zero (octal), nothing past 64 bits (it wraps).
number='^(0|[1-9][0-9]{0,9})$'

runtime=${RUNTIME_DIRECTORY:?is set by dotfiles-tailnet-watchdog.service} # the outage ends with the boot
state=${STATE_DIRECTORY:?is set by dotfiles-tailnet-watchdog.service}     # the reboot count outlives it

# Without these it cannot tell down from up, and a wrong "down" ends in a reboot.
for tool in tailscale jq timeout; do
  command -v "$tool" > /dev/null || { echo "$tool is not installed: nothing checked"; exit 0; }
done

# Uptime, not the date: a Pi has no clock battery, so the date jumps when time sync lands after boot.
uptime=${LINUX_UPTIME:-/proc/uptime}
now=
[[ -r $uptime ]] && read -r now _ < "$uptime"
now=${now%%.*}
[[ $now =~ $number ]] || { echo 'cannot read the uptime clock: nothing checked'; exit 0; }

# The time limit makes a tailscaled that hangs count as one that does not answer.
answer=$(timeout -k 5 20 tailscale status --json 2> /dev/null |
  jq -r '"\(.BackendState) \(.Self.Online == true)"' 2> /dev/null)
read -r backend online <<< "$answer"

kind=backend
peer=${TAILNET_WATCHDOG_PEER:-}
case $backend in
  Stopped | NeedsLogin | NeedsMachineAuth)
    # Someone ran `tailscale down`, or the node is signed out: the owner's to fix, not a reboot's.
    rm -f -- "$runtime/outage"
    echo "Tailscale is $backend: left alone, a reboot does not fix that"
    exit 0
    ;;
  Running)
    if [[ $online == true ]]; then
      if [[ -z $peer ]] ||
        timeout -k 5 20 tailscale ping --tsmp --c=1 --timeout=5s -- "$peer" >/dev/null 2>&1; then
        rm -f -- "$runtime/outage" "$state/reboots"
        exit 0
      fi
      kind=peer
      why='peer probe failed while Tailscale reports online'
    else
      why='no connection to the control plane'
    fi
    ;;
  '' | null) why='tailscaled does not answer' ;;
  *) why="Tailscale is $backend" ;;
esac

# The record: when the outage was first and last seen, and "yes" once tailscaled was restarted.
since= seen= restarted= previous_kind=
[[ -r $runtime/outage ]] && read -r since seen restarted previous_kind < "$runtime/outage"
# One outage is checks in a row that find the tailnet down. Time no check saw (the timer was stopped)
# is not outage time, so a gap longer than the restart wait, or a clock that went back, starts it over.
if ! [[ $since =~ $number && $seen =~ $number ]] ||
  [[ $kind != "$previous_kind" ]] ||
  ((since > seen || seen > now || now - seen > RESTART_AFTER)); then
  since=$now restarted=no
fi
down=$((now - since))

reboots=
[[ -r $state/reboots ]] && read -r reboots < "$state/reboots"
[[ $reboots =~ $number ]] || reboots=0
# 15, 30, 60 minutes and so on: a host that cannot get back online must not reboot in a loop.
wait=$REBOOT_AFTER
for ((i = 0; i < reboots && wait < REBOOT_AFTER_MAX; i++)); do
  wait=$((wait * 2))
done
((wait <= REBOOT_AFTER_MAX)) || wait=$REBOOT_AFTER_MAX

action=
next="reboot at $((wait / 60)) min"
if [[ $kind == peer ]]; then
  next="a peer failure alone cannot trigger a reboot"
fi
if [[ $kind == backend ]] && ((down >= wait)); then
  action=reboot next=rebooting
elif ((down < RESTART_AFTER)); then
  next="tailscaled restarts at $((RESTART_AFTER / 60)) min, $next"
elif [[ $restarted == yes ]]; then
  next="tailscaled was restarted, $next"
else
  action=restart restarted=yes next="restarting tailscaled, $next"
fi
# Saved before acting, so a restart that fails is still the one restart of this outage.
if ! echo "$since $now $restarted $kind" > "$runtime/outage"; then
  echo "cannot save the outage in $runtime: skipping this check's recovery action"
  exit 0
fi
echo "tailnet down for $((down / 60)) min ($why); $next"

case $action in
  reboot)
    # The reboot matters more than the count: a write that fails must not stop it.
    echo $((reboots + 1)) > "$state/reboots"
    systemctl reboot || {
      status=$?
      # No reboot was accepted. Keep the deadline due for the next check.
      echo "$reboots" > "$state/reboots"
      exit "$status"
    }
    ;;
  # --no-block: a slow restart must not hold up the next checks and open a gap in the outage.
  restart) systemctl --no-block restart tailscaled ;;
esac
