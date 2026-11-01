#!/usr/bin/env bash
# Tests for `bootstrap.sh --secrets`, the end-of-run hints and the work/personal templates.
# Every case runs against a throwaway $HOME with fake values; your real secrets are never read.
# The tracked base declares no names; overlays in templates.d supply them for every case here.
set -u
here=$(cd "$(dirname "$0")" && pwd)
repo=$(dirname "$here")
boot=$repo/bootstrap.sh
tpl=$repo/secrets/work.env.example
personal_tpl=$repo/secrets/personal.env.example
pass=0
failures=()
FAKE=FAKEVALUE_not_a_real_secret_123

check() { # check <name> <condition exit status>
  if [[ $2 -eq 0 ]]; then pass=$((pass + 1)); else failures+=("$1"); fi
}
new_home() { mktemp -d; }
mode() { stat -f %Lp "$1"; }
run() { HOME=$1 "$boot" "${@:2}" 2>&1; }
sum() { shasum "$1" | cut -d' ' -f1; }
sec() { echo "$1/.config/secrets"; }
# Four standard work names exactly as a real pack overlay declares them.
work_overlay() {
  mkdir -p "$(sec "$1")/templates.d"
  printf '# Atlassian API token for Jira.\nJIRA_API_TOKEN=\n# Atlassian API token for Confluence.\nCONFLUENCE_API_TOKEN=\n# Confluence site base URL, not a secret.\nCONFLUENCE_URL=\n# Atlassian account email, not a secret.\nCONFLUENCE_USERNAME=\n' \
    >"$(sec "$1")/templates.d/10-work-core.env.example"
}
personal_overlay() {
  mkdir -p "$(sec "$1")/templates.d"
  printf '# Test personal token.\nPERSONAL_ONE=\n' >"$(sec "$1")/templates.d/20-test-personal.env.example"
}

# 1. Dry run on a clean home creates nothing but says what it would do.
h=$(new_home)
out=$(run "$h" --secrets --dry-run); rc=$?
check "dry run exits 0" $rc
check "dry run creates nothing" "$([[ ! -e $h/.config ]]; echo $?)"
check "dry run skips work.env while no work name is declared" "$(grep -q '^skip .*work.env: no work names' <<<"$out" && ! grep -q '^create .*work.env' <<<"$out"; echo $?)"
check "dry run skips personal.env while no personal name is declared" "$(grep -q '^skip .*personal.env: no personal names' <<<"$out" && ! grep -q '^create .*personal.env' <<<"$out"; echo $?)"
check "the base work template declares no names" "$([[ -z $(sed -n 's/^\([A-Za-z_][A-Za-z0-9_]*\)=.*/\1/p' "$tpl") ]]; echo $?)"
check "the base personal template declares no names" "$([[ -z $(sed -n 's/^\([A-Za-z_][A-Za-z0-9_]*\)=.*/\1/p' "$personal_tpl") ]]; echo $?)"

# 2. Real run: dir 700, a work overlay creates work.env 600 with its names, personal overlays
# never reach work and work overlays never reach personal.
out=$(run "$h" --secrets)
check "dir mode is 700" "$([[ $(mode "$(sec "$h")") == 700 ]]; echo $?)"
check "work.env is not created while no overlay declares a name" "$([[ ! -e $(sec "$h")/work.env ]]; echo $?)"
check "personal.env is not created without a declared name" "$([[ ! -e $(sec "$h")/personal.env ]]; echo $?)"
work_overlay "$h"
personal_overlay "$h"
out=$(run "$h" --secrets)
check "a work overlay creates work.env" "$(grep -q '^create .*work.env' <<<"$out"; echo $?)"
check "file mode is 600" "$([[ $(mode "$(sec "$h")/work.env") == 600 ]]; echo $?)"
check "work file holds the overlay name" "$(grep -q '^JIRA_API_TOKEN=$' "$(sec "$h")/work.env"; echo $?)"
check "a personal overlay creates personal.env" "$(grep -q '^create .*personal.env' <<<"$out"; echo $?)"
check "personal file mode is 600" "$([[ $(mode "$(sec "$h")/personal.env") == 600 ]]; echo $?)"
check "personal file holds the overlay name" "$(grep -q '^PERSONAL_ONE=$' "$(sec "$h")/personal.env"; echo $?)"
check "the personal overlay does not reach work" "$(! grep -q '^PERSONAL_ONE=' "$(sec "$h")/work.env"; echo $?)"
check "the work overlay does not reach personal" "$(! grep -q '^JIRA_API_TOKEN=' "$(sec "$h")/personal.env"; echo $?)"
check "scoped helper is named" "$(grep -qF "$repo/skills/shared/credential_exec.py" <<<"$out"; echo $?)"
check "no global source snippet" "$(! grep -qF 'source ~/.config/secrets/work.env' <<<"$out"; echo $?)"
check "global sourcing is discouraged" "$(grep -q 'Do not source.*global shell' <<<"$out"; echo $?)"
check "GUI note printed" "$(grep -q 'GUI apps' <<<"$out"; echo $?)"
check "fresh file reports empty names" "$(grep -q 'JIRA_API_TOKEN: empty' <<<"$out"; echo $?)"

