"""tests/failure_names.sh: a check that fails and names no test gets a name the push gate reads."""

import os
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


BUILD = "echo 'container image build failed'; exit 1"
UNITTEST = "echo 'FAIL: test_a (__main__.T.test_a)'; echo 'FAILED (failures=1)'; exit 1"
NO_ENGINE = "echo 'missing: docker (start Docker Desktop or colima start)'; exit 3"
BRIDGE_NAME = "FAILED wezterm/tests/wsl_bridge_test.py::failed-naming-no-test"


@pytest.mark.parametrize(("container", "strict", "status", "named"), [
    (BUILD, "0", 1, True),  # the container never got to the tests
    (UNITTEST, "0", 1, False),
    (NO_ENGINE, "1", 1, True),  # --strict fails the check that did not run, and no test of it has a name
    (NO_ENGINE, "0", 0, False),
    ("echo OK", "0", 0, False),
], ids=["no test ran", "named by unittest", "no engine under strict", "no engine", "passed"])
def test_the_wsl_bridge_check_gets_a_name_only_when_it_fails_and_names_no_test(tmp_path, container, strict, status, named):
    # The script on a container helper that answers as told: the real one needs a docker engine.
    for rel in ("wezterm/tests/wsl_bridge.sh", "tests/failure_names.sh"):
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / rel).write_bytes((REPO / rel).read_bytes())
    helper = tmp_path / "tests/container/run.sh"
    helper.parent.mkdir()
    helper.write_text(f"#!/bin/sh\n{container}\n")
    helper.chmod(0o755)
    done = subprocess.run(["bash", tmp_path / "wezterm/tests/wsl_bridge.sh"], capture_output=True, text=True, timeout=30,
                          env={"PATH": os.environ["PATH"], "TESTS_FAST": "0", "WEZTERM_TEST_STRICT": strict})
    assert done.returncode == status, done.stdout + done.stderr
    assert (BRIDGE_NAME in done.stdout.splitlines()) is named, done.stdout
