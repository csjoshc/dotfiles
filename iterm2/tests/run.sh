#!/usr/bin/env bash
# iTerm2 tests; tests/run.sh runs every suite, this one included (tests/suites/iterm2.sh).
#   logic_test.py    the Dynamic Profile mapping
#   daemon_test.py   the daemon against a fake iTerm2 API
#   notify_test.sh   notify.sh in both modes, every call pinned to a temp tty
#   install_test.sh  install.sh against a throwaway home: 8 s of process starts, so the slow tier
#                    (TESTS_FAST=1, tests/run.sh --fast, leaves it out), and macOS only
# One test file as the argument (iterm2/tests/logic_test.py) runs that file's section alone; test-impact.toml
# makes each test file a unit that way. A file no section runs is an error, so a new one has to be added here.
set -u
here=$(cd "$(dirname "$0")" && pwd)
. "$here/../../tests/host_env.sh"
. "$here/../../tests/failure_names.sh"
only=${1-} ran=0 status=0
# Dark mode unless a test writes the file, as in wezterm/tests/run.sh: with the terminal toggled to light,
# the mapping test read the live appearance file and failed on the Mocha background.
state=$(mktemp -d)
trap 'rm -rf "$state"' EXIT
export XDG_STATE_HOME=$state
want() { # want <file under iterm2/>: whether its section runs
  [[ -z $only || $only == "iterm2/$1" ]] || return 1
  ran=1
}
fail() { # fail <file> <output>: the section failed; the push gate needs a name for it
  status=1
  name_failure "$@"
}
# A shell test passes when its summary line reports " 0 failed".
shell_test() { # shell_test <section> <file>
  local out
  echo "== $1"
  out=$("$here/$2" 2>&1)
  echo "$out" | tail -4
  grep -q " 0 failed" <<<"$out" || fail "iterm2/tests/$2" "$out"
}

if want tests/logic_test.py; then
  echo "== iTerm2 mapping"
  out=$(python3 -B -I "$here/logic_test.py" 2>&1) || fail iterm2/tests/logic_test.py "$out"
  echo "$out" | tail -6
fi
if want tests/daemon_test.py; then
  echo "== iTerm2 daemon (fake API)"
  out=$(python3 -B -I "$here/daemon_test.py" 2>&1) || fail iterm2/tests/daemon_test.py "$out"
  echo "$out" | tail -6
fi
want tests/notify_test.sh && shell_test "iTerm2 notify dual-mode" notify_test.sh
# install.sh writes ~/Library/Application Support and drives AppleScript, so it is macOS only.
if want tests/install_test.sh; then
  if [[ ${TESTS_FAST:-0} == 1 ]]; then echo "== iTerm2 installer: skipped (slow tier)"
  elif [[ $(uname -s) != Darwin ]]; then echo "== iTerm2 installer: skipped (macOS only)"
  else shell_test "iTerm2 installer" install_test.sh; fi
fi

if [[ -n $only && $ran == 0 ]]; then
  echo "iterm2/tests/run.sh: no section runs $only" >&2
  exit 2
fi
exit $status
