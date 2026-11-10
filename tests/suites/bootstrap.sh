# shellcheck shell=bash disable=SC2154,SC2034 # run.sh defines and reads the shared variables
# Sourced by tests/run.sh, which defines repo, changed, workers, not_e2e, status, suite and report.
run_bootstrap() {
  local out
  # The suite is pytest; without uv, a pass would come from dt lint alone.
  if ! command -v uv >/dev/null; then
    report bootstrap skip "missing: uv (Brewfile)"
    return
  fi
  echo "== dt lint"
  # DT_REPO unset: lint this repo, not a fixture.
  env -u DT_REPO -u DT_MANIFEST python3 -B "$repo/utils/tools/dt.py" lint || status=1

  echo "== Python tests (pytest, pyproject testpaths)"
  # pyproject.toml's testpaths finds every file, so a new one needs no edit here. A file another
  # suite runs by name is ignored, one per line, or it runs twice.
  local ignore=(
    --ignore=tests/terminal_bindings_test.py # wezterm suite
  )
  if [[ -n $changed && ${#pytest_paths[@]} -eq 0 ]]; then
    echo "no pytest group covers this change"
  else
    # A basetemp of its own: suites run at the same time, and pytest runs on one basetemp delete each other's dirs.
    local basetemp rc=0
    basetemp=$(mktemp -d)
    out=$(cd "$repo" && uv run -q -- python -B -m pytest -q -n "$workers" --basetemp "$basetemp" \
            ${not_e2e[@]+"${not_e2e[@]}"} "${ignore[@]}" ${pytest_paths[@]+"${pytest_paths[@]}"} 2>&1) || rc=$?
    # Exit 5 is "nothing collected": under --fast a file that is all slow tests names nothing to run.
    if ((rc == 0 || (rc == 5 && no_slow))); then
      echo "$out" | tail -1
      rm -rf "$basetemp"
    else
      # Exit 7: tests passed but some ran over budget (conftest.py BUDGET_ONLY).
      if ((rc == 7)); then budget=1; else status=1; fi
      pytest_summary "$out" 25
      echo "failed tests' temp dirs kept in $basetemp"
    fi
  fi
}
