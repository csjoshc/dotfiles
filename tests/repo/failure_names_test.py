"""tests/failure_names.sh: a check that fails and names no test gets a name the push gate reads."""

import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
CRASH = 'python3 -c "import no_such_module"'
SUMMARY = "python3 -c \"import sys; print('FAIL: test_a (m.T.test_a)'); print('FAILED (failures=1)'); sys.exit(1)\""


@pytest.mark.parametrize(("command", "status", "named"), [
    (CRASH, 1, True),  # it never reached a test, so it has no name of its own
    (SUMMARY, 1, False),  # unittest named what failed; a second name would be a failure no list excuses
    ("true", 0, False),
], ids=["crashed", "named by unittest", "passed"])
def test_a_check_gets_a_name_only_when_it_fails_and_names_no_test(command, status, named):
    script = f'. "{REPO}/tests/failure_names.sh"; named some/check_test.py {command}; echo "status $?"'
    done = subprocess.run(["bash", "-c", script], capture_output=True, text=True, timeout=30)
    lines = done.stdout.splitlines()
    assert lines[-1] == f"status {status}"
    assert ("FAILED some/check_test.py::failed-naming-no-test" in lines) is named, done.stdout
