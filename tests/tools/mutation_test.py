"""The mutation harness (lib/tools/mutation.py): mutators, planning and execution."""
import os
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
    mixed = 'const s = "it\'s === x";\nif (a===b) {}\n'
    assert [m["line"] for m in mod.token_mutants(mixed, "js") if m["op"] == "eq3"] == [2]  # an apostrophe inside a string does not hide later code


def test_js_mutants_do_not_overlap_triple_equals_arrows_or_increment():
    mod = mutation_module()
    text = "if (a === b) { f = () => a + b; c++; }\n"
    by_op: dict[str, list[str]] = {}
    for m in mod.token_mutants(text, "js"):
        by_op.setdefault(m["op"], []).append(mod.token_apply(text, m["payload"]))
    assert by_op["eq3"] == ["if (a !== b) { f = () => a + b; c++; }\n"]
    assert "eq2" not in by_op  # the middle pair of === is not a second mutant site
    assert by_op["plus_minus"] == ["if (a === b) { f = () => a - b; c++; }\n"]


def test_lua_not_remove_mutant_drops_the_not_without_a_group():
    mod = mutation_module()
    text = "if not ready then end\n"
    mutants = [m for m in mod.token_mutants(text, "lua") if m["op"] == "not_remove"]
    assert [mod.token_apply(text, m["payload"]) for m in mutants] == ["if ready then end\n"]


def test_token_mutants_skip_operators_inside_shell_and_lua_strings():
    mod = mutation_module()
    assert mod.token_mutants('echo "exit 0"\n', "shell") == []
    assert mod.token_mutants('local s = "a == b"\n', "lua") == []
    assert mod.token_mutants("exit 0\n", "shell")  # outside a string the operator still mutates
    assert mod.token_mutants("if a == b then end\n", "lua")


def test_token_mutants_every_language_generates_its_operators():
    # A generation crash in any language takes down every area plan for it (the lua not_remove crash).
    mod = mutation_module()
    samples = {
        "shell": ("if ! foo && a == b; then exit 0; fi\nif a == b; then x; fi\nreturn 1\n",
                  {"cmp_eq", "and_or", "exit01", "not_remove", "not_add", "ret10"}),
        "ps1": ("if ($a -eq 1 -and $b -lt 2) { exit 0 }\n$x = $true\n",
                {"cmp_eq", "cmp_lt", "and_or", "exit01", "true_false"}),
        "js": ("if (a === b && c !== d || e >= f) { g = true; h = a + b - c; }\n",
               {"eq3", "ne3", "and_or", "ge_le", "true_false", "plus_minus", "minus_plus"}),
        "lua": ("if not a and b == c or d ~= e then return true end\nlocal x = a + b - c\n",
                {"eq_ne", "ne_eq", "and_or", "or_and", "true_false", "not_remove", "plus_minus", "minus_plus"}),
    }
    for language, (text, expected) in samples.items():
        ops = {m["op"] for m in mod.token_mutants(text, language)}
        assert expected <= ops, f"{language}: missing {expected - ops}"


def test_shell_not_remove_keeps_the_if_prefix():
    mod = mutation_module()
    text = "if ! foo; then end\n"
    m = next(x for x in mod.token_mutants(text, "shell") if x["op"] == "not_remove")
    assert mod.token_apply(text, m["payload"]) == "if foo; then end\n"  # dropping the prefix breaks bash -n


