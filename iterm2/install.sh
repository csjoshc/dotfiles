#!/usr/bin/env bash
# Install the iTerm2 Dynamic Profile, app preferences and AutoLaunch daemon. WezTerm is opt-in via --wezterm.
# Usage: install.sh [--dry-run | --check]
#   --check  read-only health report; exits non-zero when the install is missing or stale.
#            A missing Python runtime or a stopped daemon is only a WARN: the installer cannot
#            fix either, and both are normal before iTerm2's first launch.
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

support="$HOME/Library/Application Support/iTerm2"
profile="$support/DynamicProfiles/bootstrap.json"
daemon="$support/Scripts/AutoLaunch/bootstrap.py"
# AutoLaunch runs a copy, not the checkout, so switching branches cannot leave a dangling link.
snapshot="$HOME/Library/Application Support/bootstrap/iterm2"
# Backups stay outside DynamicProfiles: iTerm2 loads every file there, and a second copy of
# the GUID stops all dynamic profiles from loading.
backups="$support/bootstrap-backups"
# Every lib module ships, so a new helper the daemon imports cannot be left behind.
SNAPSHOT_FILES=(agent.py)
for f in "$HERE"/lib/*.py; do SNAPSHOT_FILES+=("lib/$(basename "$f")"); done
SNAPSHOT_FILES+=(lib/program_clone_lease.py lib/opencode_session_owner.py lib/procinfo.py lib/herdr_backend.py)
snapshot_source() {
  case $1 in
    lib/herdr_backend.py) echo "$HERE/../herdr/${1#lib/}" ;;
    lib/program_clone_lease.py|lib/opencode_session_owner.py|lib/procinfo.py) echo "$HERE/../wsl/${1#lib/}" ;;
    *) echo "$HERE/$1" ;;
  esac
}

# profile: Dynamic Profile JSON. prefs: "key<TAB>type<TAB>value" for defaults(1). shim: AutoLaunch file.
gen() {
  python3 -I -c '
import json, os, sys
sys.path.insert(0, os.path.join(sys.argv[1], "lib"))
import iterm_profile as p
mode = sys.argv[2]
if mode == "profile":
    sys.stdout.write(p.dynamic_profiles_json())
elif mode == "prefs":
    rows = list(p.preferences()) + [("Default Bookmark Guid", p.GUID)]
    for key, value in rows:
        if isinstance(value, bool):
            print(key, "bool", "true" if value else "false", sep="\t")
        elif isinstance(value, float):
            print(key, "float", repr(value), sep="\t")
        elif isinstance(value, int):
            print(key, "int", value, sep="\t")
        else:
            print(key, "string", value, sep="\t")
elif mode == "shim":
    target = os.path.join(sys.argv[3], "agent.py")
    sys.stdout.write(
        "# Written by bootstrap iterm2/install.sh; rerun it instead of editing.\n"
        "# Runs the installed snapshot so a branch switch in the checkout cannot break AutoLaunch.\n"
        "import runpy\n"
        f"runpy.run_path({target!r}, run_name=\"__main__\")\n"
    )
' "$HERE" "$@"
}

# install_file <generated file> <destination> <backup|replace>
# Atomic: the temp file lives beside the destination's parent so iTerm2 never sees a half file.
install_file() {
  local src=$1 dst=$2 policy=$3 name
  name=$(basename "$dst")
  if [[ -f $dst && ! -L $dst ]] && cmp -s "$src" "$dst"; then
    echo "ok       $dst"
    rm -f "$src"
    return
  fi
  mkdir -p "$(dirname "$dst")"
  if [[ -e $dst || -L $dst ]]; then
    if [[ $policy == backup && ! -L $dst ]]; then
      mkdir -p "$backups"
      echo "backup   $dst -> $backups/$name.$STAMP"
      mv "$dst" "$backups/$name.$STAMP"
    else
      # A link here is the old checkout link this installer made; nothing to keep.
      rm -f "$dst"
    fi
  fi
  echo "write    $dst"
  [[ $dst == "$profile" ]] || daemon_changed=1
  mv "$src" "$dst"
}

# Temp files go in a hidden dir under Application Support, outside DynamicProfiles and AutoLaunch.
staged() {
  local dir="$HOME/Library/Application Support/bootstrap/.staging"
  mkdir -p "$dir"
  mktemp "$dir/tmp.XXXXXX"
}

login_home=$(dscl . -read "/Users/$USER" NFSHomeDirectory 2>/dev/null | awk '{print $2}')
manage_defaults=0
[[ -z ${ITERM2_SKIP_DEFAULTS:-} && -n $login_home && $HOME == "$login_home" ]] && manage_defaults=1

# iTerm2 3.7 uses a uv-managed runtime under uv/venvs; older builds used iterm2env-<version>.
runtime_dir() {
  compgen -G "$support/uv/venvs/*" | head -1 || true
  compgen -G "$support/iterm2env*" | head -1 || true
}
runtime_present() {
  [[ -n $(runtime_dir) ]]
}
# iTerm2 starts scripts through ~/.config/iterm2/AppSupport, a link to $support without spaces.
daemon_pattern="$daemon|$HOME/.config/iterm2/AppSupport/Scripts/AutoLaunch/bootstrap.py|$snapshot/agent.py"
OSASCRIPT=${ITERM2_OSASCRIPT:-osascript}
PS=${ITERM2_PS:-ps}
daemon_changed=0

# AutoLaunch only fires when iTerm2 starts, so after an update swap the running daemon in place.
restart_daemon() {
  runtime_present || return 0
  # pgrep misses the app process on macOS 27; ps sees it. No grep -q: pipefail plus SIGPIPE.
  if [[ $("$PS" -axo comm=) != *"/iTerm.app/Contents/MacOS/iTerm2"* ]]; then
    echo "iterm2   daemon starts with iTerm2"
    return 0
  fi
  if pgrep -qf -- "$daemon_pattern"; then
    (( daemon_changed )) || { echo "ok       daemon running"; return 0; }
    pkill -f -- "$daemon_pattern" || true
    for _ in {1..50}; do
      pgrep -qf -- "$daemon_pattern" || break
      sleep 0.1
    done
    if pgrep -qf -- "$daemon_pattern"; then
      echo "WARN     old daemon did not exit; restart it with Scripts > AutoLaunch > bootstrap.py"
      return 0
    fi
  fi
  if "$OSASCRIPT" -e "tell application \"iTerm2\" to launch API script named \"$daemon\"" >/dev/null; then
    echo "start    daemon $daemon"
  else
    echo "WARN     could not start the daemon; use Scripts > AutoLaunch > bootstrap.py"
  fi
}

RUNTIME_HINT="iTerm2 Python runtime missing: in iTerm2 choose Scripts > Manage > Install Python Runtime, then rerun iterm2/install.sh"

if (( CHECK )); then
  bad=0
  report() { # report <ok|FAIL|WARN> <message>
    printf '%-8s %s\n' "$1" "$2"
    [[ $1 == FAIL ]] && bad=1
    return 0
  }
  want=$(gen profile)
  if [[ -f $profile && $(cat "$profile") == "${want%$'\n'}" ]]; then
    report ok "profile $profile"
  else
    report FAIL "profile $profile missing or stale; rerun iterm2/install.sh"
  fi
  if [[ -f $daemon && ! -L $daemon && $(cat "$daemon") == "$(gen shim "$snapshot")" ]]; then
    report ok "AutoLaunch shim $daemon"
  else
    report FAIL "AutoLaunch shim $daemon missing or stale"
  fi
  for f in "${SNAPSHOT_FILES[@]}"; do
    if cmp -s "$(snapshot_source "$f")" "$snapshot/$f"; then
      report ok "snapshot $snapshot/$f"
    else
      report FAIL "snapshot $snapshot/$f differs from the repo"
    fi
  done
  if (( manage_defaults )); then
    while IFS=$'\t' read -r key type value; do
      have=$(defaults read com.googlecode.iterm2 "$key" 2>/dev/null || true)
      case $type in
        bool) [[ $value == true ]] && value=1 || value=0 ;;
        float) have=$(python3 -I -c 'import sys; print(repr(float(sys.argv[1])) if sys.argv[1] else "")' "$have") ;;
      esac
      if [[ $have == "$value" ]]; then
        report ok "pref $key = $value"
      else
        report FAIL "pref $key is '${have:-unset}', want '$value'"
      fi
    done < <(gen prefs)
  else
    report skip "prefs (not the login home, or ITERM2_SKIP_DEFAULTS)"
  fi
  if runtime_present; then
    report ok "Python runtime $(runtime_dir | head -1)"
  else
    report WARN "$RUNTIME_HINT"
  fi
  if pgrep -qf -- "$daemon_pattern"; then
    report ok "daemon running"
  else
    report WARN "daemon not running; its RPC keys (Cmd+E, Cmd+Shift+E/G/N/S/T, Cmd+/) do nothing until it starts"
  fi
  exit "$bad"
fi

if (( DRY )); then
  echo "[dry-run] would write $profile (backup outside DynamicProfiles in $backups)"
  for f in "${SNAPSHOT_FILES[@]}"; do echo "[dry-run] would copy $(snapshot_source "$f") -> $snapshot/$f"; done
  echo "[dry-run] would write $daemon (runs $snapshot/agent.py)"
  while IFS=$'\t' read -r key type value; do
    [[ $key == *" "* ]] && key="\"$key\""
    echo "[dry-run] defaults write com.googlecode.iterm2 $key -$type $value"
  done < <(gen prefs)
  runtime_present || echo "[dry-run] $RUNTIME_HINT"
  exit 0
fi

tmp=$(staged); gen profile >"$tmp"; install_file "$tmp" "$profile" backup
for f in "${SNAPSHOT_FILES[@]}"; do
  tmp=$(staged); cp "$(snapshot_source "$f")" "$tmp"; install_file "$tmp" "$snapshot/$f" replace
done
tmp=$(staged); gen shim "$snapshot" >"$tmp"; install_file "$tmp" "$daemon" backup
rmdir "$HOME/Library/Application Support/bootstrap/.staging" 2>/dev/null || true

if (( manage_defaults )); then
  # A running iTerm2 may keep its in-memory values; the daemon reapplies these live at startup.
  while IFS=$'\t' read -r key type value; do
    defaults write com.googlecode.iterm2 "$key" "-$type" "$value"
  done < <(gen prefs)
fi
echo "iterm2   profile $profile"
echo "iterm2   AutoLaunch $daemon -> $snapshot/agent.py"
if runtime_present; then
  restart_daemon
else
  echo "ACTION   $RUNTIME_HINT"
fi
