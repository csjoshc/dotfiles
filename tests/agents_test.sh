#!/usr/bin/env bash
# Tests the repo-owned ~/AGENTS.md link and per-harness pointers against throwaway homes.
set -u
here=$(cd "$(dirname "$0")" && pwd)
repo=$(dirname "$here")
pass=0
failures=()

check() { # check <name> <condition exit status>
  if [[ $2 -eq 0 ]]; then pass=$((pass + 1)); else failures+=("$1"); fi
}
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
copy=$tmp/repo
mkdir -p "$copy"
rsync -a --exclude .git --exclude .worktrees "$repo/" "$copy/"
# The pinned upstream source cache is intentionally absent from this temporary checkout.
printf '[]\n' >"$copy/skills/sync/skill-sources.json"
boot=$copy/bootstrap.sh
master=$copy/agents/AGENTS.md
mkdir -p "$tmp/bin"
printf '#!/bin/sh\nexit 0\n' >"$tmp/bin/brew"
# A no-op code CLI: bootstrap installs VS Code extensions through whatever `code` is on PATH.
printf '#!/bin/sh\nexit 0\n' >"$tmp/bin/code"; chmod +x "$tmp/bin/code"
chmod +x "$tmp/bin/brew"
python_bin=$(command -v python3.12 || command -v python3)
ln -s "$python_bin" "$tmp/bin/python3"
cat >"$tmp/bin/omp" <<'OMP'
#!/bin/sh
[[ $1 == --version ]] && { echo 'omp/18.12.2'; exit 0; }
exit 0
OMP
chmod +x "$tmp/bin/omp"
run() {
  local home=$1
  mkdir -p "$home/.local/bin"
  HOME=$home PATH=$tmp/bin:$PATH "$boot" "${@:2}" 2>&1
}
pointers() { echo "$1/.codex/AGENTS.md" "$1/.config/opencode/AGENTS.md" "$1/.gemini/GEMINI.md"; }
link_points_to() {
  [[ -L $1 ]] || return 1
  [[ $(python3 -c 'import os,sys; p=sys.argv[1]; t=os.readlink(p); print(os.path.abspath(t if os.path.isabs(t) else os.path.join(os.path.realpath(os.path.dirname(p)), t)))' "$1") == \
     $(python3 -c 'import os,sys; print(os.path.abspath(sys.argv[1]))' "$2") ]]
}
relative_target() {
  python3 -c 'import os,sys; print(os.path.relpath(os.path.abspath(sys.argv[1]), os.path.realpath(os.path.dirname(sys.argv[2]))))' "$1" "$2"
}

check "the repo owns the global AGENTS file and it is not empty" "$([[ -s $master ]]; echo $?)"

# 1. Dry run on a clean home creates no agent files but says what it would do.
h=$tmp/dry; mkdir -p "$h"
out=$(run "$h" --dry-run)
check "dry run creates no ~/AGENTS.md" "$([[ ! -e $h/AGENTS.md && ! -L $h/AGENTS.md ]]; echo $?)"
target=$(relative_target "$master" "$h/AGENTS.md")
check "dry run says it would link ~/AGENTS.md to the repo" "$(grep -Fq "link     $h/AGENTS.md -> $target" <<<"$out"; echo $?)"
check "dry run says it would link the harness pointers" "$(grep -q "^link .*\.codex/AGENTS.md" <<<"$out"; echo $?)"

# 2. Fresh home: ~/AGENTS.md links to the repo file and each harness points at ~/AGENTS.md.
h=$tmp/fresh; mkdir -p "$h"
run "$h" >/dev/null
check "~/AGENTS.md is a link to the repo file" "$(link_points_to "$h/AGENTS.md" "$master"; echo $?)"
for p in $(pointers "$h"); do
  check "$(basename "$p") points at ~/AGENTS.md" "$(link_points_to "$p" "$h/AGENTS.md"; echo $?)"
  check "$(basename "$p") reads the repo file content" "$(cmp -s "$p" "$h/AGENTS.md"; echo $?)"
