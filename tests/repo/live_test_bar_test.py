"""A live test has to say something: no tautology, no twin of another test's body.

The counterpart of the bodies parked in the slow suites: those are kept for speed and read as specs,
so a live test that asserts a constant, or repeats another test word for word, keeps its slot without
earning it. Both rules have no exceptions in the tree today; a new one fails with the test named.

A test that only proves a mock was called is not caught here: for the command builders in this repo
the mock is the external tool, and the exact command is the observable contract.
"""

import ast
import hashlib
import re
import subprocess
from collections.abc import Iterable
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
TEST_FILE = re.compile(r"(^|/)(test_[^/]*|[^/]*_test)\.py$")
# A literal that is true whatever the code does.
TAUTOLOGY = re.compile(r"^assert\s+(True|1)\s*$")


def sources() -> list[tuple[str, str]]:
    """Every tracked test file, as (path, text)."""
    listed = subprocess.run(["git", "-C", str(REPO), "ls-files"], capture_output=True, text=True, check=True)
    return [(rel, (REPO / rel).read_text(errors="ignore")) for rel in listed.stdout.splitlines()
            if TEST_FILE.search(rel) and (REPO / rel).is_file()]


def live_tests(text: str) -> Iterable[tuple[str, str]]:
    """Each live `def test_...`: (name, source), comments aside."""
    tree = ast.parse(text)
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name.startswith("test"):
            body = ast.get_source_segment(text, node) or ""
            yield node.name, "\n".join(line.strip() for line in body.splitlines()
                                       if line.strip() and not line.strip().startswith("#"))


def problems(files: Iterable[tuple[str, str]]) -> list[str]:
    """Every live test that asserts a constant or shares its body with another."""
    found: list[str] = []
    bodies: dict[str, list[str]] = {}
    for rel, text in files:
        try:
            tests = list(live_tests(text))
        except SyntaxError as error:
            found.append(f"{rel}: cannot be parsed: {error}")
            continue
        for name, body in tests:
            where = f"{rel}::{name}"
            if any(TAUTOLOGY.match(line) for line in body.splitlines()):
                found.append(f"asserts a constant: {where}")
            if body:
                bodies.setdefault(hashlib.sha1(body.encode()).hexdigest(), []).append(where)
    found.extend(f"twin tests: {', '.join(where)}" for where in bodies.values() if len(where) > 1)
    return sorted(found)


def test_no_live_test_asserts_a_constant_or_twins_another():
    found = problems(sources())
    assert found == [], "\n".join(found)


TWIN = "def test_a(page):\n    assert read(page) == 'x'\n"


def test_the_rules_flag_a_tautology_and_a_twin():
    found = problems([("a_test.py", "def test_a(page):\n    assert True\n"), ("b_test.py", TWIN),
                      ("c_test.py", TWIN)])
    assert found == ["asserts a constant: a_test.py::test_a",
                     "twin tests: b_test.py::test_a, c_test.py::test_a"]


def test_a_real_assertion_and_a_comment_are_not_flagged():
    text = "def test_a(page):\n    # assert True would be a lie\n    assert read(page) == 'x'\n"
    assert problems([("a_test.py", text)]) == []
