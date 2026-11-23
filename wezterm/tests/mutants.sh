#!/usr/bin/env bash
# "Can the tests fail?" Each mutant breaks one behavior in a temp copy of the config, and the logic
# suite must then report at least one failure. A mutant that survives means a behavior is untested.
# Fast (about a second each); needs only the WezTerm app.
set -u
here=$(cd "$(dirname "$0")" && pwd)
repo=$(dirname "$here")
bin=/Applications/WezTerm.app/Contents/MacOS/wezterm
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
status=0

mutant() { # mutant <name> <file under wezterm/> <sed expression>
  local name=$1 file=$2 expr=$3 out
  rm -rf "$tmp/c" && mkdir "$tmp/c" && cp "$repo/wezterm.lua" "$tmp/c/" && cp -R "$repo/lib" "$tmp/c/lib"
  sed -i '' -e "$expr" "$tmp/c/$file"
  if cmp -s "$repo/$file" "$tmp/c/$file"; then
    echo "BAD MUTANT (changed nothing): $name"
    status=1
    return
  fi
  # A one-shot run starts no config watcher: that blocks for seconds when fseventsd is busy.
  out=$(WEZ_PROD=$tmp/c/wezterm.lua "$bin" --config-file "$here/logic_test.lua" --config automatically_reload_config=false show-keys 2>&1 | grep "LOGIC TEST")
  # windows_test.lua finds the config beside itself, so it runs from a copy of tests/ in the mutant.
  mkdir -p "$tmp/c/tests" && cp "$here/windows_test.lua" "$tmp/c/tests/"
  out="$out $("$bin" --config-file "$tmp/c/tests/windows_test.lua" --config automatically_reload_config=false show-keys 2>&1 | grep "WINDOWS TEST")"
  if [[ -z $out ]] || ! grep -qE " [1-9][0-9]* failed" <<<"$out"; then
    echo "SURVIVED: $name"
    status=1
  else
    echo "killed:   $name"
  fi
}

A=lib/agent_status.lua
mutant "window counts as focused when it is not"      $A 's/focused = window:is_focused()/focused = true/'
mutant "clear targets the GUI pane id, not the mux id" $A 's/^\([[:space:]]*\)clear_flag(clear_id)$/\1clear_flag(focused_id)/'
mutant "focused pane is flagged too"                   $A 's/id == focused_id or //'
mutant "toast even while the window is focused"        $A 's/announce_new_statuses(window, not focused)/announce_new_statuses(window, true)/'
mutant "stale statuses still toast"                    $A 's/ and os.time() - tonumber(ts) <= NOTIFY_MAX_AGE_SECONDS//'
mutant "same status toasts repeatedly"                 $A 's/status ~= wezterm.GLOBAL\["notified_" .. id\]/true/'
mutant "jump picks the newest, not the oldest"         $A 's/rank == best.rank and ts < best.ts/rank == best.rank and ts > best.ts/'
mutant "jump may pick the focused pane"                $A 's/local kind, ts = unseen_status(p, focused_id)/local kind, ts = unseen_status(p, -1)/'
mutant "tab title spells WAIT instead of the bell"     $A 's/flag = flag .. wezterm.nerdfonts.fa_bell/flag = flag .. "WAIT"/'
mutant "a key is bound twice"                          lib/shortcuts.lua 's/bind("tab.rename", "Tabs", "CMD|SHIFT", "l", "Rename tab"/bind("tab.rename", "Tabs", "CMD|SHIFT", "w", "Rename tab"/'
mutant "a binding silently becomes Mac-only"           lib/shortcuts.lua 's/"Zoom pane (toggle)", act.TogglePaneZoomState)/"Zoom pane (toggle)", act.TogglePaneZoomState, "is_mac")/'
mutant "the helper no longer lists the jump key"       lib/shortcuts.lua 's/"Jump to the next agent that needs you (waiting, failed, then done)"/"Jump"/'

exit $status