# 3. Existing file: values never overwritten, loose modes fixed, missing names appended, set/empty
# by name, values never printed.
printf 'JIRA_API_TOKEN=%s\nEXTRA_ONE=%s\nPERSONAL_ONE=%s\n' "$FAKE" "$FAKE" "$FAKE" >"$(sec "$h")/work.env"
printf 'JIRA_API_TOKEN=%s\n' "$FAKE" >"$(sec "$h")/personal.env"
chmod 644 "$(sec "$h")/work.env"; chmod 755 "$(sec "$h")"
chmod 644 "$(sec "$h")/personal.env"
out=$(run "$h" --secrets)
check "existing values untouched" "$([[ $(grep -c "=$FAKE$" "$(sec "$h")/work.env") -eq 3 ]]; echo $?)"
check "names the template has and the file lacks are appended" "$(grep -q '^PERSONAL_ONE=$' "$(sec "$h")/personal.env"; echo $?)"
check "an appended name keeps its comment" "$(grep -q '^# Test personal token' "$(sec "$h")/personal.env"; echo $?)"
check "the append is announced" "$(grep -q '^append .*PERSONAL_ONE' <<<"$out"; echo $?)"
before=$(sum "$(sec "$h")/work.env")
personal_before=$(sum "$(sec "$h")/personal.env")
check "loose file mode fixed" "$([[ $(mode "$(sec "$h")/work.env") == 600 ]]; echo $?)"
check "loose personal mode fixed" "$([[ $(mode "$(sec "$h")/personal.env") == 600 ]]; echo $?)"
check "personal existing value untouched" "$(grep -q "^JIRA_API_TOKEN=$FAKE$" "$(sec "$h")/personal.env"; echo $?)"
check "owner migration instructions name personal token" "$(grep -q 'owner-only migration: PERSONAL_ONE from work.env to personal.env' <<<"$out"; echo $?)"
check "owner migration instructions name work token" "$(grep -q 'owner-only migration: JIRA_API_TOKEN from personal.env to work.env' <<<"$out"; echo $?)"
check "loose dir mode fixed" "$([[ $(mode "$(sec "$h")") == 700 ]]; echo $?)"
check "set variable reported" "$(grep -q 'JIRA_API_TOKEN: set$' <<<"$out"; echo $?)"
check "missing variable reported empty" "$(grep -q 'CONFLUENCE_USERNAME: empty' <<<"$out"; echo $?)"
leaky=$(CONFLUENCE_USERNAME=$FAKE run "$h" --secrets)
check "a variable exported in the shell does not count as set in the file" "$(grep -q 'CONFLUENCE_USERNAME: empty' <<<"$leaky"; echo $?)"
check "extra name reported" "$(grep -q 'EXTRA_ONE: not in the template' <<<"$out"; echo $?)"
check "no value in the output" "$(grep -q "$FAKE" <<<"$out"; [[ $? -ne 0 ]]; echo $?)"

# 4. Idempotent: nothing changes the second time.
out=$(run "$h" --secrets)
check "second run keeps content" "$([[ $(sum "$(sec "$h")/work.env") == "$before" ]]; echo $?)"
check "second run keeps personal content" "$([[ $(sum "$(sec "$h")/personal.env") == "$personal_before" ]]; echo $?)"
check "second run appends nothing" "$(! grep -q '^append ' <<<"$out"; echo $?)"
check "second run reports ok" "$(grep -q '^ok .*work.env' <<<"$out"; echo $?)"

# 5. Dry run fixes nothing.
chmod 644 "$(sec "$h")/work.env"
run "$h" --secrets --dry-run >/dev/null
check "dry run leaves a loose mode alone" "$([[ $(mode "$(sec "$h")/work.env") == 644 ]]; echo $?)"