def test_token_mutants_skip_comments_blocks_templates_and_heredocs():
    mod = mutation_module()
    js = "/* a === b */\nif (a===b) {}\nconst s = `x\na===b\ny`;\nif (c===d) {}\n"
    assert {m["line"] for m in mod.token_mutants(js, "js")} == {2, 6}
    assert [m["op"] for m in mod.token_mutants("exit 0 # exit 0\n", "shell")] == ["exit01"]
    lua = "--[[ a == b\nstill == comment ]]\nif a == b then end -- trailing == here\n"
    assert {m["line"] for m in mod.token_mutants(lua, "lua")} == {3}
    shell = "cat <<EOF\nif a == b; then exit 0; fi\nEOF\nexit 0\n"
    assert {m["line"] for m in mod.token_mutants(shell, "shell")} == {4}
    # A here-string or arithmetic shift is not a heredoc opening: the next line still mutates.
    assert {m["line"] for m in mod.token_mutants("read x <<<word\nexit 0\n", "shell")} == {2}
    assert {m["line"] for m in mod.token_mutants("y=$((x<<y))\nexit 0\n", "shell")} == {2}


def test_stratified_is_capped_deterministic_and_mixed():
    mod = mutation_module()
    muts = [{"op": op, "line": i} for i, op in enumerate(["a", "a", "a", "b", "b", "c"])]
    picked = mod.stratified(muts, 4, seed=3)
    assert len(picked) == 4
    assert picked == mod.stratified(muts, 4, seed=3)
    assert {m["op"] for m in picked} == {"a", "b", "c"}


def test_stratified_rotates_operators_when_the_cap_is_tight():
    # lua ships cap 8 over 13 ops: the excluded five must rotate by seed, not always be the same ones.
    mod = mutation_module()
    ops = ["eq_ne", "ne_eq", "and_or", "or_and", "le_ge", "ge_le", "lt_gt", "gt_lt",
           "true_false", "false_true", "not_remove", "plus_minus", "minus_plus"]
    muts = [{"op": op, "line": i + 1} for i, op in enumerate(ops)]
    picked = mod.stratified(list(muts), 8, seed=7)
    assert picked == mod.stratified(list(muts), 8, seed=7) and len(picked) == 8
    assert {m["op"] for m in picked} != set(sorted(ops)[:8])  # not the alphabetically-first eight, every file, forever


# ---------- planning ----------

def test_argv_for_runs_every_command_through_a_shell_like_test_impact():
    mod = mutation_module()
    assert mod.argv_for("pytest -q {file}", "/s", "t.py") == ["bash", "-c", "pytest -q t.py"]
    wrapped = mod.argv_for("VAR=1 runner.sh {file} || [ $? -eq 5 ]", "/s", "t.py")
    assert wrapped[:2] == ["bash", "-c"]
    assert "VAR=1 runner.sh t.py" in wrapped[2]
    globbed = mod.argv_for("pytest tests/*.py {file}", "/s", "t.py")
    assert "*.py" in globbed[2]  # the shell, not argv splitting, expands the glob


def test_readers_rank_specificity_then_speed():
    mod = mutation_module()
    readers = [
        {"unit": "scan", "n_inputs": 5, "seconds": 1.0},
        {"unit": "exec", "n_inputs": 50, "seconds": 9.0},
        {"unit": "focused", "n_inputs": 3, "seconds": 8.0},
    ]
    ranked = mod.rank_readers(readers)
    assert [r["unit"] for r in ranked] == ["focused", "scan", "exec"]


def test_readers_by_file_ignores_inside_container_units(tmp_path, monkeypatch):
    mod = mutation_module()
    monkeypatch.setattr(mod.impact, "settings", lambda root, tree: "")
    monkeypatch.setattr(mod.impact, "blobs", lambda root, tree: {"src/a.py": "100644:x"})
    monkeypatch.setattr(mod.impact, "subscopes", lambda config: ["wsl"])

    def units(config, files, inside=None):
        return {"host_test.py": "run-host {file}"} if inside is None else {"inside_test.py": "run-inside {file}"}

    monkeypatch.setattr(mod.impact, "units", units)

    class FakeStore:
        def __init__(self, root, config):
            pass

        def records(self, name, command):
            seconds = 0.01 if name == "inside_test.py" else 1.0  # faster, but it runs in a container
            return [{"seconds": seconds, "inputs": ("src/a.py",), "lines": {}}]

    monkeypatch.setattr(mod.impact, "Store", FakeStore)
    readers = mod.readers_by_file(tmp_path)
    assert [r["unit"] for r in readers["src/a.py"]] == ["host_test.py"]


