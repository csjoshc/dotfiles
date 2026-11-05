# shellcheck shell=bash disable=SC2154,SC2034 # run.sh defines and reads the shared variables
# Sourced by tests/run.sh, which defines repo, changed, workers, not_e2e, status, suite and report.
run_warp() {
  local out
  echo "== Warp merge rules"
  out=$(python3 -B -I "$repo/warp/tests/config_test.py" 2>&1) || status=1
  echo "$out" | tail -3
  # The installer runs against a throwaway home: seconds of process starts, so the slow tier.
  if [[ ${TESTS_FAST:-0} == 1 ]]; then echo "== Warp installer: skipped (slow tier)"
  else suite "Warp installer" "$repo/warp/tests/install_test.sh"; fi
  suite "Warp notify" "$repo/warp/tests/notify_test.sh"
}