done
check "CLAUDE.md imports ~/AGENTS.md" "$([[ $(cat "$h/.claude/CLAUDE.md") == "@$h/AGENTS.md" ]]; echo $?)"
check "the import target resolves to the repo file" "$(cmp -s "$h/AGENTS.md" "$master"; echo $?)"

# 3. A second run changes nothing and leaves no backups.
out=$(run "$h")
check "rerun reports ok for an AGENTS pointer" "$(grep -q "^ok .*$h/.codex/AGENTS.md" <<<"$out"; echo $?)"
check "rerun makes no backups" "$([[ -z $(find "$h" -name '*.pre-bootstrap.*' -path '*AGENTS*' -o -name '*.pre-bootstrap.*' -name 'CLAUDE*' -o -name '*.pre-bootstrap.*' -name 'GEMINI*') ]]; echo $?)"

# 4. Existing real files are backed up, never lost; an existing CLAUDE.md is left alone.
h=$tmp/existing; mkdir -p "$h/.claude"
echo "my old notes" >"$h/AGENTS.md"
echo "my own claude file" >"$h/.claude/CLAUDE.md"
run "$h" >/dev/null
check "a real ~/AGENTS.md is backed up, not lost" "$([[ $(cat "$h"/AGENTS.md.pre-bootstrap.*) == "my old notes" ]]; echo $?)"
check "~/AGENTS.md now links to the repo file" "$(link_points_to "$h/AGENTS.md" "$master"; echo $?)"
check "existing CLAUDE.md is untouched" "$([[ $(cat "$h/.claude/CLAUDE.md") == "my own claude file" ]]; echo $?)"

# 5. Editing through ~/AGENTS.md (what the memory skill does) lands in the repo copy and shows in every pointer.
h=$tmp/edit; mkdir -p "$h"
run "$h" >/dev/null
echo "<!-- harness probe -->" >>"$h/AGENTS.md"
check "a harness pointer sees the edit" "$(grep -q '<!-- harness probe -->' "$h/.gemini/GEMINI.md"; echo $?)"
check "the edit landed in the repo file" "$(grep -q '<!-- harness probe -->' "$master"; echo $?)"
sed -i.bak '/harness probe/d' "$master" && rm "$master.bak"

# Shared skills live in the checkout; setup does not create a second ~/.skills repo.
h=$tmp/embedded_skills; mkdir -p "$h"
out=$(run "$h" --dry-run)
skills_root=$(cd "$copy/skills" && pwd -P)
check "dry-run syncs from the repo-owned skills tree" "$(grep -Fq "Skills: $skills_root" <<<"$out"; echo $?)"
check "fresh setup creates no separate ~/.skills checkout" "$([[ ! -e $h/.skills && ! -L $h/.skills ]]; echo $?)"

# 6. The memory hook prints the cwd's .memory.md and nothing above it.
hook=$copy/agents/memory-context.sh
mem=$tmp/mem; mkdir -p "$mem/sub"
mkdir -p "$mem/.agent-local" "$mem/sub/.agent-local"
echo "parent fact" >"$mem/.agent-local/memory.md"
check "the hook prints nothing without a cwd memory file" "$([[ -z $(cd "$mem/sub" && bash "$hook") ]]; echo $?)"
echo "cwd fact" >"$mem/sub/.agent-local/memory.md"
out=$(cd "$mem/sub" && bash "$hook")
check "the hook prints the cwd memory file only" "$([[ $out == *'cwd fact'* && $out != *'parent fact'* ]]; echo $?)"

echo "AGENTS TEST: $pass passed, ${#failures[@]} failed"
for f in ${failures[@]+"${failures[@]}"}; do echo "  FAIL: $f"; done
[[ ${#failures[@]} -eq 0 ]]
