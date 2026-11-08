# shellcheck shell=bash disable=SC2154,SC2034 # run.sh defines and reads the shared variables
# Sourced by tests/run.sh, which defines repo, changed, workers, not_e2e, status, suite and report.
# Native on Linux; elsewhere in the Ubuntu container (tests/container/run.sh).
run_wsl() {
  local flag=(); [[ $strict -eq 1 ]] && flag=(--strict)
  if [[ $(uname -s) == Linux ]]; then
    "$repo/wsl/tests/run.sh" "${flag[@]}" || status=1
    return
  fi
  # The container pass alone is past the 30 s --fast budget.
  if [[ $TESTS_FAST == 1 ]]; then
    report wsl skip "left out under --fast (container suite)"
    return
  fi
  local rc=0
  "$repo/tests/container/run.sh" bash wsl/tests/run.sh ${flag[@]+"${flag[@]}"} || rc=$?
  case $rc in
    0) ;;
    3) report wsl skip "missing: docker (start Docker Desktop or colima start)" ;;
    *) status=1 ;;
  esac
}
