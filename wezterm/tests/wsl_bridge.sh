#!/usr/bin/env bash
# The WSL bridge and zsh hook check (wsl_bridge_test.py) in the Ubuntu container: the Windows half's
# Linux side needs /proc and a pty, so it runs in Ubuntu like WSL does. wezterm/tests/run.sh calls this.
# TESTS_FAST=1 leaves it out (no container under --fast). No engine (the helper's exit 3) is a note, and
# a failure only under WEZTERM_TEST_STRICT=1, as tests/run.sh --strict fails a skipped suite.
set -u
here=$(cd "$(dirname "$0")" && pwd)
if [[ ${TESTS_FAST:-0} == 1 ]]; then
  echo "== WSL bridge and zsh hook: left out under --fast (container); tests/run.sh without it runs it"
  exit 0
fi
echo "== WSL bridge and zsh hook (Linux container)"
out=$("$here/../../tests/container/run.sh" python3 -B wezterm/tests/wsl_bridge_test.py 2>&1)
case $? in
  0) echo "$out" | tail -1 ;;
  # The helper's last line names what is missing.
  3) echo "WSL BRIDGE: $(tail -1 <<<"$out")"
     [[ ${WEZTERM_TEST_STRICT:-0} == 1 ]] && exit 1 ;;
  *) echo "$out"; exit 1 ;;
esac
exit 0