# 6. The default run ends with per-source hints. A fake brew keeps it off the real system.
fakebin=$(mktemp -d)
printf '#!/bin/sh\nexit 1\n' >"$fakebin/brew"; chmod +x "$fakebin/brew"
# --status is the read-only path that owns the end-of-run secrets hint.
default_run() { HOME=$1 PATH="$fakebin:$PATH" "$boot" --status 2>&1; }
h=$(new_home)
work_overlay "$h"
out=$(default_run "$h")
check "hint when work.env is missing" "$(grep -q '^secrets: .*missing; run ./bootstrap.sh --secrets' <<<"$out"; echo $?)"
check "no hint for an undeclared personal store" "$(! grep -q 'personal.env' <<<"$out"; echo $?)"
run "$h" --secrets >/dev/null
out=$(default_run "$h")
check "hint names empty work variables" "$(grep -q '^secrets: empty in work.env: JIRA_API_TOKEN, CONFLUENCE_API_TOKEN, CONFLUENCE_URL, CONFLUENCE_USERNAME;' <<<"$out"; echo $?)"
check "hint is one line for the one declared source" "$([[ $(grep -c '^secrets:' <<<"$out") -eq 1 ]]; echo $?)"
personal_overlay "$h"
out=$(default_run "$h")
check "hint when a declared personal.env is missing" "$(grep -q '^secrets: .*personal.env is missing' <<<"$out"; echo $?)"
run "$h" --secrets >/dev/null
printf 'JIRA_API_TOKEN=%s\nCONFLUENCE_API_TOKEN=%s\nCONFLUENCE_URL=%s\nCONFLUENCE_USERNAME=%s\n' "$FAKE" "$FAKE" "$FAKE" "$FAKE" >"$(sec "$h")/work.env"
out=$(default_run "$h")
check "filled work does not mask empty personal" "$(grep -q '^secrets: empty in personal.env: PERSONAL_ONE;' <<<"$out" && ! grep -q '^secrets: empty in work.env:' <<<"$out"; echo $?)"
printf 'PERSONAL_ONE=%s\n' "$FAKE" >"$(sec "$h")/personal.env"
out=$(default_run "$h")
check "no hint when everything is set" "$(grep -q '^secrets:' <<<"$out"; [[ $? -ne 0 ]]; echo $?)"
check "hint never prints a value" "$(grep -q "$FAKE" <<<"$out"; [[ $? -ne 0 ]]; echo $?)"
h=$(new_home)
out=$(default_run "$h")
check "no hint while neither store has a declared name" "$(grep -q '^secrets:' <<<"$out"; [[ $? -ne 0 ]]; echo $?)"

# 7. The templates: names with empty values, a comment before each, no secret shapes.
bad=$(cat "$tpl" "$personal_tpl" | grep -vE '^(#.*|[[:space:]]*|[A-Z][A-Z0-9_]*=)$' | wc -l | tr -d ' ')
check "template lines are comments or empty NAME=" "$([[ $bad -eq 0 ]]; echo $?)"
nocomment=$(awk '/^[A-Z]/ && prev !~ /^#/ {n++} {prev=$0} END {print n+0}' "$tpl" "$personal_tpl")
check "every variable has a comment line above it" "$([[ $nocomment -eq 0 ]]; echo $?)"
shapes='ghp_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|AKIA[0-9A-Z]{16}|xox[abprs]-[A-Za-z0-9-]{10,}|-----BEGIN [A-Z ]*PRIVATE KEY|eyJ[A-Za-z0-9_-]{15,}\.[A-Za-z0-9_-]{10,}|sk-[A-Za-z0-9_-]{20,}|ATATT[A-Za-z0-9_=-]{20,}|AIza[0-9A-Za-z_-]{30,}'
# A key prefix must start a token; task-* CSS classes contain the substring sk-.
shapes="(^|[^[:alnum:]_])($shapes)"
if git -C "$repo" rev-parse >/dev/null 2>&1; then files=$(git -C "$repo" ls-files -co --exclude-standard); else files=$(cd "$repo" && find . -type f -not -path './.git/*'); fi
hits=$(cd "$repo" && echo "$files" | grep -v 'secrets_test.sh$' | xargs grep -lEI "$shapes" 2>/dev/null | wc -l | tr -d ' ')
check "no secret-shaped strings in the repo" "$([[ $hits -eq 0 ]]; echo $?)"
check "the shape check can fail" "$(printf 'x ghp_%s\n' "$(printf 'a%.0s' {1..30})" | grep -qE "$shapes"; echo $?)"
check "CSS class names are not key prefixes" "$(printf 'task-%s\n' "$(printf 'a%.0s' {1..30})" | grep -qE "$shapes"; [[ $? -eq 1 ]]; echo $?)"
for prefix in ghp_ sk-; do
  for before in '' '"' '=' ':'; do
    check "detects $prefix after delimiter '$before'" "$(printf '%s%s%s\n' "$before" "$prefix" "$(printf 'a%.0s' {1..30})" | grep -qE "$shapes"; echo $?)"
  done
done

