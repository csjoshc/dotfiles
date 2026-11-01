#!/usr/bin/env bash
# Tests warp/install.sh against a throwaway $HOME. Never touches your real ~/.warp.
set -u
here=$(cd "$(dirname "$0")" && pwd)
repo=$(cd "$here/../.." && pwd)
script=$repo/warp/install.sh
pass=0
failures=()
check() {
  if [[ $2 -eq 0 ]]; then pass=$((pass + 1)); else failures+=("$1"); fi
}

tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
export HOME=$tmp/home STAMP=test
mkdir -p "$HOME"
warp=$HOME/.warp
settings=$warp/settings.toml
keys=$warp/keybindings.yaml
theme=$warp/themes/bootstrap.yaml
toml() { python3 -I -c 'import sys, tomllib; d = tomllib.load(open(sys.argv[1], "rb")); print(eval(sys.argv[2], {"d": d}))' "$@"; }

out=$("$script" --dry-run)
check "dry-run lists the theme" "$(grep -q "would write $theme" <<<"$out"; echo $?)"
check "dry-run lists a setting" "$(grep -q 'would change .*font_name' <<<"$out"; echo $?)"
check "dry-run writes nothing" "$([[ ! -e $warp ]]; echo $?)"

out=$("$script" --check 2>&1); status=$?
check "check fails before install" "$([[ $status -ne 0 ]]; echo $?)"
check "check writes nothing" "$([[ ! -e $warp ]]; echo $?)"

# What Warp leaves after a first launch and a few clicks in Settings.
mkdir -p "$warp"
printf '# mine\n[general]\nrestore_session = false\ndefault_session_mode = "agent"\n' >"$settings"
printf 'terminal:find: cmd-shift-F\nworkspace:activate_prev_tab: shift-cmd-{\n' >"$keys"

out=$(bash "$script")
check "your setting survives" "$([[ $(toml "$settings" 'd["general"]["restore_session"]') == False ]]; echo $?)"
check "your comment survives" "$(grep -q '^# mine$' "$settings"; echo $?)"
check "a managed setting wins" "$([[ $(toml "$settings" 'd["general"]["default_session_mode"]') == terminal ]]; echo $?)"
check "settings.toml is backed up first" "$(grep -q 'default_session_mode = "agent"' "$warp/bootstrap-backups/settings.toml.test"; echo $?)"
check "your key binding survives" "$(grep -q '"terminal:find": "cmd-shift-F"' "$keys"; echo $?)"
check "a managed key binding wins" "$(grep -q '"workspace:activate_prev_tab": "cmd-left"' "$keys"; echo $?)"

check "input selection shortcut shadowing tab movement is disabled" "$(grep -q '"editor_view:select_to_line_start": "none"' "$keys"; echo $?)"
check "running-command cursor shortcut shadowing tab switching is disabled" "$(grep -q '"terminal:executing_command_move_cursor_home": "none"' "$keys"; echo $?)"
check "right input selection shortcut is unbound" "$(grep -q '"editor_view:select_to_line_end": "none"' "$keys"; echo $?)"
check "right running-command cursor shortcut is unbound" "$(grep -q '"terminal:executing_command_move_cursor_end": "none"' "$keys"; echo $?)"

# Warp writes this nested form for extra_meta_keys; installing must repair it like ordinary drift.
python3 - "$settings" <<'PY'
from pathlib import Path
import sys

path = Path(sys.argv[1])
text = path.read_text()
old = "extra_meta_keys = { left_alt = true, right_alt = false }\n"
assert old in text
path.write_text(text.replace(
    old,
    "# Warp's settings editor writes this managed value as a child table.\n"
    "[terminal.input.extra_meta_keys]\nleft_alt = false\nright_alt = true\n",
    1,
))
PY
out=$(bash "$script")
left_alt=$(toml "$settings" 'd["terminal"]["input"]["extra_meta_keys"]["left_alt"]')
right_alt=$(toml "$settings" 'd["terminal"]["input"]["extra_meta_keys"]["right_alt"]')
check "installer repairs Warp's child-table settings shape" "$([[ $left_alt == True && $right_alt == False ]]; echo $?)"
check "the Warp settings comment survives repair" "$(grep -q -F "Warp's settings editor writes this managed value as a child table." "$settings"; echo $?)"
out=$("$script" --check 2>&1); status=$?
check "repaired settings pass the read-only check" "$status"

sums() { shasum "$settings" "$keys" "$theme"; }
# Warp silently falls back to Dark unless both name and path match the theme file.
name=$(toml "$settings" 'd["appearance"]["themes"]["theme"]["custom"]["name"]')
path=$(toml "$settings" 'd["appearance"]["themes"]["theme"]["custom"]["path"]')
check "the theme Warp is told to use is the file installed" "$([[ -f $warp/themes/$path ]] && grep -qx "name: $name" "$warp/themes/$path"; echo $?)"
check "backups stay out of themes/" "$([[ $(ls -A "$warp/themes") == bootstrap.yaml ]]; echo $?)"
check "files keep Warp's mode" "$([[ $(stat -f %Lp "$theme") == 644 ]]; echo $?)"

sums() { shasum "$settings" "$keys" "$theme"; }
before=$(sums)
out=$(bash "$script")
check "second run is idempotent" "$([[ $(sums) == "$before" ]]; echo $?)"
check "second run reports no writes" "$(! grep -Eq '^(write|backup)' <<<"$out"; echo $?)"

out=$("$script" --check 2>&1); status=$?
check "check passes after install" "$status"

# A Settings UI change to a managed key is drift; check reports it and leaves it.
sed -i '' 's/^honor_ps1 = true/honor_ps1 = false/' "$settings"
out=$("$script" --check 2>&1); status=$?
check "check fails on drift" "$([[ $status -ne 0 ]] && grep -q '^FAIL.*honor_ps1' <<<"$out"; echo $?)"
check "check does not repair drift" "$(grep -q '^honor_ps1 = false' "$settings"; echo $?)"

# Warp would read a file it cannot parse as empty; the installer stops and writes nothing.
printf 'nested:\n  terminal:find: cmd-f\n' >"$keys"
before=$(sums)
out=$(bash "$script" 2>&1); status=$?
check "an unreadable keybindings.yaml stops the install" "$([[ $status -ne 0 ]] && grep -q 'not a flat' <<<"$out"; echo $?)"
check "and nothing is written" "$([[ $(sums) == "$before" ]]; echo $?)"
check "and no temp files are left in ~/.warp" "$([[ -z $(find "$warp" -name '.bootstrap.*') ]]; echo $?)"
rm "$keys"

# A settings.toml kept elsewhere through a link stays a link.
mv "$settings" "$tmp/settings.toml" && ln -s "$tmp/settings.toml" "$settings"
bash "$script" >/dev/null
check "a linked settings.toml stays a link" "$([[ -L $settings ]] && grep -q '^honor_ps1 = true' "$tmp/settings.toml"; echo $?)"

echo "WARP INSTALL TEST: $pass passed, ${#failures[@]} failed"
for f in ${failures[@]+"${failures[@]}"}; do echo "  FAIL $f"; done
[[ ${#failures[@]} -eq 0 ]]
