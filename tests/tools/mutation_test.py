"""The mutation harness (lib/tools/mutation.py): mutators, planning and execution."""
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "lib/tools"))


def mutation_module():
    """Imported inside a call: import closure counts only module-scope imports, so testing the
    helper does not grow the test tree's closure by the module it tests."""
    import mutation
    return mutation


# ---------- python mutators ----------

SNIPPET = '''"""Doc."""
def f(a, b):
    """Inner doc."""
    if a == b:
        return 1 + 2
    x = not a
    s = "hi"
    return True
'''


def test_py_mutants_find_every_operator_kind():
    ops = {m["op"] for m in mutation_module().py_mutants(SNIPPET)}
    assert {"cmp", "binop", "not_remove", "str_empty", "bool_const", "return_none"} <= ops


def test_py_mutants_skip_docstrings():
    emptied = [m for m in mutation_module().py_mutants(SNIPPET) if m["op"] == "str_empty"]
    assert len(emptied) == 1  # only "hi"; both docstrings stay


def test_py_apply_produces_parsable_changed_code():
    source = "def f(a):\n    return a + 1\n"
    mod = mutation_module()
    m = next(x for x in mod.py_mutants(source) if x["op"] == "binop")
    original = mod.py_apply(source, {**m["payload"], "op": m["op"]})
    assert "return a - 1" in original
    compile(original, "mutant", "exec")


def test_py_apply_removes_not():
    source = "def f(a):\n    return not a\n"
    mod = mutation_module()
    m = next(x for x in mod.py_mutants(source) if x["op"] == "not_remove")
    mutant = mod.py_apply(source, {**m["payload"], "op": m["op"]})
    assert "return a" in mutant


# ---------- token mutators ----------

SHELL = """#!/usr/bin/env bash
# a comment with == and exit 0
if [[ $a == b ]]; then
  exit 0
fi
"""


def test_token_mutants_skip_comments():
    lines = {m["line"] for m in mutation_module().token_mutants(SHELL, "shell")}
    assert 2 not in lines
    assert {3, 4} <= lines


def test_token_apply_replaces_exactly_the_span():
    mod = mutation_module()
    text = "if [[ $a == b ]]; then exit 0; fi\n"
    m = next(x for x in mod.token_mutants(text, "shell") if x["op"] == "cmp_eq")
    a, b = m["payload"]["start"], m["payload"]["end"]
    assert text[a:b] == "=="
    assert "!=" in mod.token_apply(text, m["payload"])


def test_js_mutants_skip_string_literals():
    mod = mutation_module()
    ops = [m["op"] for m in mod.token_mutants('const s = "a === b";\nif (a === b) {}\n', "js")]
    assert "eq3" in ops
    assert ops.count("eq3") == 1  # the one in the string is skipped


def test_stratified_is_capped_deterministic_and_mixed():
    mod = mutation_module()
    muts = [{"op": op, "line": i} for i, op in enumerate(["a", "a", "a", "b", "b", "c"])]
    picked = mod.stratified(muts, 4, seed=3)
    assert len(picked) == 4
    assert picked == mod.stratified(muts, 4, seed=3)
    assert {m["op"] for m in picked} == {"a", "b", "c"}


# ---------- planning ----------

def test_argv_for_wraps_shell_syntax_and_env_prefix():
    mod = mutation_module()
    assert mod.argv_for('pytest -q -m "not e2e and not timing" {file}', "/s", "t.py")[:3] == ["pytest", "-q", "-m"]
    wrapped = mod.argv_for("VAR=1 runner.sh {file} || [ $? -eq 5 ]", "/s", "t.py")
    assert wrapped[:2] == ["bash", "-c"]
    assert "VAR=1 runner.sh t.py" in wrapped[2]
    assert mod.argv_for("uv run -- python -B {file}", "/s", "t.py")[:3] == ["uv", "run", "--"]


def test_readers_rank_coverage_then_specificity_then_speed():
    mod = mutation_module()
    readers = [
        {"unit": "scan", "has_lines": False, "n_inputs": 5, "seconds": 1.0},
        {"unit": "exec", "has_lines": True, "n_inputs": 50, "seconds": 9.0},
        {"unit": "focused", "has_lines": True, "n_inputs": 3, "seconds": 8.0},
    ]
    ranked = mod.rank_readers(readers)
    assert [r["unit"] for r in ranked] == ["focused", "exec", "scan"]