def test_plan_area_caps_globs_and_lists_files_without_readers(tmp_path, monkeypatch):
    mod = mutation_module()
    (tmp_path / "src").mkdir()
    (tmp_path / "src/good.py").write_text("def f(a):\n    return a + 1\n")
    (tmp_path / "src/orphan.py").write_text("def g(a):\n    return a - 1\n")
    monkeypatch.setattr(mod.impact, "blobs", lambda root, tree: {"src/good.py": "", "src/orphan.py": ""})
    area = {"name": "t", "language": "python", "paths": ["src/*.py"], "cap": 2}
    specs, stats = mod.plan_area(tmp_path, area, {"src/good.py": [{"unit": "t.py", "command": "pytest {file}",
                                                                   "seconds": 1.0, "n_inputs": 2}]},
                                 {"seed": 1}, None)
    assert stats["files"] == 2
    assert stats["no_reader"] == ["src/orphan.py"]
    assert specs and all(s["via"] == "t.py" for s in specs)
    assert len(specs) == 2


def test_plan_area_lists_unparseable_and_unmeasured_readers(tmp_path, monkeypatch):
    mod = mutation_module()
    (tmp_path / "src").mkdir()
    (tmp_path / "src/good.py").write_text("def f(a):\n    return a + 1\n")
    (tmp_path / "src/broken.py").write_text("def broken(:\n")
    (tmp_path / "src/unmeasured.py").write_text("def g(a):\n    return a - 1\n")
    monkeypatch.setattr(mod.impact, "blobs",
                        lambda root, tree: {"src/good.py": "100644:a", "src/broken.py": "100644:b",
                                            "src/unmeasured.py": "100644:c"})

    def reader(seconds):
        return {"unit": "t.py", "command": "pytest {file}", "seconds": seconds, "n_inputs": 2}

    area = {"name": "t", "language": "python", "paths": ["src/*.py"], "cap": 2}
    readers = {"src/good.py": [reader(1.0)], "src/broken.py": [reader(1.0)], "src/unmeasured.py": [reader(None)]}
    specs, stats = mod.plan_area(tmp_path, area, readers, {"seed": 1}, None)
    assert stats["unparseable"] == ["src/broken.py"]  # named, not absent from every denominator
    assert stats["no_reader"] == ["src/unmeasured.py"]  # an unmeasured reader is not a fast one
    assert stats["specs"] == len(specs)
    distinct = {(s["file"], s["op"], s["line"], s["desc"], str(s["payload"])) for s in specs}
    assert stats["mutants"] == len(distinct)  # distinct mutants, never per-reader run rows


def test_plan_area_refuses_a_planned_file_that_differs_from_head(tmp_path):
    mod = mutation_module()
    root = tmp_path / "repo"
    (root / "src").mkdir(parents=True)
    (root / "src/good.py").write_text("def f(a):\n    return a + 1\n")
    git(root, "init", "-q", "--template=", "-b", "main")
    git(root, "add", "-A")
    git(root, "commit", "-qm", "base")
    (root / "src/good.py").write_text("def f(a):\n    return a + 2  # edited after the commit\n")
    area = {"name": "t", "language": "python", "paths": ["src/*.py"], "cap": 2}
    readers = {"src/good.py": [{"unit": "t.py", "command": "pytest {file}", "seconds": 1.0,
                                "n_inputs": 2}]}
    with pytest.raises(SystemExit, match="differs from HEAD"):
        mod.plan_area(root, area, readers, {"seed": 1}, None)


# ---------- aggregation and report ----------

