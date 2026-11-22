#!/usr/bin/env bash
# Regression: broadcast punctuation keys were remapped (space typed as "=", "-" as ",") after a config
# reload. WezTerm names each key callback user-defined-N by registration order; a pairs() walk made
# that order differ on every load, so ids and characters drifted apart. Each load here is a fresh
# WezTerm process, so a shuffled order shows up as a different id for the same key.
# Run: bash tests/broadcast_ids_test.sh   (needs the WezTerm app)
set -u
here=$(cd "$(dirname "$0")/.." && pwd)
bin=/Applications/WezTerm.app/Contents/MacOS/wezterm
RUNS=6

# A one-shot run starts no config watcher: that blocks for seconds when fseventsd is busy.
ids() {
	"$bin" --config-file "$here/wezterm.lua" --config automatically_reload_config=false show-keys --key-table broadcast 2>/dev/null |
		sed -nE 's/^[[:space:]]+(SHIFT[[:space:]]+)?(Minus|Equal|LeftBracket|RightBracket|Backslash|Semicolon|Quote|Comma|Period|Slash|Grave|Space) \(Physical\).*user-defined-([0-9]+).*/\1\2 \3/p' |
		tr -s ' ' | sort
}

first=$(ids)
passed=0 failed=0
if [[ $(grep -c . <<<"$first") -lt 24 ]]; then
	echo "  FAIL listed only $(grep -c . <<<"$first") punctuation bindings, expected 24"
	failed=1
fi
for ((i = 2; i <= RUNS; i++)); do
	if [[ $(ids) == "$first" ]]; then passed=$((passed + 1)); else
		failed=$((failed + 1))
		echo "  FAIL load $i gave different callback ids for the punctuation keys"
	fi
done
echo "BROADCAST IDS TEST: $passed passed, $failed failed"
[[ $failed -eq 0 ]]
