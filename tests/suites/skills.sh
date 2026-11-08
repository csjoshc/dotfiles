# shellcheck shell=bash disable=SC2154,SC2034 # run.sh defines and reads the shared variables
# Sourced by tests/run.sh, which defines repo, changed, workers, not_e2e, status, suite and report.
run_skills() {
  if ! command -v uv >/dev/null; then
    report skills skip "missing: uv (Brewfile)"
    return
  fi
  local out basetemp tests=$skills_tests
  basetemp=$(mktemp -d)  # not shared with the bootstrap suite's pytest run, which runs at the same time
  # Tracked files only: packs link their own skills into skills/, and those are not ours to run.
  [[ $tests == all ]] && tests=$(git -C "$repo" ls-files 'skills/**/test_*.py')
  # importlib mode: two test files share the basename test_merge_gate.py. xdist is safe because the
  # root conftest.py gives each worker a HOME and git config of its own.
  local rc=0
  # shellcheck disable=SC2086 # one path per word; tracked paths have no spaces
  out=$(cd "$repo" && uv run -q -- python -B -m pytest -q -p no:cacheprovider -n "$workers" --basetemp "$basetemp" ${not_e2e[@]+"${not_e2e[@]}"} \
    --import-mode=importlib $tests 2>&1) || rc=$?
  # Exit 5 is "nothing collected": under --fast a file that is all slow tests names nothing to run.
  if ((rc == 0 || (rc == 5 && no_slow))); then
    echo "$out" | tail -3
    rm -rf "$basetemp"
  else
    # Exit 7: tests passed but some ran over budget (conftest.py BUDGET_ONLY).
    if ((rc == 7)); then budget=1; else status=1; fi
    pytest_summary "$out" 3
    echo "failed tests' temp dirs kept in $basetemp"
  fi
}
