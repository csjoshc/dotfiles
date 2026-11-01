#!/usr/bin/env bash
# Tests for tests/live.sh: each *_live.py module is gated on the tools it needs, not on the OS,
# and reports pass/fail/skip in the tests/run.sh format.
set -u
here=$(cd "$(dirname "$0")" && pwd)
pass=0
failures=()

check() { # check <name> <condition exit status>
  if [[ $2 -eq 0 ]]; then pass=$((pass + 1)); else failures+=("$1"); fi
}
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
# A PATH with python3 only, so every agent CLI and tmux count as missing.
mkdir "$tmp/bin" "$tmp/suite"
for b in python3 bash grep basename dirname mktemp sed head uname; do ln -s "$(command -v $b)" "$tmp/bin/$b"; done
cat > "$tmp/suite/codex_probe_live.py" <<'EOF'
import unittest
class T(unittest.TestCase):
    def test_runs(self): pass
EOF
cat > "$tmp/suite/plain_probe_live.py" <<'EOF'
import unittest
class T(unittest.TestCase):
    def test_runs(self): pass
EOF
cat > "$tmp/suite/git_hooks_probe_live.py" <<'EOF'
import subprocess, unittest  # noqa: E401
class T(unittest.TestCase):
    def test_runs(self): subprocess.run(['tmux', '-V'])
EOF
cat > "$tmp/suite/broken_probe_live.py" <<'EOF'
import unittest
class T(unittest.TestCase):
    def test_runs(self): self.fail('no')
EOF
cat > "$tmp/suite/helper_support.py" <<'EOF'
import subprocess
def mux(): subprocess.run(['tmux', '-V'])
EOF
cat > "$tmp/suite/indirect_probe_live.py" <<'EOF'
import unittest
from helper_support import mux
class T(unittest.TestCase):
    def test_runs(self): mux()
EOF

cat > "$tmp/suite/proc_probe_live.py" <<'EOF'
# live: linux-only (reads /proc)
import unittest
class T(unittest.TestCase):
    def test_runs(self): pass
EOF

out=$(LIVE_OS=Darwin PATH=$tmp/bin "$here/live.sh" "$tmp/suite" 2>&1)
check "a linux-only module skips on macOS with its reason" "$(grep -q '^skip proc_probe_live: linux-only (reads /proc)' <<<"$out"; echo $?)"
out=$(LIVE_OS=Linux PATH=$tmp/bin "$here/live.sh" "$tmp/suite" 2>&1)
check "a linux-only module runs on Linux" "$(grep -q '^pass proc_probe_live' <<<"$out"; echo $?)"
rm "$tmp/suite/proc_probe_live.py"

out=$(PATH=$tmp/bin "$here/live.sh" "$tmp/suite" 2>&1); rc=$?
check "an agent-prefixed module skips when its CLI is missing" "$(grep -q '^skip codex_probe_live: missing: codex' <<<"$out"; echo $?)"
check "a module that shells out to tmux skips when tmux is missing" "$(grep -q '^skip git_hooks_probe_live: missing: tmux' <<<"$out"; echo $?)"
check "a tool named only in an imported sibling module still gates" "$(grep -q '^skip indirect_probe_live: missing: tmux' <<<"$out"; echo $?)"
check "a module with no prerequisite runs and passes" "$(grep -q '^pass plain_probe_live' <<<"$out"; echo $?)"
check "a failing module reports fail" "$(grep -q '^fail broken_probe_live' <<<"$out"; echo $?)"
check "the summary counts every module" "$(grep -q '^1 passed, 1 failed, 3 skipped' <<<"$out"; echo $?)"
check "a failing module fails the run" "$(( rc == 1 ? 0 : 1 ))"

rm "$tmp/suite/broken_probe_live.py"
out=$(PATH=$tmp/bin "$here/live.sh" "$tmp/suite" 2>&1); rc=$?
check "skips alone exit 0" "$(( rc == 0 ? 0 : 1 ))"
out=$(PATH=$tmp/bin "$here/live.sh" --strict "$tmp/suite" 2>&1); rc=$?
check "--strict fails on a missing prerequisite" "$(( rc == 1 ? 0 : 1 ))"

mkdir "$tmp/empty"
out=$(PATH=$tmp/bin "$here/live.sh" "$tmp/empty" 2>&1); rc=$?
check "an empty suite cannot report success" "$(( rc != 0 ? 0 : 1 ))"

echo "LIVE RUNNER TEST: $pass passed, ${#failures[@]} failed"
for f in ${failures[@]+"${failures[@]}"}; do echo "  FAIL: $f"; done
[[ ${#failures[@]} -eq 0 ]]
