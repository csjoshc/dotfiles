# shellcheck shell=bash disable=SC2154,SC2034 # run.sh defines and reads the shared variables
# Sourced by tests/run.sh, which defines repo, workers, not_e2e, status and report.
# The app sections need the macOS WezTerm app; the tmux, Herdr, notify and node checks run on any host.
run_wezterm() {
  echo "== terminal binding reference"
  named tests/terminal_bindings_test.py python3 -B -I "$repo/tests/terminal_bindings_test.py" || status=1
  # --strict fails a missing docker engine in the WSL bridge section, as it does for a skipped suite.
  WEZTERM_TEST_STRICT=$strict "$repo/wezterm/tests/run.sh" || status=1
  # The rest passed, but a Mac without the app still cannot run the app sections: strict fails it.
  if [[ $status -eq 0 && $(uname -s) == Darwin && ! -x ${WEZTERM_BIN:-/Applications/WezTerm.app/Contents/MacOS/wezterm} ]]; then
    report wezterm skip "missing: WezTerm.app (./bootstrap.sh --wezterm)"
  fi
}
