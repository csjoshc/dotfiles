#!/usr/bin/env bash
# Configure Warp: the bootstrap theme file, the managed keys in settings.toml and the managed
# actions in keybindings.yaml. Owns keys, not files: everything else Warp or you wrote stays.
# The values live in warp/lib/warp_config.py.
# Usage: install.sh [--dry-run | --check]
#   --check  read-only health report; exits non-zero when anything managed is missing or differs.
set -euo pipefail
DRY=0 CHECK=0
case ${1:-} in
  --dry-run) DRY=1 ;;
  --check) CHECK=1 ;;
  "") ;;
  *) echo "usage: install.sh [--dry-run | --check]" >&2; exit 2 ;;
esac
HERE=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
STAMP=${STAMP:-$(date +%Y%m%d-%H%M%S)}

warp="$HOME/.warp"
theme="$warp/themes/bootstrap.yaml"
settings="$warp/settings.toml"
keys="$warp/keybindings.yaml"
# Not under themes/: Warp loads every YAML file there, so a backup would show up as a second theme.
backups="$warp/bootstrap-backups"

gen() { python3 -I "$HERE/lib/warp_config.py" "$@"; }

if (( CHECK )); then
  bad=0
  if [[ -f $theme && $(cat "$theme") == "$(gen theme)" ]]; then
    echo "ok       theme $theme"
  else
    echo "FAIL     theme $theme missing or stale; rerun warp/install.sh"
    bad=1
  fi
  for mode in settings keybindings; do
    out=$(gen "check-$mode" "$([[ $mode == settings ]] && echo "$settings" || echo "$keys")") || bad=1
    while IFS=$'\t' read -r status message; do printf '%-8s %s\n' "$status" "$message"; done <<<"$out"
  done
  exit "$bad"
fi

# Generated before anything is written, so a file the installer cannot merge stops the run intact.
# A dry run stages outside ~/.warp so it writes nothing there.
if (( DRY )); then stage_dir=$(mktemp -d); else mkdir -p "$warp"; stage_dir=$warp; fi
tmps=()
trap 'rm -f ${tmps[@]+"${tmps[@]}"}; (( DRY )) && rm -rf "$stage_dir"' EXIT
# stage <var> <command...>: run the command into a new temp file and name it in <var>.
stage() {
  local var=$1 tmp
  shift
  tmp=$(mktemp "$stage_dir/.bootstrap.XXXXXX")
  tmps+=("$tmp")
  "$@" >"$tmp"
  printf -v "$var" '%s' "$tmp"
}
stage new_theme gen theme
stage new_settings gen settings "$settings"
stage new_keys gen keybindings "$keys"

if (( DRY )); then
  cmp -s "$new_theme" "$theme" || echo "[dry-run] would write $theme"
  for pair in "settings:$settings" "keybindings:$keys"; do
    { gen "check-${pair%%:*}" "${pair#*:}" || true; } | while IFS=$'\t' read -r status message; do
      if [[ $status == FAIL ]]; then echo "[dry-run] would change ${pair#*:}: $message"; fi
    done
  done
  echo "[dry-run] replaced files would be backed up in $backups"
  exit 0
fi

changed_keys=0
# install_file <staged file> <destination>. A link is written through, so a settings.toml you keep
# elsewhere stays where it is; a real file is replaced atomically.
install_file() {
  local src=$1 dst=$2
  if [[ -f $dst ]] && cmp -s "$src" "$dst"; then
    echo "ok       $dst"
    return
  fi
  mkdir -p "$(dirname "$dst")"
  # mktemp makes 600; keep the existing mode, or Warp's own 644.
  if [[ -e $dst ]]; then chmod "$(stat -L -f %Lp "$dst")" "$src"; else chmod 644 "$src"; fi
  if [[ -e $dst ]]; then
    mkdir -p "$backups"
    echo "backup   $dst -> $backups/$(basename "$dst").$STAMP"
    cp -p "$dst" "$backups/$(basename "$dst").$STAMP"
  fi
  echo "write    $dst"
  [[ $dst == "$keys" ]] && changed_keys=1
  if [[ -L $dst ]]; then cat "$src" >"$dst"; else mv "$src" "$dst"; fi
}
# The theme first: settings.toml names it, and Warp falls back to Dark while it is missing.
install_file "$new_theme" "$theme"
install_file "$new_settings" "$settings"
install_file "$new_keys" "$keys"

# Settings and the theme reload live; key bindings are read only when Warp starts.
if (( changed_keys )) && [[ $(ps -axo comm=) == *"/Warp.app/Contents/MacOS/"* ]]; then
  echo "ACTION   quit Warp (Cmd+Q) and reopen it to load the key bindings"
fi