def _agg(verdicts):
    rows = [{"file": "a.py", "op": "cmp", "line": 1, "desc": "x", "payload": {"idx": 1}, "verdict": v}
            for v in verdicts]
    return mutation_module().mutant_verdicts(rows)


def test_mutant_verdicts_one_verdict_per_mutant_with_survived_requiring_every_reader():
    assert _agg(["killed", "survived"]) == ["killed"]
    assert _agg(["survived", "survived"]) == ["survived"]
    assert _agg(["error:FileNotFoundError", "survived"]) == ["error:FileNotFoundError"]  # never a silent survived
    assert _agg(["error:E", "inconclusive"]) == ["error:E"]  # a driver bug outranks a bad baseline
    assert _agg(["inconclusive", "killed"]) == ["killed"]
    assert _agg(["inconclusive", "survived"]) == ["inconclusive"]
    assert _agg(["invalid", "survived"]) == ["inconclusive"]
    assert _agg(["invalid", "invalid"]) == ["invalid"]
    assert _agg(["timeout", "survived"]) == ["timeout"]
    assert _agg(["error:E", "error:F"]) == ["error:E"]


def test_mutant_verdicts_split_rows_from_different_file_contents():
    # A results file accumulates eras across source edits: an old kill must not resurrect over a new survivor.
    mod = mutation_module()
    rows = [
        {"file": "a.py", "blob": "100644:old", "op": "cmp", "line": 1, "desc": "x", "payload": {"idx": 1}, "verdict": "killed"},
        {"file": "a.py", "blob": "100644:new", "op": "cmp", "line": 1, "desc": "x", "payload": {"idx": 1}, "verdict": "survived"},
    ]
    assert sorted(mod.mutant_verdicts(rows)) == ["killed", "survived"]


def test_report_aggregates_rows_and_prints_denominators(tmp_path, capsys):
    import json
    mod = mutation_module()

    def row(sid, idx, verdict):
        return {"sid": sid, "area": "t", "file": "a.py", "op": "cmp", "line": 1, "desc": f"d{idx}",
                "payload": {"idx": idx}, "via": "u.py", "verdict": verdict}

    path = tmp_path / "r.jsonl"
    path.write_text("".join(json.dumps(r) + "\n" for r in [
        row("s1", 1, "killed"), row("s1b", 1, "survived"),  # one mutant, two readers: killed wins
        row("s2", 2, "inconclusive"),
        row("s3", 3, "survived"),
    ]))
    assert mod.report([str(path)]) == 0
    out = capsys.readouterr().out
    assert "3 mutants (4 runs)" in out
    assert "kill 50.0% of 2 valid" in out
    assert "inconclusive 1" in out


def _matrix_rows(tmp_path, specs):
    import json
    rows: list[dict] = []
    for (via, file, verdict, idx) in specs:
        rows.append({"sid": f"{via}-{file}-{idx}-{len(rows)}", "area": "t", "file": file, "blob": "blob1",
                     "op": "cmp", "line": 1, "desc": f"d{idx}", "payload": {"idx": idx}, "via": via,
                     "verdict": verdict})
    path = tmp_path / "r.jsonl"
    path.write_text("".join(json.dumps(r) + "\n" for r in rows))
    return str(path)


def test_report_reader_matrix_flags_zero_kill_per_file(tmp_path, capsys):
    mod = mutation_module()
    # Reader A kills 0 of 3 distinct valid mutants on F (the duplicate row must not inflate the
    # denominator); reader B kills 2 of the same 3 on F.
    path = _matrix_rows(tmp_path, [
        ("reader-a", "src/f.py", "survived", 1), ("reader-a", "src/f.py", "survived", 1),
        ("reader-a", "src/f.py", "survived", 2), ("reader-a", "src/f.py", "survived", 3),
        ("reader-b", "src/f.py", "killed", 1), ("reader-b", "src/f.py", "killed", 2),
        ("reader-b", "src/f.py", "survived", 3),
    ])
    assert mod.report([path]) == 0
    lines = capsys.readouterr().out.splitlines()
    a_lines = [line for line in lines if "reader-a" in line and "src/f.py" in line]
    b_lines = [line for line in lines if "reader-b" in line and "src/f.py" in line]
    assert len(a_lines) == 1 and "killed 0" in a_lines[0] and "of 3 valid" in a_lines[0]
    assert len(b_lines) == 1 and "killed 2" in b_lines[0] and "of 3 valid" in b_lines[0]
    flagged = [line for line in lines if "zero-kill hypothesis" in line]
    assert len(flagged) == 1 and "reader-a" in flagged[0] and "src/f.py" in flagged[0]


