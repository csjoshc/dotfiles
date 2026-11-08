# shellcheck shell=bash disable=SC2154,SC2034 # run.sh defines and reads the shared variables
# Sourced by tests/run.sh, which defines repo, changed, workers, not_e2e, status, suite and report.
# Native on Linux; elsewhere in the Ubuntu container (tests/container/run.sh). --fast leaves it out on both.
run_wsl() {
  fast_skip wsl && return
  local flag=(); [[ $strict -eq 1 ]] && flag=(--strict)
  if [[ $(uname -s) == Linux ]]; then
    # Natively the bootstrap suite's pytest run already covers the files the Ubuntu checks repeat.
    local rc=0
    "$repo/wsl/tests/run.sh" "${flag[@]}" --no-shared || rc=$?
    case $rc in 0) ;; 7) budget=1 ;; *) status=1 ;; esac
    return
  fi
  container_suite wsl bash wsl/tests/run.sh ${flag[@]+"${flag[@]}"}
}
