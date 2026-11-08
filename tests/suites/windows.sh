# shellcheck shell=bash disable=SC2154,SC2034 # run.sh defines and reads the shared variables
# Sourced by tests/run.sh, which defines repo, changed, workers, not_e2e, status, suite and report.
# windows/tests/run.ps1 under PowerShell 7: native on Linux, elsewhere in the Ubuntu container
# (tests/container/run.sh); --fast leaves it out on both. Without -AllFrontends: the frontends need Windows and WSL.
run_windows() {
  fast_skip windows && return
  if [[ $(uname -s) == Linux ]]; then
    if ! command -v pwsh >/dev/null; then
      report windows skip "missing: pwsh"
      return
    fi
    pwsh -NoProfile -File "$repo/windows/tests/run.ps1" || status=1
    return
  fi
  container_suite windows pwsh -NoProfile -File windows/tests/run.ps1
}