def test_report_reader_matrix_never_flags_inconclusive_only(tmp_path, capsys):
    mod = mutation_module()
    path = _matrix_rows(tmp_path, [
        ("reader-c", "src/f.py", "inconclusive", 1), ("reader-c", "src/f.py", "inconclusive", 2),
        ("reader-c", "src/f.py", "inconclusive", 3),
    ])
    assert mod.report([path]) == 0
    out = capsys.readouterr().out
    assert "zero-kill hypothesis" not in out
    c_lines = [line for line in out.splitlines() if "reader-c" in line and "src/f.py" in line]
    assert len(c_lines) == 1 and "of 0 valid" in c_lines[0]


def test_report_reader_matrix_flags_per_file_only(tmp_path, capsys):
    mod = mutation_module()
    path = _matrix_rows(tmp_path, [
        ("reader-a", "src/f1.py", "killed", 1), ("reader-a", "src/f1.py", "killed", 2),
        ("reader-a", "src/f1.py", "survived", 3),
        ("reader-a", "src/f2.py", "survived", 1), ("reader-a", "src/f2.py", "survived", 2),
        ("reader-a", "src/f2.py", "survived", 3),
    ])
    assert mod.report([path]) == 0
    lines = capsys.readouterr().out.splitlines()
    flagged = [line for line in lines if "zero-kill hypothesis" in line]
    assert len(flagged) == 1 and "src/f2.py" in flagged[0]
    f1_lines = [line for line in lines if "reader-a" in line and "src/f1.py" in line]
    assert len(f1_lines) == 1 and "killed 2" in f1_lines[0]


def test_report_reader_matrix_does_not_flag_two_valid_survivors(tmp_path, capsys):
    mod = mutation_module()
    # Exactly 2 valid mutants, 0 killed: below the >= 3 threshold the zero-kill hypothesis
    # exists for, so the pair is shown but never flagged.
    path = _matrix_rows(tmp_path, [
        ("reader-d", "src/f.py", "survived", 1), ("reader-d", "src/f.py", "survived", 2),
    ])
    assert mod.report([path]) == 0
    out = capsys.readouterr().out
    assert "zero-kill hypothesis" not in out
    d_lines = [line for line in out.splitlines() if "reader-d" in line and "src/f.py" in line]
    assert len(d_lines) == 1 and "killed 0" in d_lines[0] and "of 2 valid" in d_lines[0]


def test_report_reader_matrix_counts_timeout_toward_denominator(tmp_path, capsys):
    mod = mutation_module()
    # Timeout is valid like killed/survived: 2 survived + 1 timeout is denom 3, so reader-e
    # is flagged; reader-f has a kill over the same denom-3 shape and is not.
    path = _matrix_rows(tmp_path, [
        ("reader-e", "src/f.py", "survived", 1), ("reader-e", "src/f.py", "survived", 2),
        ("reader-e", "src/f.py", "timeout", 3),
        ("reader-f", "src/f.py", "killed", 1), ("reader-f", "src/f.py", "survived", 2),
        ("reader-f", "src/f.py", "timeout", 3),
    ])
    assert mod.report([path]) == 0
    lines = capsys.readouterr().out.splitlines()
    e_lines = [line for line in lines if "reader-e" in line and "src/f.py" in line]
    f_lines = [line for line in lines if "reader-f" in line and "src/f.py" in line]
    assert len(e_lines) == 1 and "killed 0" in e_lines[0] and "timeout 1" in e_lines[0] and "of 3 valid" in e_lines[0]
    assert len(f_lines) == 1 and "killed 1" in f_lines[0] and "of 3 valid" in f_lines[0]
    flagged = [line for line in lines if "zero-kill hypothesis" in line]
    assert len(flagged) == 1 and "reader-e" in flagged[0]


