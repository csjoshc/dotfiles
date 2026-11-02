#!/usr/bin/env bash
# Shared skills are versioned with the checkout; setup never clones or pulls a second repo.
set -eu
here=$(cd "$(dirname "$0")" && pwd)
repo=$(dirname "$here")
boot=${BOOTSTRAP_TEST_SCRIPT:-$repo/bootstrap.sh}
. "$here/lib/fixture.sh"
fixture_init
mkdir -p "$tmp/empty-skills"
h=$(mktemp -d "$tmp/home.XXXXXX")
skills_root=$(cd "$repo/skills" && pwd -P)
mkdir -p "$h/.skills"
echo legacy >"$h/.skills/marker"
out=$(HOME="$h" PATH="$tmp/bin:$PATH" "$boot" --dry-run 2>&1)
if [[ $out == *"Skills: $skills_root"* ]] && [[ $out != *"git clone"* ]] &&
   [[ $(cat "$h/.skills/marker") == legacy ]]; then
  echo 'SKILLS STORE TEST: 3 passed, 0 failed'
else
  echo 'SKILLS STORE TEST: 0 passed, 3 failed'
  printf '%s\n' "$out" | rg 'skills|sync:|Done' || true
  exit 1
fi
