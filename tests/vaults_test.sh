#!/usr/bin/env bash
# Exercise the Mac bootstrap's public Obsidian vault setup path in a throwaway home.
set -euo pipefail
repo=$(cd "$(dirname "$0")/.." && pwd)
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
copy=$tmp/repo
home=$tmp/home
vault=$tmp/notes
mkdir -p "$copy" "$home" "$vault"
rsync -a --exclude .git --exclude .venv "$repo/" "$copy/"
git -C "$copy" init -q
git -C "$copy" add -A
git -C "$copy" -c user.name=t -c user.email=t@t -c commit.gpgsign=false commit -qm copy

mkdir -p "$vault/.obsidian"
printf '{"theme":"local"}\n' >"$vault/.obsidian/appearance.json"
printf '["obsidian-excalidraw-plugin"]\n' >"$vault/.obsidian/community-plugins.json"
printf '.DS_Store\nCompanies/*\n' >"$vault/.gitignore"

if ! out=$(HOME=$home BOOTSTRAP_VAULTS_DIR="$home/.config/bootstrap/vaults.d" \
  BOOTSTRAP_OBSIDIAN_BASE="$copy/obsidian" "$copy/bootstrap.sh" --add-vault "$vault" 2>&1); then
  printf '%s\n' "$out"
  exit 1
fi
[[ -L $home/.config/bootstrap/vaults.d/notes ]]
[[ $(readlink "$home/.config/bootstrap/vaults.d/notes") == "$vault" ]]
[[ $(cat "$vault/.obsidian/appearance.json") == '{"theme":"local"}' ]]
[[ -f $vault/.obsidian/community-plugins.json ]]
[[ ! -e $vault/.obsidian/vault.gitignore ]]
grep -q '^.obsidian/workspace.json$' "$vault/.gitignore"
grep -q '^Companies/\*$' "$vault/.gitignore"

status=$(HOME=$home BOOTSTRAP_VAULTS_DIR="$home/.config/bootstrap/vaults.d" \
  BOOTSTRAP_OBSIDIAN_BASE="$copy/obsidian" "$copy/bootstrap.sh" --status || true)
grep -q '^DRIFT .*appearance.json' <<<"$status"
grep -q '^vault  notes .*missing=0$' <<<"$status"

HOME=$home BOOTSTRAP_VAULTS_DIR="$home/.config/bootstrap/vaults.d" \
  BOOTSTRAP_OBSIDIAN_BASE="$copy/obsidian" "$copy/bootstrap.sh" --add-vault "$vault" --update >/dev/null
[[ $(cat "$vault/.obsidian/appearance.json") != '{"theme":"local"}' ]]
grep -q '"obsidian-excalidraw-plugin"' "$vault/.obsidian/community-plugins.json"
python3 - "$vault/.obsidian/snippets/style.css" <<'PY'
from pathlib import Path
import sys
p=Path(sys.argv[1])
p.write_bytes(p.read_bytes().replace(b'\n', b'\r\n'))
PY
status=$(HOME=$home BOOTSTRAP_VAULTS_DIR="$home/.config/bootstrap/vaults.d" \
  BOOTSTRAP_OBSIDIAN_BASE="$copy/obsidian" "$copy/bootstrap.sh" --status || true)
! grep -q '^DRIFT' <<<"$status"
grep -q '^vault  notes .*drift=0 missing=0$' <<<"$status"

printf '{"theme":"captured"}\n' >"$vault/.obsidian/appearance.json"
HOME=$home BOOTSTRAP_VAULTS_DIR="$home/.config/bootstrap/vaults.d" \
  BOOTSTRAP_OBSIDIAN_BASE="$copy/obsidian" "$copy/bootstrap.sh" --capture-vault "$vault" >/dev/null
[[ $(cat "$copy/obsidian/appearance.json") == '{"theme":"captured"}' ]]

HOME=$home BOOTSTRAP_VAULTS_DIR="$home/.config/bootstrap/vaults.d" \
  BOOTSTRAP_OBSIDIAN_BASE="$copy/obsidian" "$copy/bootstrap.sh" --remove-vault "$vault" >/dev/null
[[ ! -L $home/.config/bootstrap/vaults.d/notes ]]
[[ -d $vault ]]
[[ $out == *'registered'* ]]
echo 'VAULTS TEST: 6 passed, 0 failed'
