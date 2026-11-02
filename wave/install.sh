#!/usr/bin/env bash
# Configure Wave on macOS: owned keys in settings.json and termthemes.json, plus the manual
# launcher link. Owns keys, not files; never launches Wave or changes the default terminal.
# The shell hook needs no install step: zsh/zshrc sources wave/local.zsh inside a Wave block.
# Usage: install.sh [--dry-run | --check] [--replace-owned]
set -euo pipefail
HERE=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
mode=() replace=()
for arg in "$@"; do
  case $arg in
    --dry-run) mode=(--dry-run) ;;
    --check) mode=(--status) ;;
    --replace-owned) replace=(--replace-owned) ;;
    *) echo "usage: install.sh [--dry-run | --check] [--replace-owned]" >&2; exit 2 ;;
  esac
done
app=/Applications/Wave.app
[[ -d $app ]] || { echo "skip     Wave not installed (brew install --cask wave)"; exit 0; }
version=$(/usr/libexec/PlistBuddy -c 'Print CFBundleShortVersionString' "$app/Contents/Info.plist")
if [[ $version != 0.14.5 ]]; then
  echo "FAIL     Wave $version is unverified; this adapter targets 0.14.5. Config left untouched." >&2
  exit 1
fi
echo "ok       Wave $version"
bad=0
python3 -B "$HERE/config.py" --local ${mode[@]+"${mode[@]}"} ${replace[@]+"${replace[@]}"} || bad=1
link=$HOME/.local/bin/wave-launch
if [[ -L $link && $(readlink "$link") == "$HERE/start.sh" ]]; then
  echo "ok       launcher $link"
elif [[ -e $link || -L $link ]]; then
  echo "FAIL     $link exists and differs; preserved"; bad=1
elif [[ ${mode[*]-} == *--status* ]]; then
  echo "FAIL     launcher $link missing; rerun wave/install.sh"; bad=1
elif [[ ${mode[*]-} == *--dry-run* ]]; then
  echo "[dry-run] link $link -> $HERE/start.sh"
else
  mkdir -p "$HOME/.local/bin"; ln -s "$HERE/start.sh" "$link"; echo "linked   $link"
fi
exit "$bad"
