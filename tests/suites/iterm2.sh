# shellcheck shell=bash disable=SC2154,SC2034 # run.sh defines and reads the shared variables
# Sourced by tests/run.sh, which defines repo, changed, workers, not_e2e, status, suite and report.
run_iterm2() {
  "$repo/iterm2/tests/run.sh" || status=1
}
