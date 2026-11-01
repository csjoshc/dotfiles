#!/usr/bin/env bash
# MCP onboarding through the full bootstrap entry point, with isolated homes and sync call-outs.
set -eu
here=$(cd "$(dirname "$0")" && pwd)
repo=$(dirname "$here")
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
rsync -a --exclude .git --exclude .worktrees "$repo/" "$tmp/repo/"
repo=$tmp/repo
mkdir -p "$tmp/bin"
printf '#!/bin/sh\nexit 0\n' >"$tmp/bin/brew"
cp "$tmp/bin/brew" "$tmp/bin/code"
chmod +x "$tmp/bin/"*
python_bin=$(command -v python3.12 || command -v python3)
ln -s "$python_bin" "$tmp/bin/python3"
cat >"$tmp/bin/omp" <<'OMP'
#!/bin/sh
[[ $1 == --version ]] && { echo 'omp/18.12.2'; exit 0; }
exit 0
OMP
chmod +x "$tmp/bin/omp"

pass=0
failures=()
check() { if eval "$2"; then pass=$((pass + 1)); else failures+=("$1"); fi; }
new_home() {
  h=$(mktemp -d "$tmp/home.XXXXXX")
  : >"$h/AGENTS.md"
  mkdir -p "$repo/skills/sync/references"
  cat >"$repo/skills/sync/references/mcp.example.json" <<'JSON'
{"_readme":"Starter example", "mcpServers":{"example":{"command":"example", "enabled":true},"disabled":{"command":"other", "enabled":false}}}
JSON
  cat >"$repo/skills/sync/sync.py" <<'PY'
import os, sys
from pathlib import Path
Path(os.environ['HOME'], 'skills-call').write_text(' '.join(sys.argv[1:]))
PY
  cat >"$repo/skills/sync/mcp_sync.py" <<'PY'
import json, os, sys
from pathlib import Path
home = Path(os.environ['HOME'])
json.loads((home / '.secrets/mcp.json').read_text())
(home / 'mcp-call').write_text(' '.join(sys.argv[1:]))
PY
}
run() { HOME=$h PATH=$tmp/bin:$PATH "$repo/bootstrap.sh" "$@"; }

new_home
run --dry-run >"$tmp/out" 2>&1
check 'dry run previews starter creation' 'grep -q "create .*mcp.json" "$tmp/out"'
check 'dry run writes no secrets directory' '[[ ! -e $h/.secrets ]]'
check 'dry run only audits skills' '[[ $(cat "$h/skills-call") == --audit ]]'
check 'dry run does not sync a nonexistent master' '[[ ! -e $h/mcp-call ]]'
run >"$tmp/out" 2>&1
check 'starter is valid JSON retaining template examples' 'python3 -c '\''import json,sys; d=json.load(open(sys.argv[1])); assert d["_readme"].startswith("Starter example"); assert set(d["_exampleServers"]) == {"example","disabled"}'\'' "$h/.secrets/mcp.json"'
check 'starter examples are disabled' 'python3 -c '\''import json,sys; d=json.load(open(sys.argv[1])); assert all(s["enabled"] is False for s in d["_exampleServers"].values())'\'' "$h/.secrets/mcp.json"'
check 'starter has no server entries that could disable existing servers' 'python3 -c '\''import json,sys; assert json.load(open(sys.argv[1]))["mcpServers"] == {}'\'' "$h/.secrets/mcp.json"'
check 'secrets directory is private' '[[ $(stat -f %Lp "$h/.secrets") == 700 ]]'
check 'MCP config is private' '[[ $(stat -f %Lp "$h/.secrets/mcp.json") == 600 ]]'
check 'normal run installs skills rather than auditing' '[[ -f $h/skills-call && ! -s $h/skills-call ]]'
check 'normal run leaves native MCP bindings to reconciliation' '[[ ! -e $h/mcp-call ]]'

# A configured server is the user's choice, including its enabled state and file mode.
mkdir -p "$h/.secrets"
printf '{"mcpServers":{"mine":{"command":"mine","enabled":true}}}\n' >"$h/.secrets/mcp.json"
chmod 640 "$h/.secrets/mcp.json"
cp "$h/.secrets/mcp.json" "$tmp/expected"
run >"$tmp/out" 2>&1
check 'existing config is byte-for-byte preserved' 'cmp -s "$tmp/expected" "$h/.secrets/mcp.json"'
check 'existing config mode is preserved' '[[ $(stat -f %Lp "$h/.secrets/mcp.json") == 640 ]]'

new_home
run --no-sync >"$tmp/out" 2>&1
check 'no-sync skips starter creation and both call-outs' '[[ ! -e $h/.secrets && ! -e $h/skills-call && ! -e $h/mcp-call ]]'

new_home
mkdir -p "$h/.secrets"
ln -s "$h/missing-config" "$h/.secrets/mcp.json"
if run >"$tmp/out" 2>&1; then rc=0; else rc=$?; fi
check 'dangling config link is preserved and reported' '[[ $rc -ne 0 && -L $h/.secrets/mcp.json && ! -e $h/missing-config ]]'

echo "MCP MASTER TEST: $pass passed, ${#failures[@]} failed"
for f in ${failures[@]+"${failures[@]}"}; do echo "  FAIL: $f"; done
[[ ${#failures[@]} -eq 0 ]]