def test_plan_area_caps_globs_and_lists_files_without_readers(tmp_path, monkeypatch):
    mod = mutation_module()
    (tmp_path / "src").mkdir()
    (tmp_path / "src/good.py").write_text("def f(a):\n    return a + 1\n")
    (tmp_path / "src/orphan.py").write_text("def g(a):\n    return a - 1\n")
    monkeypatch.setattr(mod.impact, "blobs", lambda root, tree: {"src/good.py": "", "src/orphan.py": ""})
    area = {"name": "t", "language": "python", "paths": ["src/*.py"], "cap": 2}
    specs, stats = mod.plan_area(tmp_path, area, {"src/good.py": [{"unit": "t.py", "command": "pytest {file}",
                                                                   "seconds": 1.0, "n_inputs": 2, "has_lines": True}]},
                                 {"seed": 1}, None)
    assert stats["files"] == 2
    assert stats["no_reader"] == ["src/orphan.py"]
    assert specs and all(s["via"] == "t.py" for s in specs)
    assert len(specs) == 2


# ---------- execution ----------

def git(root: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(root), "-c", "user.name=T", "-c", "user.email=t@example.invalid", *args],
                   check=True, capture_output=True)


@pytest.mark.slow  # a real git clone and two subprocess test runs
def test_execute_kills_a_mutant_the_test_catches_and_keeps_a_survivor(tmp_path):
    mod = mutation_module()
    root = tmp_path / "repo"
    root.mkdir()
    git(root, "init", "-q", "--template=", "-b", "main")
    source = "def f():\n    return 1 + 2\n\nVALUE = 5\n"
    (root / "mod.py").write_text(source)
    (root / "test_mod.py").write_text("from mod import f\n\ndef test_f():\n    assert f() == 3\n")
    git(root, "add", "-A")
    git(root, "commit", "-qm", "base")
    mod.slot_init(str(root), str(tmp_path / "scratch"), [], {"timeout_multiplier": 2, "timeout_constant": 5})
    constants = [m for m in mod.py_mutants(source) if m["op"] == "int_const"]
    two = next(m for m in constants if m["desc"] == "2->3")
    five = next(m for m in constants if m["desc"] == "5->6")
    base = {"sid": "s", "area": "t", "language": "python", "file": "mod.py", "line": 2, "via": "test_mod.py",
            "command": 'python3 -c "from mod import f; assert f() == 3"'}
    killed = mod.execute({**base, "op": two["op"], "payload": two["payload"], "desc": two["desc"]}, 1.0)
    survived = mod.execute({**base, "op": five["op"], "payload": five["payload"], "desc": five["desc"]}, 1.0)
    assert killed["verdict"] == "killed"
    assert survived["verdict"] == "survived"
    assert (root / "mod.py").read_text() == source  # the slot is restored after every mutant


def test_execute_marks_an_unparsable_mutant_invalid(tmp_path):
    mod = mutation_module()
    root = tmp_path / "repo"
    root.mkdir()
    git(root, "init", "-q", "--template=", "-b", "main")
    (root / "x.sh").write_text("if [ 1 -eq 1 ]; then exit 0; fi\n")
    git(root, "add", "-A")
    git(root, "commit", "-qm", "base")
    mod.slot_init(str(root), str(tmp_path / "scratch"), [], {})
    bad = {"sid": "b", "area": "t", "language": "shell", "file": "x.sh", "line": 1, "op": "test_eq",
           "desc": "broken", "payload": {"start": 7, "end": 10, "new": '"'}, "via": "x_test.py",
           "command": "true"}
    assert mod.execute(bad, 1.0)["verdict"] == "invalid"


def test_timeout_for_scales_with_the_baseline():
    mod = mutation_module()
    quick = mod.timeout_for(0.1, {"timeout_multiplier": 3, "timeout_constant": 5, "max_timeout": 300})
    slow = mod.timeout_for(40, {"timeout_multiplier": 3, "timeout_constant": 5, "max_timeout": 300})
    capped = mod.timeout_for(1000, {"timeout_multiplier": 3, "timeout_constant": 5, "max_timeout": 300})
    assert quick < slow < capped == 300
