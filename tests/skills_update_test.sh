#!/usr/bin/env bash
# Skills updates use local Git repositories and throwaway homes, never the real ~/.skills.
set -eu
here=$(cd "$(dirname "$0")" && pwd)
repo=$(dirname "$here")
boot=${BOOTSTRAP_TEST_SCRIPT:-$repo/bootstrap.sh}
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
mkdir -p "$tmp/bin" "$tmp/source/sync"
printf '#!/bin/sh\nexit 0\n' >"$tmp/bin/brew"
cp "$tmp/bin/brew" "$tmp/bin/code"
chmod +x "$tmp/bin/"*
cat >"$tmp/bin/omp" <<'OMP'
#!/bin/sh
[[ $1 == --version ]] && { echo 'omp/18.12.2'; exit 0; }
exit 0
OMP
chmod +x "$tmp/bin/omp"

export PATH="$tmp/bin:$PATH"
export GIT_CONFIG_NOSYSTEM=1 GIT_CONFIG_GLOBAL=/dev/null
pass=0
failures=()
check() {
  if eval "$2"; then pass=$((pass + 1)); else failures+=("$1"); fi
}
commit() {
  git -C "$tmp/source" add -A
  git -C "$tmp/source" -c user.name=test -c user.email=test@example.test -c commit.gpgsign=false commit -qm "$1"
}
run() { HOME=$h SKILLS_REPO=$tmp/source "$boot" "$@"; }
new_home() { h=$(mktemp -d "$tmp/home.XXXXXX"); : >"$h/AGENTS.md"; }
git init -q "$tmp/source"
printf 'import os\nopen(os.environ["HOME"] + "/sync.log", "a").write("synced\\n")\n' >"$tmp/source/sync/sync.py"
printf 'pass\n' >"$tmp/source/sync/mcp_sync.py"
echo initial >"$tmp/source/version"
commit initial

new_home
run >"$tmp/out" 2>&1
check 'missing checkout is cloned and synced' '[[ -f $h/sync.log ]]'
old=$(git -C "$h/.skills" rev-parse HEAD)
echo updated >"$tmp/source/version"
commit update
latest=$(git -C "$tmp/source" rev-parse HEAD)
run --dry-run >"$tmp/out" 2>&1
check 'dry run leaves HEAD unchanged' '[[ $(git -C "$h/.skills" rev-parse HEAD) == "$old" ]]'
check 'dry run previews the update' 'grep -q "\[dry-run\].*pull.*--ff-only" "$tmp/out"'
run >"$tmp/out" 2>&1
check 'clean checkout fast-forwards' '[[ $(git -C "$h/.skills" rev-parse HEAD) == "$latest" ]]'

echo newer >"$tmp/source/version"; commit newer
echo local >"$h/.skills/version"
run >"$tmp/out" 2>&1
check 'tracked edits survive' '[[ $(cat "$h/.skills/version") == local && $(git -C "$h/.skills" rev-parse HEAD) == "$latest" ]]'
check 'tracked edits are reported' 'grep -q "skills:.*local changes.*update skipped" "$tmp/out"'
git -C "$h/.skills" checkout -- version
echo local >"$h/.skills/untracked"
run >"$tmp/out" 2>&1
check 'untracked files prevent updating' '[[ -f $h/.skills/untracked && $(git -C "$h/.skills" rev-parse HEAD) == "$latest" ]]'
rm "$h/.skills/untracked"
echo local >"$h/.skills/local-commit"
git -C "$h/.skills" add local-commit
git -C "$h/.skills" -c user.name=test -c user.email=test@example.test -c commit.gpgsign=false commit -qm local
local_head=$(git -C "$h/.skills" rev-parse HEAD)
if run >"$tmp/out" 2>&1; then rc=0; else rc=$?; fi
check 'diverged histories are not merged or reset' '[[ $(git -C "$h/.skills" rev-parse HEAD) == "$local_head" ]]'
check 'failed update reports incomplete setup' '[[ $rc -ne 0 ]] && grep -q "Incomplete" "$tmp/out"'

