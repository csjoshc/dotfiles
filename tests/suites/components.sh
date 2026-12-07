# shellcheck shell=bash disable=SC2154,SC2034 # run.sh defines and reads the shared variables
# The board client's component tests (av/web/src/**/*.test.{js,jsx}: one view in a DOM that node holds) on the
# vitest of the runtime `dt up av-runtime` installs. One vitest run for all of them: each file starts a
# worker of its own, about 0.5 s before its first test, so a run per file spends a minute on starts where
# one run spends nine seconds. --fast keeps this suite, because a browser test split into a component test
# moves its cost here and the fast tier is the number that split is judged by.
run_components() {
  local script="$repo/av/web/test-components.sh" out rc=0
  if [[ ! -e $HOME/.local/share/av/web/node_modules/vitest/package.json ]]; then
    report components skip "missing: av-runtime (dt up av-runtime)"
    return
  fi
  if [[ ! -x $script ]]; then
    status=1
    echo "components: no $script, so nothing ran"
    name_failure av/web/test-components.sh
    return
  fi
  out=$(NO_COLOR=1 "$script" 2>&1) || rc=$?
  if ((rc == 0)); then
    echo "$out" | grep -E '^ *(Test Files|Tests|Duration) '
  else
    status=1
    echo "$out" | tail -40
    name_failure av/web/test-components.sh "$out"
  fi
}
