# shellcheck shell=bash

NATIVE_USER_UNIT_DIR=${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user
NATIVE_PASEO_UNIT=paseo.service
NATIVE_PASEO_MARKER='# Managed by dotfiles native Linux bootstrap'
# Root-owned copies installed by hand (docs/linux-native.md, Tailnet watchdog); tests move the root.
NATIVE_WATCHDOG=dotfiles-tailnet-watchdog
NATIVE_WATCHDOG_BIN=${LINUX_ROOT:-}/usr/local/sbin/$NATIVE_WATCHDOG
NATIVE_SYSTEM_UNIT_DIR=${LINUX_ROOT:-}/etc/systemd/system

native_paseo_installed() {
  # A saved daemon configuration opts this account into starting Paseo.
  [[ -f $HOME/.paseo/config.json && -x $HOME/.local/bin/paseo ]]
}

# Restart=always: the daemon also exits 0 (`paseo daemon stop`, a worker that ends cleanly).
# OOMPolicy=continue: one agent killed for memory must not stop the daemon and its other terminals.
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
StartLimitIntervalSec=0

[Service]
Environment="PATH=%h/.local/bin:$node_dir:/usr/local/bin:/usr/bin:/bin"
ExecStart=%h/.local/bin/paseo daemon run
Restart=always
RestartSec=10s
OOMPolicy=continue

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

# Root runs the installed copy, never the checkout: a pull leaves it stale until it is installed again.
native_watchdog_copy_status() {
  local mode=$1 source=$2 copy=$3 after=${4:-} problem="is not a copy of $2"
  # cmp follows a link, and a link into the checkout is a file the login account can write.
  if [[ -L $copy ]]; then
    problem='is a link, and root must run a copy the login account cannot write'
  elif [[ -f $copy ]] && cmp -s -- "$REPO/$source" "$copy"; then
    [[ $(stat -c %u:%a -- "$copy") == "0:${mode#0}" ]] && return 0
    problem="must be owned by root with mode $mode"
  fi
  printf 'DRIFT    %s %s; run sudo install -m %s %s %s%s\n' \
    "$copy" "$problem" "$mode" "$REPO/$source" "$copy" "$after"
  return 1
}

native_watchdog_status() {
  native_has_systemd || return 0
  local unit timer=$NATIVE_WATCHDOG.timer failed=0
  native_watchdog_copy_status 0755 bin/tailnet-watchdog.sh "$NATIVE_WATCHDOG_BIN" || failed=1
  for unit in "$NATIVE_WATCHDOG.service" "$timer"; do
    native_watchdog_copy_status 0644 "config/systemd/system/$unit" "$NATIVE_SYSTEM_UNIT_DIR/$unit" \
      ' && sudo systemctl daemon-reload' || failed=1
  done
  if [[ $(systemctl is-enabled "$timer" 2>/dev/null) != enabled || $(systemctl is-active "$timer" 2>/dev/null) != active ]]; then
    printf 'DRIFT    %s is not enabled and active; run sudo systemctl enable --now %s\n' "$timer" "$timer"
    failed=1
  fi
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
