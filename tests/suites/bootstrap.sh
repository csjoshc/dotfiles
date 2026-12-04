# shellcheck shell=bash disable=SC2154,SC2034 # run.sh defines and reads the shared variables
# Sourced by tests/run.sh, which defines repo, workers, no_slow, status and report.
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
  # The e2e tier runs in a pass of its own: a browser test starts a server and Chrome, so it never
  # shares the pool that is CPU-bound. Measured 136 s in one pool, 97 s split (2026-12-04, 16-core
  # ext4 checkout, 2,675 tests). --fast leaves e2e out and stays one pass.
  local marks=("not e2e" "e2e")
  if (( no_slow )); then
    marks=("not e2e and not slow")
  elif (( TESTS_PROFILE )); then
    marks=("")  # one pass: the census wants the whole run in the controller
  fi
  # xdist keeps the counts in its worker, whose summary no one prints: the census runs in the controller.
  if (( TESTS_PROFILE )); then
    census=(-p spawn_profile -p no:xdist)
    plugin=(env "PYTHONPATH=$repo/skills/tdd/scripts")
    parallel=()
  fi
  local mark filter
  for mark in "${marks[@]}"; do
    filter=()
    [[ -n $mark ]] && filter=(-m "$mark")
    basetemp=$(mktemp -d)
    rc=0
    out=$(cd "$repo" && ${plugin[@]+"${plugin[@]}"} uv run -q -- python -B -m pytest -q ${parallel[@]+"${parallel[@]}"} --basetemp "$basetemp" \
            ${filter[@]+"${filter[@]}"} ${census[@]+"${census[@]}"} "${ignore[@]}" 2>&1) || rc=$?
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
  done
}