# 8. A private overlay in templates.d adds names (and a derived line) without touching the repo.
h=$(new_home)
mkdir -p "$(sec "$h")/templates.d"
printf '# Token for a private service.\nREMOTE_TOKEN=\n# Header built from it.\nREMOTE_AUTH="Prefix ${REMOTE_TOKEN}"\n' >"$(sec "$h")/templates.d/remote.example"
printf 'PERSONAL_OVERLAY_TOKEN=\n' >"$(sec "$h")/templates.d/50-account-personal.env.example"
printf 'WORK_OVERLAY_TOKEN=\n' >"$(sec "$h")/templates.d/50-account-work.env.example"
printf 'LEGACY_TOKEN=\n' >"$(sec "$h")/templates.d/legacy.example"
printf 'LEGACY_NPM_TOKEN=\n' >"$(sec "$h")/templates.d/legacy-npm.example"
out=$(run "$h" --secrets)
check "personal overlay goes only to personal" "$(grep -q '^PERSONAL_OVERLAY_TOKEN=$' "$(sec "$h")/personal.env" && ! grep -q '^PERSONAL_OVERLAY_TOKEN=' "$(sec "$h")/work.env"; echo $?)"
check "legacy overlays remain work-owned" "$(grep -q '^LEGACY_TOKEN=$' "$(sec "$h")/work.env" && grep -q '^LEGACY_NPM_TOKEN=$' "$(sec "$h")/work.env" && grep -q '^WORK_OVERLAY_TOKEN=$' "$(sec "$h")/work.env" && ! grep -qE '^(LEGACY_TOKEN|LEGACY_NPM_TOKEN|WORK_OVERLAY_TOKEN|REMOTE_TOKEN)=' "$(sec "$h")/personal.env"; echo $?)"
check "overlay names are written to a fresh work.env" "$(grep -q '^REMOTE_TOKEN=$' "$(sec "$h")/work.env"; echo $?)"
check "overlay name reported empty" "$(grep -q 'REMOTE_TOKEN: empty' <<<"$out"; echo $?)"
check "overlay derived variable is not called empty" "$(grep -q 'REMOTE_AUTH: set (derived)' <<<"$out"; echo $?)"
out=$(default_run "$h")
check "hint names the overlay variable" "$(grep -q '^secrets: empty in work.env: .*REMOTE_TOKEN' <<<"$out"; echo $?)"
check "hint skips the derived overlay variable" "$(grep -q 'REMOTE_AUTH' <<<"$out"; [[ $? -ne 0 ]]; echo $?)"
h=$(new_home)
out=$(run "$h" --secrets)
check "no overlays leave both fresh stores uncreated" "$([[ ! -e $(sec "$h")/work.env && ! -e $(sec "$h")/personal.env ]]; echo $?)"

# 9. A pack added after work.env exists: its names are appended, nothing else changes.
h=$(new_home)
work_overlay "$h"
run "$h" --secrets >/dev/null
printf 'JIRA_API_TOKEN=%s\n' "$FAKE" >>"$(sec "$h")/work.env"
mkdir -p "$(sec "$h")/templates.d"
printf '# Late pack token.\nLATE_TOKEN=\n' >"$(sec "$h")/templates.d/50-late.example"
out=$(run "$h" --secrets --dry-run)
check "dry run announces the append but writes nothing" "$(grep -q '^append .*LATE_TOKEN' <<<"$out" && ! grep -q '^LATE_TOKEN=' "$(sec "$h")/work.env"; echo $?)"
run "$h" --secrets >/dev/null
check "a later pack's name is appended" "$(grep -q '^LATE_TOKEN=$' "$(sec "$h")/work.env"; echo $?)"
check "its comment comes with it" "$(grep -q '^# Late pack token.$' "$(sec "$h")/work.env"; echo $?)"
check "an earlier value survives the append" "$(grep -q "^JIRA_API_TOKEN=$FAKE$" "$(sec "$h")/work.env"; echo $?)"

# 10. The same name in two overlays is written once, and the lower order wins; a name that only
# one overlay declares still lands.
h=$(new_home)
mkdir -p "$(sec "$h")/templates.d"
printf '# First pack token.\nDUP_TOKEN=\n' >"$(sec "$h")/templates.d/10-first.env.example"
printf '# Second pack token.\nDUP_TOKEN=\nOTHER=\n' >"$(sec "$h")/templates.d/20-second.env.example"
out=$(run "$h" --secrets)
check "a duplicate name is written once" "$([[ $(grep -c '^DUP_TOKEN=' "$(sec "$h")/work.env") -eq 1 ]]; echo $?)"
check "the lower order's comment wins" "$(grep -q '^# First pack token.$' "$(sec "$h")/work.env"; echo $?)"
check "a non-duplicate overlay name still lands" "$(grep -q '^OTHER=$' "$(sec "$h")/work.env"; echo $?)"

echo "SECRETS TEST: $pass passed, ${#failures[@]} failed"
for f in ${failures[@]+"${failures[@]}"}; do echo "  FAIL: $f"; done
[[ ${#failures[@]} -eq 0 ]]