new_home
mkdir -p "$h/.skills"; echo keep >"$h/.skills/local"
if run >"$tmp/out" 2>&1; then rc=0; else rc=$?; fi
check 'non-Git skills directory is preserved' '[[ $(cat "$h/.skills/local") == keep && ! -e $h/.skills/.git ]]'
check 'missing sync scripts report incomplete setup' '[[ $rc -ne 0 ]] && grep -q "Incomplete" "$tmp/out"'

new_home
mkdir -p "$h/.skills/sync"
printf 'import sys\nsys.exit(1)\n' >"$h/.skills/sync/sync.py"
if HOME=$h SKILLS_REPO= "$boot" >"$tmp/out" 2>&1; then rc=0; else rc=$?; fi
check 'sync failure reports incomplete setup' '[[ $rc -ne 0 ]] && grep -q "Incomplete" "$tmp/out"'
new_home
run --no-sync >"$tmp/out" 2>&1
check 'explicit no-sync permits absent scripts' 'grep -q "sync: skipped" "$tmp/out"'

# A checkout without sync must acquire it on the next run, before syncing.
git -C "$tmp/source" rm -qr sync; commit without-sync
new_home
run --no-sync >"$tmp/out" 2>&1
mkdir -p "$tmp/source/sync"
printf 'import os\nopen(os.environ["HOME"] + "/sync.log", "w").write("new sync\\n")\n' >"$tmp/source/sync/sync.py"
commit add-sync
run >"$tmp/out" 2>&1
check 'existing checkout acquires missing sync before invocation' '[[ -f $h/sync.log ]]'

mkdir -p "$h/.secrets"; echo '{}' >"$h/.secrets/mcp.json"
if run >"$tmp/out" 2>&1; then rc=0; else rc=$?; fi
check 'missing MCP script does not block native reconciliation' '[[ $rc -eq 0 ]] && grep -q "MCP bindings: reconcile" "$tmp/out"'
mkdir -p "$h/.skills/sync"
printf 'import sys\nsys.exit(1)\n' >"$h/.skills/sync/mcp_sync.py"
if HOME=$h SKILLS_REPO= "$boot" >"$tmp/out" 2>&1; then rc=0; else rc=$?; fi
check 'legacy MCP script is not invoked' '[[ $rc -eq 0 ]] && grep -q "MCP bindings: reconcile" "$tmp/out"'

new_home
run --dry-run >"$tmp/out" 2>&1
check 'fresh dry run plans clone without creating checkout' '[[ ! -e $h/.skills ]] && grep -q "\[dry-run\] git clone" "$tmp/out"'
run --no-sync >"$tmp/out" 2>&1
git -C "$h/.skills" checkout -q --detach
if run --no-sync >"$tmp/out" 2>&1; then rc=0; else rc=$?; fi
check 'detached HEAD is preserved and reported' '[[ $rc -ne 0 ]] && ! git -C "$h/.skills" symbolic-ref -q HEAD && grep -q "branch with an upstream" "$tmp/out"'
git -C "$h/.skills" checkout -qb local-only
if run --no-sync >"$tmp/out" 2>&1; then rc=0; else rc=$?; fi
check 'branch without upstream is preserved and reported' '[[ $rc -ne 0 ]] && [[ $(git -C "$h/.skills" branch --show-current) == local-only ]]'
HOME=$h SKILLS_REPO= "$boot" --no-sync >"$tmp/out" 2>&1
check 'empty SKILLS_REPO skips updates' '! grep -q "branch with an upstream" "$tmp/out"'

new_home
run --no-sync >"$tmp/out" 2>&1
old=$(git -C "$h/.skills" rev-parse HEAD)
mv "$tmp/source" "$tmp/offline-source"
if run --no-sync >"$tmp/out" 2>&1; then rc=0; else rc=$?; fi
mv "$tmp/offline-source" "$tmp/source"
check 'unreachable remote preserves checkout and reports failure' '[[ $rc -ne 0 && $(git -C "$h/.skills" rev-parse HEAD) == "$old" ]] && grep -q "fast-forward update failed" "$tmp/out"'

echo "SKILLS UPDATE TEST: $pass passed, ${#failures[@]} failed"
for f in ${failures[@]+"${failures[@]}"}; do echo "  FAIL: $f"; done
[[ ${#failures[@]} -eq 0 ]]
