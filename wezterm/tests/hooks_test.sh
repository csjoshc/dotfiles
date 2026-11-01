#!/usr/bin/env bash
# Tests for agent-hooks.sh, which merges the wezterm-notify hooks into Claude Code's settings.json.
# Every case runs against a throwaway $HOME, never your real settings. Needs only jq.
set -u
here=$(cd "$(dirname "$0")" && pwd)
script=$(dirname "$here")/agent-hooks.sh
pass=0
failures=()

check() { # check <name> <condition exit status>
  if [[ $2 -eq 0 ]]; then pass=$((pass + 1)); else failures+=("$1"); fi
}

new_home() { # new_home [settings json]: prints the home dir
  local h
  h=$(mktemp -d)
  if [[ $# -gt 0 ]]; then
    mkdir -p "$h/.claude"
    printf '%s\n' "$1" >"$h/.claude/settings.json"
  fi
  echo "$h"
}

run() { HOME=$1 "$script" "${@:2}" 2>&1; }
settings() { echo "$1/.claude/settings.json"; }
backups() { ls "$1/.claude" 2>/dev/null | grep -c "pre-bootstrap" || true; }
hook_commands() { jq -r --arg e "$2" '.hooks[$e][]?.hooks[]?.command' "$(settings "$1")"; }

# 1. No settings file yet: skip politely and create nothing.
h=$(new_home)
out=$(run "$h"); rc=$?
check "missing file exits 0" $rc
check "missing file mentions skip" "$(grep -q '^skip' <<<"$out"; echo $?)"
check "missing file creates nothing" "$([[ ! -e $h/.claude ]]; echo $?)"

# 2. Empty settings: both hooks added with this machine's $HOME in the path.
h=$(new_home '{}')
run "$h" >/dev/null; rc=$?
check "empty settings exits 0" $rc
check "Notification hook added" "$([[ $(hook_commands "$h" Notification) == "$h/.local/bin/wezterm-notify waiting" ]]; echo $?)"
check "Stop hook added" "$([[ $(hook_commands "$h" Stop) == "$h/.local/bin/wezterm-notify done" ]]; echo $?)"
check "StopFailure hook added" "$([[ $(hook_commands "$h" StopFailure) == "$h/.local/bin/wezterm-notify error" ]]; echo $?)"
check "a backup of the original is kept" "$([[ $(backups "$h") -eq 1 ]]; echo $?)"

# 3. Existing hooks and other settings survive; ours is appended as a new group.
orig='{"model":"x","permissions":{"allow":["Bash(ls)"]},"hooks":{"PreToolUse":[{"matcher":"Bash","hooks":[{"type":"command","command":"/bin/true"}]}],"Notification":[{"hooks":[{"type":"command","command":"/opt/other-status"}]}]}}'
h=$(new_home "$orig")
run "$h" >/dev/null
check "other top-level settings untouched" "$([[ $(jq -c 'del(.hooks)' "$(settings "$h")") == "$(jq -c 'del(.hooks)' <<<"$orig")" ]]; echo $?)"
check "unrelated hook event untouched" "$([[ $(jq -c '.hooks.PreToolUse' "$(settings "$h")") == "$(jq -c '.hooks.PreToolUse' <<<"$orig")" ]]; echo $?)"
check "existing Notification hook kept" "$(hook_commands "$h" Notification | grep -qx '/opt/other-status'; echo $?)"
check "our Notification hook added too" "$(hook_commands "$h" Notification | grep -qx "$h/.local/bin/wezterm-notify waiting"; echo $?)"

# 4. Idempotent: a second run changes nothing and makes no new backup.
before=$(shasum "$(settings "$h")" | cut -d' ' -f1)
nb=$(backups "$h")
out=$(run "$h")
check "second run leaves the file byte-identical" "$([[ $(shasum "$(settings "$h")" | cut -d' ' -f1) == "$before" ]]; echo $?)"
check "second run makes no new backup" "$([[ $(backups "$h") -eq $nb ]]; echo $?)"
check "second run says ok" "$(grep -q '^ok' <<<"$out"; echo $?)"

# 5. Already installed in the real-world shape (several hooks in one group): nothing to do.
h=$(new_home "{\"hooks\":{\"Notification\":[{\"matcher\":\"^(permission_prompt|elicitation_dialog|elicitation_url_dialog|agent_needs_input)$\",\"hooks\":[{\"type\":\"command\",\"command\":\"/x/cc-status\"},{\"type\":\"command\",\"command\":\"__H__/.local/bin/wezterm-notify waiting\"}]}],\"StopFailure\":[{\"hooks\":[{\"type\":\"command\",\"command\":\"__H__/.local/bin/wezterm-notify error\"}]}],\"Stop\":[{\"hooks\":[{\"type\":\"command\",\"command\":\"__H__/.local/bin/wezterm-notify done\"}]}]}}")
sed -i '' "s|__H__|$h|g" "$(settings "$h")"
before=$(shasum "$(settings "$h")" | cut -d' ' -f1)
run "$h" >/dev/null
check "already-installed file is not rewritten" "$([[ $(shasum "$(settings "$h")" | cut -d' ' -f1) == "$before" ]]; echo $?)"
check "already-installed makes no backup" "$([[ $(backups "$h") -eq 0 ]]; echo $?)"

# 6. Invalid JSON: fail loudly, never clobber the user's file.
h=$(new_home 'this is { not json')
before=$(shasum "$(settings "$h")" | cut -d' ' -f1)
run "$h" >/dev/null; rc=$?
check "invalid JSON exits non-zero" "$([[ $rc -ne 0 ]]; echo $?)"
check "invalid JSON file untouched" "$([[ $(shasum "$(settings "$h")" | cut -d' ' -f1) == "$before" ]]; echo $?)"
check "invalid JSON makes no backup" "$([[ $(backups "$h") -eq 0 ]]; echo $?)"

# 7. Dry run reports but changes nothing.
h=$(new_home '{}')
before=$(shasum "$(settings "$h")" | cut -d' ' -f1)
out=$(run "$h" --dry-run)
check "dry run leaves the file alone" "$([[ $(shasum "$(settings "$h")" | cut -d' ' -f1) == "$before" ]]; echo $?)"
check "dry run says what it would do" "$(grep -q 'dry-run' <<<"$out"; echo $?)"
check "dry run makes no backup" "$([[ $(backups "$h") -eq 0 ]]; echo $?)"

# 8. File mode is preserved (settings can hold secrets and be 600).
h=$(new_home '{}')
chmod 600 "$(settings "$h")"
run "$h" >/dev/null
check "file mode preserved" "$([[ $(stat -f %Lp "$(settings "$h")") == 600 ]]; echo $?)"

# 9. Notification only flags prompts that need input; idle_prompt is not actionable.
h=$(new_home '{}')
run "$h" >/dev/null
matcher=$(jq -r '.hooks.Notification[0].matcher' "$(settings "$h")")
check "Notification hook has a matcher" "$([[ $matcher != null ]]; echo $?)"
check "matcher accepts permission_prompt" "$(grep -qE "$matcher" <<<permission_prompt; echo $?)"
check "matcher rejects idle_prompt" "$(! grep -qE "$matcher" <<<idle_prompt; echo $?)"

# 10. A group an older version wrote (no matcher) is migrated in place, not duplicated.
h=$(new_home "{\"hooks\":{\"Notification\":[{\"hooks\":[{\"type\":\"command\",\"command\":\"__H__/.local/bin/wezterm-notify waiting\"}]}]}}")
sed -i '' "s|__H__|$h|g" "$(settings "$h")"
run "$h" >/dev/null
check "old group gains the matcher" "$([[ $(jq '.hooks.Notification[0].matcher != null' "$(settings "$h")") == true ]]; echo $?)"
check "old group is not duplicated" "$([[ $(jq '.hooks.Notification | length' "$(settings "$h")") -eq 1 ]]; echo $?)"

# 11. Real-world shape: our unmatched hook shares a group with another tool's hook. Ours moves
# to a matcher group; the other hook stays exactly where it was.
h=$(new_home "{\"hooks\":{\"Notification\":[{\"hooks\":[{\"type\":\"command\",\"command\":\"/x/cc-status\"},{\"type\":\"command\",\"command\":\"__H__/.local/bin/wezterm-notify waiting\"}]}]}}")
sed -i '' "s|__H__|$h|g" "$(settings "$h")"
run "$h" >/dev/null
check "other tool hook stays in its unmatched group" "$([[ $(jq -c '.hooks.Notification[0]' "$(settings "$h")") == '{"hooks":[{"type":"command","command":"/x/cc-status"}]}' ]]; echo $?)"
check "our hook now fires only through the matcher group" "$([[ $(jq '[.hooks.Notification[] | select(.matcher == null) | .hooks[].command | select(endswith("wezterm-notify waiting"))] | length' "$(settings "$h")") -eq 0 ]]; echo $?)"
check "matcher group holds our hook" "$([[ $(jq '[.hooks.Notification[] | select(.matcher != null) | .hooks[].command | select(endswith("wezterm-notify waiting"))] | length' "$(settings "$h")") -eq 1 ]]; echo $?)"
before=$(shasum "$(settings "$h")" | cut -d' ' -f1)
run "$h" >/dev/null
check "migrated file is stable on a second run" "$([[ $(shasum "$(settings "$h")" | cut -d' ' -f1) == "$before" ]]; echo $?)"

echo "HOOKS TEST: $pass passed, ${#failures[@]} failed"
for f in "${failures[@]+"${failures[@]}"}"; do echo "  FAIL $f"; done
[[ ${#failures[@]} -eq 0 ]]
