# shellcheck shell=bash disable=SC2154,SC2034 # run.sh defines and reads the shared variables
# Sourced by tests/run.sh, which defines repo, changed, workers, not_e2e, status, suite and report.
run_wsl() {
  if [[ $(uname -s) != Linux ]]; then
    report wsl skip "unsupported (Linux only; run wsl/tests/run.sh in Ubuntu)"
    return
  fi
  local flag=(); [[ $strict -eq 1 ]] && flag=(--strict)
  "$repo/wsl/tests/run.sh" "${flag[@]}" || status=1
}
