"""lib/failure_names.sh: a check that fails and names no test gets a name the push gate reads."""

import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]


@pytest.mark.parametrize(("command", "status", "named"), [
    ("false", 1, True),
    ("""bash -c 'echo "FAILED (failures=1)"; exit 1'""", 1, False),
    ("true", 0, False),
], ids=["crashed", "named", "passed"])
def test_a_check_gets_a_name_only_when_it_fails_and_names_no_test(command, status, named):
    script = f'. "{REPO}/lib/failure_names.sh"; named some/check_test.py {command}; echo "status $?"'
    done = subprocess.run(["bash", "-c", script], capture_output=True, text=True, timeout=5)
    lines = done.stdout.splitlines()
    assert lines[-1] == f"status {status}"
    assert ("FAILED some/check_test.py::failed-naming-no-test" in lines) is named, done.stdout