# ---------- execution ----------

def git(root: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(root), "-c", "user.name=T", "-c", "user.email=t@example.invalid", *args],
                   check=True, capture_output=True)


def slot_repo(tmp_path, files):
    """A throwaway git repo with `files` committed; the execution tests slot a clone of it."""
    root = tmp_path / "repo"
    root.mkdir()
    git(root, "init", "-q", "--template=", "-b", "main")
    for name, text in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    git(root, "add", "-A")
    git(root, "commit", "-qm", "base")
    return root


@pytest.mark.slow  # a real git clone and two subprocess test runs
def test_execute_kills_a_mutant_the_test_catches_and_keeps_a_survivor(tmp_path):
    mod = mutation_module()
    source = "def f():\n    return 1 + 2\n\nVALUE = 5\n"
    root = slot_repo(tmp_path, {"mod.py": source,
                                "test_mod.py": "from mod import f\n\ndef test_f():\n    assert f() == 3\n"})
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


@pytest.mark.slow  # a real git clone and a subprocess baseline plus mutant run
def test_execute_runs_an_env_prefixed_command_through_a_shell(tmp_path):
    mod = mutation_module()
    source = "def f():\n    return 1 + 2\n"
    root = slot_repo(tmp_path, {"mod.py": source})
    mod.slot_init(str(root), str(tmp_path / "scratch"), [], {"timeout_multiplier": 2, "timeout_constant": 5})
    mutant = next(m for m in mod.py_mutants(source) if m["desc"] == "2->3")
    base = {"sid": "e", "area": "t", "language": "python", "file": "mod.py", "line": 2, "via": "test_mod.py",
            "command": "MUTATION_PROBE=1 python3 -c \"import os; from mod import f; "
                       "assert os.environ['MUTATION_PROBE'] == '1' and f() == 3\""}
    assert mod.baseline(base)["ok"] is True  # as argv without a shell, MUTATION_PROBE=1 is not a program
    killed = mod.execute({**base, "op": mutant["op"], "payload": mutant["payload"], "desc": mutant["desc"]}, 1.0)
    assert killed["verdict"] == "killed"
    assert (root / "mod.py").read_text() == source


@pytest.mark.slow  # a real git clone and a subprocess baseline plus mutant run
def test_execute_runs_a_shell_suffix_command_through_a_shell(tmp_path):
    mod = mutation_module()
    source = "def f():\n    return 5\n"
    root = slot_repo(tmp_path, {"mod.py": source})
    mod.slot_init(str(root), str(tmp_path / "scratch"), [], {"timeout_multiplier": 2, "timeout_constant": 5})
    mutant = next(m for m in mod.py_mutants(source) if m["op"] == "int_const" and m["desc"] == "5->6")
    base = {"sid": "s", "area": "t", "language": "python", "file": "mod.py", "line": 2, "via": "test_mod.py",
            "command": "python3 -c \"from mod import f; raise SystemExit(f())\" || [ $? -eq 5 ]"}
    assert mod.baseline(base)["ok"] is True  # exit 5 unmutated, and the suffix turns it into a pass
    killed = mod.execute({**base, "op": mutant["op"], "payload": mutant["payload"], "desc": mutant["desc"]}, 1.0)
    assert killed["verdict"] == "killed"  # exit 6 unmutated-by-mutant, so the suffix no longer passes
    assert (root / "mod.py").read_text() == source


