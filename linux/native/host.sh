# shellcheck shell=bash

NATIVE_USER_UNIT_DIR=${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user
NATIVE_PASEO_UNIT=paseo.service
NATIVE_PASEO_MARKER='# Managed by dotfiles native Linux bootstrap'
# Root-owned copies installed by hand (docs/linux-native.md, Tailnet watchdog); tests move the root.
NATIVE_WATCHDOG=dotfiles-tailnet-watchdog
NATIVE_WATCHDOG_BIN=${LINUX_ROOT:-}/usr/local/sbin/$NATIVE_WATCHDOG
NATIVE_SYSTEM_UNIT_DIR=${LINUX_ROOT:-}/etc/systemd/system
# The deadman switch (docs/linux-native.md), in install order: repo file|root-owned copy|what puts
# the copy in effect|a warning about that. The row prints these commands, and a test holds the
# documented install blocks to the same list. The watchdog is last: it is installed at the board.
NATIVE_DEADMAN=dotfiles-deadman
NATIVE_DEADMAN_FILES=(
  "config/sysctl.d/90-$NATIVE_DEADMAN.conf|/etc/sysctl.d/90-$NATIVE_DEADMAN.conf|sudo sysctl --system|"
  "config/systemd/zram-generator.conf.d/$NATIVE_DEADMAN.conf|/etc/systemd/zram-generator.conf.d/$NATIVE_DEADMAN.conf|sudo systemctl daemon-reload && sudo systemctl restart systemd-zram-setup@zram0.service|the restart empties the device first, so what was swapped out returns to RAM"
  "config/systemd/system/user-.slice.d/$NATIVE_DEADMAN.conf|/etc/systemd/system/user-.slice.d/$NATIVE_DEADMAN.conf|sudo systemctl daemon-reload|"
  "config/apt/apt.conf.d/52$NATIVE_DEADMAN|/etc/apt/apt.conf.d/52$NATIVE_DEADMAN||"
  "config/systemd/system.conf.d/$NATIVE_DEADMAN.conf|/etc/systemd/system.conf.d/$NATIVE_DEADMAN.conf|sudo systemctl daemon-reexec|only at the board after drill step 7, never over the tailnet"
)

native_paseo_installed() {
  # A saved daemon configuration opts this account into starting Paseo.
  [[ -f $HOME/.paseo/config.json && -x $HOME/.local/bin/paseo ]]
}

# Restart=always: the daemon also exits 0 (`paseo daemon stop`, a worker that ends cleanly).
# OOMPolicy=continue: one agent killed for memory must not stop the daemon and its other terminals.
# OOMScoreAdjust: Paseo is how its clients reach a remote host, so the kernel must pick it last.
# Every process it starts inherits the score, agents included; the slice's own cap still kills one.
# TimeoutStopSec: a stalled daemon never runs its SIGTERM handler, and must not hold up its own restart.
# StartLimit: three restarts in 30 minutes, then systemd leaves it failed for a human, so a host that
# keeps the daemon unanswering cannot loop restarts and end every session under it each time.
native_paseo_unit_text() {
  local node_dir
  node_dir=$(command -v node) || return
  node_dir=${node_dir%/*}
  node_dir=${node_dir//%/%%}
  node_dir=${node_dir//\\/\\\\}
  node_dir=${node_dir//\"/\\\"}
  cat <<EOF
$NATIVE_PASEO_MARKER
[Unit]
Description=Paseo daemon
StartLimitIntervalSec=1800
StartLimitBurst=3

[Service]
Environment="PATH=%h/.local/bin:$node_dir:/usr/local/bin:/usr/bin:/bin"
ExecStart=%h/.local/bin/paseo daemon run
Restart=always
RestartSec=10s
TimeoutStopSec=20s
OOMPolicy=continue
OOMScoreAdjust=-900

[Install]
WantedBy=default.target
EOF
}

native_has_systemd() {
  [[ -d ${LINUX_SYSTEMD_DIR:-/run/systemd/system} ]]
}

native_user_unit_status() {
  local unit=$1 enabled active failed=0
  enabled=$(systemctl --user is-enabled "$unit" 2>/dev/null) || :
  active=$(systemctl --user is-active "$unit" 2>/dev/null) || :
  if [[ $enabled != enabled ]]; then
    printf 'DRIFT    %s is not enabled; inspect with systemctl --user status %s\n' "$unit" "$unit"
    failed=1
  fi
  if [[ $active != active ]]; then
    printf 'FAIL     %s is %s; inspect with systemctl --user status %s\n' "$unit" "${active:-unknown}" "$unit"
    failed=1
  fi
  return "$failed"
}

native_linger_status() {
  local user linger
  user=$(id -un) || return
  if ! linger=$(loginctl show-user "$user" -p Linger 2>/dev/null); then
    printf 'WARN     cannot read linger; inspect with loginctl show-user %s -p Linger\n' "$user"
    return 1
  fi
  if [[ $linger != Linger=yes ]]; then
    printf 'DRIFT    Linger is off; run loginctl enable-linger %s\n' "$user"
    return 1
  fi
}

native_paseo_status() {
  native_has_systemd || return 0
  local unit="$NATIVE_USER_UNIT_DIR/$NATIVE_PASEO_UNIT" expected failed=0
  if [[ ! -f $unit ]]; then
    printf 'MISSING  %s; run dt setup --no-packages --no-sync\n' "$unit"
    failed=1
  elif [[ ! -L $unit && $(head -n 1 "$unit") == "$NATIVE_PASEO_MARKER" ]]; then
    if ! expected=$( { linux_runtime_path && native_paseo_unit_text; } 2>/dev/null); then
      printf 'WARN     cannot resolve Node for %s; inspect with command -v node\n' "$unit"
      failed=1
    elif ! cmp -s "$unit" <(printf '%s\n' "$expected"); then
      printf 'DRIFT    %s differs from setup; run dt setup --no-packages --no-sync\n' "$unit"
      failed=1
    fi
  fi
  native_user_unit_status "$NATIVE_PASEO_UNIT" || failed=1
  native_linger_status || failed=1
  return "$failed"
}

native_rex_status() {
  native_has_systemd || return 0
  local failed=0
  native_user_unit_status rex.socket || failed=1
  native_rex_restart_status || failed=1
  native_linger_status || failed=1
  return "$failed"
}

# Rex writes rex.service itself, so this only reports a policy that leaves a failed server down.
native_rex_restart_status() {
  local props restart
  props=$'\n'$(systemctl --user show rex.service -p LoadState -p Restart 2>/dev/null)$'\n' || return 0
  # systemd answers Restart=no for a unit it has not loaded.
  [[ $props == *$'\n'LoadState=loaded$'\n'* && $props == *$'\n'Restart=* ]] || return 0
  restart=${props#*$'\n'Restart=}
  restart=${restart%%$'\n'*}
  case $restart in
    on-failure|always) return 0 ;;
  esac
  printf 'DRIFT    rex.service has Restart=%s and stays down after a failure; run rex server install\n' "$restart"
  return 1
}

native_watchdog_installed() {
  # Installing the timer's unit file opts this host into the watchdog row.
  [[ -f $NATIVE_SYSTEM_UNIT_DIR/$NATIVE_WATCHDOG.timer || -L $NATIVE_SYSTEM_UNIT_DIR/$NATIVE_WATCHDOG.timer ]]
}

# Root uses the installed copy, never the checkout: a pull leaves it stale until it is installed again.
# $1 is the options of the install command that repairs it.
native_root_copy_status() {
  local options=$1 source=$2 copy=$3 after=${4:-} prefix=${5:-run} metadata problem="is not a copy of $2"
  # cmp follows a link, and a link into the checkout is a file the login account can write.
  if [[ -L $copy ]]; then
    problem='is a link, and root must use a copy the login account cannot write'
  elif [[ -f $copy ]] && cmp -s -- "$REPO/$source" "$copy"; then
    metadata=$(stat -c '%u:%a' -- "$copy") || metadata=
    if [[ $metadata =~ ^0:([0-7]{1,4})$ ]] && (( (8#${BASH_REMATCH[1]} & 022) == 0 )); then
      if [[ $options != '-m 0755' ]] || (( (8#${BASH_REMATCH[1]} & 0100) != 0 )); then
        return 0
      fi
      problem='must be executable by root'
    else
      problem='must be owned by root and not writable by group or others'
    fi
  fi
  printf 'DRIFT    %s %s; %s sudo install %s %s %s%s\n' \
    "$copy" "$problem" "$prefix" "$options" "$REPO/$source" "$copy" "$after"
  return 1
}

native_watchdog_status() {
  native_has_systemd || return 0
  local unit timer=$NATIVE_WATCHDOG.timer failed=0
  native_root_copy_status '-m 0755' bin/tailnet-watchdog.sh "$NATIVE_WATCHDOG_BIN" || failed=1
  for unit in "$NATIVE_WATCHDOG.service" "$timer"; do
    native_root_copy_status '-m 0644' "config/systemd/system/$unit" "$NATIVE_SYSTEM_UNIT_DIR/$unit" \
      ' && sudo systemctl daemon-reload' || failed=1
  done
  if [[ $(systemctl is-enabled "$timer" 2>/dev/null) != enabled || $(systemctl is-active "$timer" 2>/dev/null) != active ]]; then
    printf 'DRIFT    %s is not enabled and active; run sudo systemctl enable --now %s\n' "$timer" "$timer"
    failed=1
  fi
  return "$failed"
}

native_deadman_installed() {
  # One installed file opts this host into the row, so a half-applied host shows what is left.
  local entry copy
  for entry in "${NATIVE_DEADMAN_FILES[@]}"; do
    IFS='|' read -r _ copy _ <<< "$entry"
    [[ -e ${LINUX_ROOT:-}$copy || -L ${LINUX_ROOT:-}$copy ]] && return 0
  done
  return 1
}

native_deadman_zram_generator() {
  [[ -x ${LINUX_ROOT:-}/usr/lib/systemd/system-generators/zram-generator ]] && return 0
  printf 'MISSING  systemd-zram-generator; run sudo apt-get install -y systemd-zram-generator\n'
  return 1
}

# What an installed file must have changed on the running system; $2 is the repair instruction, including any safety condition.
native_deadman_effect() {
  local source=$1 apply=$2 root=${LINUX_ROOT:-} value other slice missing=
  case $source in
    */system.conf.d/*)
      value=$(systemctl show -p RuntimeWatchdogUSec --value 2>/dev/null) || value=
      case $value in
        ''|0|infinity)
          printf 'DRIFT    PID 1 pings no hardware watchdog (RuntimeWatchdogUSec=%s); %s\n' "${value:-unknown}" "$apply"
          return 1
          ;;
      esac
      # systemd reports the interval it was given even when there is no device, or none it could arm.
      if [[ ! -e $root/dev/watchdog0 ]]; then
        printf 'FAIL     no watchdog device at %s, so a hang does not reset this machine; inspect with journalctl -k -b -g watchdog\n' \
          "$root/dev/watchdog0"
        return 1
      fi
      value=
      [[ -r $root/sys/class/watchdog/watchdog0/state ]] && read -r value < "$root/sys/class/watchdog/watchdog0/state"
      [[ $value == active ]] && return 0
      printf "FAIL     the watchdog at %s is %s, so a hang does not reset this machine; inspect with journalctl -b -g 'hardware watchdog'\n" \
        "$root/dev/watchdog0" "${value:-in an unknown state}"
      ;;
    */sysctl.d/*)
      value= other=
      [[ -r $root/proc/sys/kernel/panic ]] && read -r value < "$root/proc/sys/kernel/panic"
      [[ -r $root/proc/sys/kernel/panic_on_oops ]] && read -r other < "$root/proc/sys/kernel/panic_on_oops"
      [[ $value =~ ^[1-9][0-9]*$ && $other == 1 ]] && return 0
      printf 'DRIFT    a kernel panic or oops does not reboot this machine (kernel.panic=%s, kernel.panic_on_oops=%s); %s\n' \
        "${value:-unknown}" "${other:-unknown}" "$apply"
      ;;
    */zram-generator.conf.d/*)
      native_deadman_zram_generator || return 1
      grep -q '^/dev/zram0[[:space:]]' "$root/proc/swaps" 2>/dev/null && return 0
      printf 'DRIFT    /dev/zram0 is not active swap; %s\n' "$apply"
      ;;
    */user-.slice.d/*)
      # The cgroup, not what systemd was told: a kernel without the memory controller has no such file.
      # PID 1 sits in init.scope at the top of systemd's tree, which is below the top in some containers.
      slice=
      [[ -r $root/proc/1/cgroup ]] && IFS=: read -r _ _ slice < "$root/proc/1/cgroup"
      slice=$root/sys/fs/cgroup${slice%/init.scope}/user.slice/user-$(id -u).slice
      value= other=
      [[ -r $slice/memory.max ]] && read -r value < "$slice/memory.max"
      [[ -r $slice/memory.swap.max ]] && read -r other < "$slice/memory.swap.max"
      [[ $value =~ ^[0-9]+$ && $other =~ ^[0-9]+$ ]] && return 0
      if [[ -z $value ]]; then
        printf 'FAIL     %s has no memory controller, so its cap does nothing; inspect with cat /sys/fs/cgroup/cgroup.controllers /proc/cmdline\n' \
          "${slice##*/}"
        return 1
      fi
      printf 'DRIFT    %s has no memory cap (memory.max=%s, memory.swap.max=%s); %s\n' \
        "${slice##*/}" "$value" "${other:-unknown}" "$apply"
      ;;
    */apt.conf.d/*)
      # A file that sorts later can override the setting or clear the list: read apt's result.
      if ! value=$'\n'$(apt-config dump 2>/dev/null)$'\n'; then
        printf 'WARN     cannot read the apt configuration; inspect with apt-config dump\n'
        return 1
      fi
      if [[ $value != *$'\n''Unattended-Upgrade::Automatic-Reboot "false";'$'\n'* ]]; then
        printf 'DRIFT    unattended upgrades may reboot this machine: another apt file sets Automatic-Reboot; inspect with grep -rn Automatic-Reboot /etc/apt/apt.conf.d\n'
        return 1
      fi
      while read -r other; do
        # A list entry is a line such as "linux-image-";
        [[ $other == \"*\"\; ]] || continue
        [[ $value == *$'\n'"Unattended-Upgrade::Package-Blacklist:: $other"$'\n'* ]] || missing+=" ${other%;}"
      done < "$REPO/$source"
      [[ -z $missing ]] && return 0
      printf 'DRIFT    unattended upgrades do not hold back%s: another apt file clears the list; inspect with grep -rn Package-Blacklist /etc/apt/apt.conf.d\n' \
        "$missing"
      ;;
  esac
  return 1
}

# A node whose key expires drops off the tailnet, and the tailnet watchdog leaves that node alone.
native_deadman_key_status() {
  local expiry
  linux_command tailscale || return 0
  # A key without an expiry has no KeyExpiry field; the zero date would mean the same.
  expiry=$(tailscale status --json 2>/dev/null |
    jq -r '.Self.KeyExpiry | strings | select(startswith("0001-") | not)' 2>/dev/null) || return 0
  [[ -n $expiry ]] || return 0
  printf 'DRIFT    the Tailscale node key expires on %s; disable key expiry for this machine at https://login.tailscale.com/admin/machines\n' \
    "${expiry%%T*}"
  return 1
}

native_deadman_status() {
  native_has_systemd || return 0
  local entry source copy apply note prefix failed=0
  for entry in "${NATIVE_DEADMAN_FILES[@]}"; do
    IFS='|' read -r source copy apply note <<< "$entry"
    copy=${LINUX_ROOT:-}$copy
    prefix="${note:+$note; }run"
    if [[ ! -e $copy && ! -L $copy ]]; then
      failed=1
      # The package comes first: until it is installed, the unit the zram repair restarts does not exist.
      [[ $source == */zram-generator.conf.d/* ]] && ! native_deadman_zram_generator && continue
      printf 'MISSING  %s; %s sudo install -D -m 0644 %s %s%s\n' "$copy" "$prefix" "$REPO/$source" "$copy" "${apply:+ && $apply}"
    elif ! native_root_copy_status '-D -m 0644' "$source" "$copy" "${apply:+ && $apply}" "$prefix"; then
      failed=1
    else
      native_deadman_effect "$source" "$prefix $apply" || failed=1
    fi
  done
  native_deadman_key_status || failed=1
  return "$failed"
}

native_tailscale_status() {
  local state run_ssh
  if ! state=$(tailscale status --json 2>/dev/null | jq -er '.BackendState | strings' 2>/dev/null); then
    printf 'FAIL     tailscaled does not answer; inspect with tailscale status\n'
    return 1
  fi
  if [[ $state != Running ]]; then
    printf 'DRIFT    Tailscale is %s; inspect with tailscale status\n' "$state"
    return 1
  fi
  if ! run_ssh=$(tailscale debug prefs 2>/dev/null | jq -er '.RunSSH | booleans | tostring' 2>/dev/null); then
    printf 'WARN     cannot read Tailscale SSH preferences; inspect with tailscale debug prefs\n'
    return 1
  fi
  if [[ $run_ssh != true ]]; then
    printf 'DRIFT    Tailscale SSH is off; run dt remote --serve\n'
    return 1
  fi
}

native_failed_user_units() {
  local units unit failed=0
  if ! units=$(systemctl --user list-units --state=failed --plain --no-legend 2>&1); then
    printf 'WARN     cannot ask the systemd user manager: %s\n' "${units%%$'\n'*}"
    return 1
  fi
  while read -r unit _; do
    [[ -n $unit ]] || continue
    printf 'FAIL     %s failed; inspect with journalctl --user -u %s\n' "$unit" "$unit"
    failed=1
  done <<< "$units"
  return "$failed"
}

native_host_headroom() {
  local ram disk inodes
  ram=$(LC_ALL=C awk '
    function size(kib) {
      if (kib == "") return "unknown"
      if (kib >= 1048576) return sprintf("%.1f GiB", kib / 1048576)
      if (kib >= 1024) return sprintf("%.1f MiB", kib / 1024)
      return sprintf("%d KiB", kib)
    }
    $1 == "MemTotal:" { total = $2 }
    $1 == "MemAvailable:" { available = $2 }
    $1 == "SwapTotal:" { swap = $2 }
    END {
      printf "%s of %s RAM available, swap %s", size(available), size(total), (swap == "0" ? "none" : size(swap))
    }
  ' "${LINUX_MEMINFO:-/proc/meminfo}" 2>/dev/null) || ram='unknown RAM available, swap unknown'
  disk=$(LC_ALL=C df -P / 2>/dev/null | awk 'NR == 2 && $5 ~ /^[0-9]+%$/ { print $5 }') || disk=
  inodes=$(LC_ALL=C df -Pi / 2>/dev/null | awk 'NR == 2 && $5 ~ /^[0-9]+%$/ { print $5 }') || inodes=
  printf 'headroom: %s, / %s used, inodes %s\n' "$ram" "${disk:-unknown}" "${inodes:-unknown}"
}

native_host_status() {
  local failed=0
  if native_has_systemd; then
    native_failed_user_units || failed=1
  fi
  native_host_headroom
  return "$failed"
}
