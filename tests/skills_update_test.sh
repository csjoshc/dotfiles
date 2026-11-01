#!/usr/bin/env bash
# Shared skills are versioned with the checkout; setup never clones or pulls a second repo.
set -eu
here=$(cd "$(dirname "$0")" && pwd)
repo=$(dirname "$here")
boot=${BOOTSTRAP_TEST_SCRIPT:-$repo/bootstrap.sh}
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
mkdir -p "$tmp/bin" "$tmp/empty-skills"
python_bin=$(command -v python3.12 || command -v python3)
ln -s "$python_bin" "$tmp/bin/python3"
printf '#!/bin/sh\nexit 0\n' >"$tmp/bin/brew"
cp "$tmp/bin/brew" "$tmp/bin/code"
chmod +x "$tmp/bin/brew" "$tmp/bin/code"
cat >"$tmp/bin/omp" <<'OMP'
#!/bin/sh
[[ $1 == --version ]] && { echo 'omp/18.12.2'; exit 0; }
exit 0
OMP
chmod +x "$tmp/bin/omp"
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
