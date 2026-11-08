# shellcheck shell=bash disable=SC2154,SC2034 # run.sh defines and reads the shared variables
# Sourced by tests/run.sh, which defines repo, changed, workers, not_e2e, status, suite and report.
run_iterm2() {
  local out
  echo "== iTerm2 mapping"
  out=$(python3 -B -I "$repo/iterm2/tests/logic_test.py" 2>&1) || status=1
  echo "$out" | tail -6
  echo "== iTerm2 daemon (fake API)"
  out=$(python3 -B -I "$repo/iterm2/tests/daemon_test.py" 2>&1) || status=1
  echo "$out" | tail -6
  suite "iTerm2 notify dual-mode" "$repo/iterm2/tests/notify_test.sh"
  # install.sh writes ~/Library/Application Support and drives AppleScript, so it is macOS only.
  # The installer runs install.sh against a throwaway home: 8 s of process starts, so the slow tier.
  if [[ ${TESTS_FAST:-0} == 1 ]]; then echo "== iTerm2 installer: skipped (slow tier)"
  elif [[ $(uname -s) != Darwin ]]; then echo "== iTerm2 installer: skipped (macOS only)"
  else suite "iTerm2 installer" "$repo/iterm2/tests/install_test.sh"; fi
}
