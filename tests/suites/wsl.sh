# shellcheck shell=bash disable=SC2154,SC2034 # run.sh defines and reads the shared variables
# Sourced by tests/run.sh, which defines repo, workers, not_e2e, status and report.
# Native on Linux; elsewhere in the Ubuntu container (tests/container/run.sh). --fast leaves it out on both.
run_wsl() {
  fast_skip wsl && return
  local flag=(); [[ $strict -eq 1 ]] && flag=(--strict)
  if [[ $(uname -s) == Linux ]]; then
    "$repo/wsl/tests/run.sh" ${flag[@]+"${flag[@]}"} || status=1
    return
  fi
  container_suite wsl bash wsl/tests/run.sh ${flag[@]+"${flag[@]}"}
}