@pytest.mark.slow  # a real git clone, like the killed/survivor execution test
def test_execute_marks_an_unparsable_mutant_invalid(tmp_path):
    mod = mutation_module()
    root = slot_repo(tmp_path, {"x.sh": "if [ 1 -eq 1 ]; then exit 0; fi\n"})
    mod.slot_init(str(root), str(tmp_path / "scratch"), [], {})
    bad = {"sid": "b", "area": "t", "language": "shell", "file": "x.sh", "line": 1, "op": "test_eq",
           "desc": "broken", "payload": {"start": 7, "end": 10, "new": '"'}, "via": "x_test.py",
           "command": "true"}
    assert mod.execute(bad, 1.0)["verdict"] == "invalid"


@pytest.mark.slow  # a real git clone and two subprocess baseline runs
def test_baseline_marks_a_command_that_fails_unmutated(tmp_path):
    mod = mutation_module()
    root = slot_repo(tmp_path, {"mod.py": "VALUE = 5\n"})
    mod.slot_init(str(root), str(tmp_path / "scratch"), [], {})
    spec = {"sid": "s", "command": "false", "via": "test_mod.py"}
    assert mod.baseline(spec)["ok"] is False  # its mutants would be inconclusive, never killed
    assert mod.baseline({**spec, "command": "true"})["ok"] is True


def test_validate_lua_rejects_syntax_errors_when_an_interpreter_exists(tmp_path):
    mod = mutation_module()
    if not (mod.shutil.which("luac") or mod.shutil.which("lua")):
        pytest.skip("no lua interpreter on this host")
    good = tmp_path / "good.lua"
    good.write_text("local x = 1\n")
    bad = tmp_path / "bad.lua"
    bad.write_text("local x = (\n")
    env = {"PATH": os.environ["PATH"]}
    assert mod.validate(good, "lua", {}, tmp_path, env) == (True, "")
    parses, why = mod.validate(bad, "lua", {}, tmp_path, env)
    assert parses is False and why  # an invalid row carries the validator's reason, not blank detail


def test_run_argv_tolerates_bad_bytes_and_keeps_timeout_output(tmp_path):
    mod = mutation_module()
    loud = [sys.executable, "-c", "import sys; sys.stdout.buffer.write(b'\\xffhi\\n'); sys.stdout.buffer.flush()"]
    rc, detail = mod.run_argv(loud, tmp_path, 30, dict(os.environ))
    assert rc == 0 and "hi" in detail  # non-UTF-8 output is replaced, never a decode crash
    slow = [sys.executable, "-c",
            "import sys,time; sys.stdout.buffer.write(b'\\xffbefore\\n'); sys.stdout.buffer.flush(); time.sleep(30)"]
    rc, detail = mod.run_argv(slow, tmp_path, 1.0, dict(os.environ))
    assert rc == "timeout" and "before" in detail  # partial output survives the kill


def test_validate_custom_missing_binary_says_why(tmp_path):
    mod = mutation_module()
    target = tmp_path / "x.py"
    target.write_text("x = 1\n")
    parses, why = mod.validate(target, "python",
                                {"validate": ["/nonexistent/mutation-check", "{file}"]},
                                tmp_path, dict(os.environ))
    assert parses is False and "validate rc=error:FileNotFoundError" in why


def test_timeout_for_scales_with_the_baseline():
    mod = mutation_module()
    quick = mod.timeout_for(0.1, {"timeout_multiplier": 3, "timeout_constant": 5, "max_timeout": 300})
    slow = mod.timeout_for(40, {"timeout_multiplier": 3, "timeout_constant": 5, "max_timeout": 300})
    capped = mod.timeout_for(1000, {"timeout_multiplier": 3, "timeout_constant": 5, "max_timeout": 300})
    assert quick < slow < capped == 300
