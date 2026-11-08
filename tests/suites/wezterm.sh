# shellcheck shell=bash disable=SC2154,SC2034 # run.sh defines and reads the shared variables
# Sourced by tests/run.sh, which defines repo, changed, workers, not_e2e, status, suite and report.
run_wezterm() {
  # The suite drives the app, so only the macOS host can run it; Linux has no app to drive.
  if [[ $(uname -s) != Darwin ]]; then
    report wezterm skip "unsupported: the suite drives the WezTerm app on macOS"
    return
  fi
  if [[ ! -x ${WEZTERM_BIN:-/Applications/WezTerm.app/Contents/MacOS/wezterm} ]]; then
    report wezterm skip "missing: WezTerm.app (./bootstrap.sh --wezterm)"
    return
  fi
  echo "== terminal binding reference"
  python3 -B -I "$repo/tests/terminal_bindings_test.py" || status=1
  # --strict fails a missing docker engine in the WSL bridge section, as it does for a skipped suite.
  WEZTERM_TEST_STRICT=$strict "$repo/wezterm/tests/run.sh" || status=1
}
