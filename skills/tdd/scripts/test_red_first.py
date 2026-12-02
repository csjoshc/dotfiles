import json
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
import red_first  # noqa: E402

# Real git, pytest and background processes: seconds a test, so --fast leaves them out.
pytestmark = pytest.mark.slow

GIT = ["git", "-c", "commit.gpgsign=false", "-c", "user.name=rf-test", "-c", "user.email=test@invalid"]

CALC = "def add(a, b):\n    return a + b\n"
TEST_ADD = "from pkg.calc import add\n\n\ndef test_add():\n    assert add(2, 3) == 5\n"
SUB = CALC + "\n\ndef sub(a, b):\n    return a - b\n"


def git(repo, *args):
    return subprocess.run([*GIT, "-C", str(repo), *args], check=True, capture_output=True, text=True).stdout.strip()


def write(repo, rel, text):
    p = repo / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text)


def commit(repo, msg):
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", msg)


@pytest.fixture
def repo(tmp_path, monkeypatch):
    """main has pkg.calc.add and a passing test; HEAD is a branch off main."""
    r = tmp_path / "repo"
    r.mkdir()
    # No template: the machine's guard hooks have no place in a throwaway repo.
    git(r, "init", "-q", "--template=", "-b", "main")
    write(r, "pkg/__init__.py", "")
    write(r, "pkg/calc.py", CALC)
    write(r, "tests/test_calc.py", TEST_ADD)
    # The runner's own venv has pytest; red_first looks for <repo>/.venv. The fixture tests need no
    # third-party plugins, so the pytest subprocesses the gate runs skip autoloading them.
    (r / ".venv").symlink_to(sys.prefix)
    monkeypatch.setenv("PYTEST_DISABLE_PLUGIN_AUTOLOAD", "1")
    write(r, ".git/info/exclude", ".venv\n")
    commit(r, "base")
    git(r, "checkout", "-q", "-b", "slice")
    monkeypatch.chdir(r)
    return r


def run(capsys, *args):
    rc = red_first.main(list(args))
    return rc, json.loads(capsys.readouterr().out)


def status(v, test_id):
    return next(t for t in v["tests"] if t["id"] == test_id)


def test_load_bearing_test_on_new_function_passes(repo, capsys):
    write(repo, "pkg/calc.py", SUB)
    write(repo, "tests/test_sub.py", "from pkg.calc import sub\n\n\ndef test_sub():\n    assert sub(5, 3) == 2\n")
    commit(repo, "add sub")
    rc, v = run(capsys)
    assert (rc, v["verdict"], v["kind"]) == (0, "PASS", "feature")
    assert status(v, "tests/test_sub.py::test_sub")["status"] == "red"


def test_tautological_test_is_flagged(repo, capsys):
    write(repo, "pkg/calc.py", SUB)
    write(repo, "tests/test_sub.py", "from pkg.calc import sub\n\n\ndef test_sub_exists():\n    assert callable(sub)\n")
    commit(repo, "add sub with a tautological test")
    rc, v = run(capsys)
    assert (rc, v["verdict"]) == (1, "FAIL")
    t = status(v, "tests/test_sub.py::test_sub_exists")
    assert t["status"] == "flagged"
    assert "passes without the change" in t["detail"]























CHECK_JS = ("const assert = require('node:assert');\nconst {{ sub }} = require('../lib/calc.js');\n"
            "assert.strictEqual({expr}, 2);\n")


@pytest.fixture
def jsrepo(repo):
    """A non-Python shape: plain node scripts as the check, run through --cmd."""
    write(repo, "lib/calc.js", "exports.add = (a, b) => a + b;\n")
    commit(repo, "js lib")
    git(repo, "branch", "-f", "main", "HEAD")
    return repo










NODE_JUNIT = "node --test --test-reporter=junit --test-reporter-destination={junit} {checks}"




























