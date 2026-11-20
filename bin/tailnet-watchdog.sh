#!/bin/bash
# One run of dotfiles-tailnet-watchdog.timer, as root: when the tailnet stays down, restart tailscaled,
# then reboot. The host runs a root-owned copy of this file (docs/linux-native.md, Tailnet watchdog).
set -u

RESTART_AFTER=300      # seconds down before tailscaled is restarted, once per outage
REBOOT_AFTER=900       # seconds down before a reboot; doubles with each watchdog reboot in a row
REBOOT_AFTER_MAX=21600 # six hours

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
[[ $now =~ ^[0-9]+$ ]] || { echo 'cannot read the uptime clock: nothing checked'; exit 0; }

# The time limit makes a tailscaled that hangs count as one that does not answer.
answer=$(timeout 20 tailscale status --json 2> /dev/null |
  jq -r '"\(.BackendState) \(.Self.Online == true)"' 2> /dev/null)
read -r backend online <<< "$answer"

case $backend in
  Stopped | NeedsLogin | NeedsMachineAuth)
    # Someone ran `tailscale down`, or the node is signed out: the owner's to fix, not a reboot's.
    rm -f -- "$runtime/down-since" "$runtime/restarted"
    echo "Tailscale is $backend: left alone, a reboot does not fix that"
    exit 0
    ;;
  Running)
    if [[ $online == true ]]; then
      rm -f -- "$runtime/down-since" "$runtime/restarted" "$state/reboots"
      exit 0
    fi
    why='no connection to the control plane'
    ;;
  '' | null) why='tailscaled does not answer' ;;
  *) why="Tailscale is $backend" ;;
esac

since=
[[ -r $runtime/down-since ]] && read -r since < "$runtime/down-since"
if ! [[ $since =~ ^[0-9]+$ ]] || ((since > now)); then
  since=$now
  echo "$since" > "$runtime/down-since"
fi
down=$((now - since))

reboots=
[[ -r $state/reboots ]] && read -r reboots < "$state/reboots"
[[ $reboots =~ ^[0-9]+$ ]] || reboots=0
# 15, 30, 60 minutes and so on: a host that cannot get back online must not reboot in a loop.
wait=$REBOOT_AFTER
for ((i = 0; i < reboots && wait < REBOOT_AFTER_MAX; i++)); do
  wait=$((wait * 2))
done
((wait <= REBOOT_AFTER_MAX)) || wait=$REBOOT_AFTER_MAX

line="tailnet down for $((down / 60)) min ($why)"
if ((down >= wait)); then
  echo "$line; rebooting"
  # The reboot matters more than the count: a write that fails must not stop it.
  echo $((reboots + 1)) > "$state/reboots"
  systemctl reboot
elif ((down < RESTART_AFTER)); then
  echo "$line; tailscaled restarts at $((RESTART_AFTER / 60)) min, reboot at $((wait / 60)) min"
elif [[ -e $runtime/restarted ]]; then
  echo "$line; tailscaled was restarted, reboot at $((wait / 60)) min"
else
  echo "$line; restarting tailscaled, reboot at $((wait / 60)) min"
  : > "$runtime/restarted"
  systemctl restart tailscaled
fi
