# shellcheck shell=bash disable=SC2154,SC2034 # run.sh defines and reads the shared variables
# Sourced by tests/run.sh, which defines repo, workers, not_e2e, status and report.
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
  # A basetemp of its own: suites run at the same time, and pytest runs on one basetemp delete each other's dirs.
  local basetemp rc=0 census=() plugin=() parallel=(-n "$workers")
  basetemp=$(mktemp -d)
  # xdist keeps the counts in its worker, whose summary no one prints: the census runs in the controller.
  if (( TESTS_PROFILE )); then
    census=(-p spawn_profile -p no:xdist)
    plugin=(env "PYTHONPATH=$repo/skills/tdd/scripts")
    parallel=()
  fi
  out=$(cd "$repo" && ${plugin[@]+"${plugin[@]}"} uv run -q -- python -B -m pytest -q ${parallel[@]+"${parallel[@]}"} --basetemp "$basetemp" \
          ${not_e2e[@]+"${not_e2e[@]}"} ${census[@]+"${census[@]}"} "${ignore[@]}" 2>&1) || rc=$?
  # The census prints before pytest's summary, and both paths print only part of the output: name it here.
  (( TESTS_PROFILE )) && grep -A 34 '^spawn profile:' <<<"$out"
  # Exit 5 is "nothing collected": under --fast a file that is all slow tests names nothing to run.
  if ((rc == 0 || (rc == 5 && no_slow))); then
    echo "$out" | tail -1
    rm -rf "$basetemp"
  else
    status=1
    pytest_summary "$out" 25
    echo "failed tests' temp dirs kept in $basetemp"
  fi
}
