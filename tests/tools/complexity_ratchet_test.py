import ast

# ruff: noqa: F401, F811 - fixtures are imported for pytest to discover, and a test may shadow one
import subprocess
import sys
from pathlib import Path

import pytest

HOOK = Path(__file__).resolve().parents[2] / "lib/tools/complexity_ratchet.py"  # link-ok: base package owns the repository tooling
sys.path.insert(0, str(HOOK.parent))
import complexity_ratchet  # noqa: E402


def git(root, *args):
    return subprocess.run(["git", *args], cwd=root, check=True, capture_output=True, text=True)


def function(branches):
    return "def run(value):\n" + "".join(f"    if value == {n}: return {n}\n" for n in range(branches)) + "    return 0\n"


KEPT = "\n\ndef kept():\n    return 1\n"


def moved_from(root):
    """A repository whose one commit is a.py: run() at complexity 11, and kept()."""
    git(root, "init", "-q")
    git(root, "config", "user.name", "Test")
    git(root, "config", "user.email", "test@example.invalid")
    (root / "a.py").write_text(function(10) + KEPT)
    git(root, "add", "a.py")
    git(root, "-c", "core.hooksPath=/dev/null", "commit", "-qm", "base")


def hook(root, *options):
    """Run the hook once with its entry's options and every staged path that still exists.

    With `require_serial: true` on its pre-commit entry, pre-commit hands all staged Python files
    to one run.
    """
    staged = git(root, "diff", "--cached", "--name-only", "--diff-filter=d").stdout.split()
    return subprocess.run(["python3", str(HOOK), *options, *staged], cwd=root, capture_output=True, text=True)


LINE_LIMIT = ("--max-lines", "5", "--lines-path", "pkg/*.py")


def module(lines):
    return "".join(f"x{n} = {n}\n" for n in range(lines))


def stage(root, path, lines):
    (root / path).write_text(module(lines))
    git(root, "add", path)
    (root / path).write_text("")  # The hook must count the index, not the working tree.


def staged_module(root, path, lines, at_head=None):
    """A repository where `path` is staged with `lines` lines; HEAD has it with `at_head`, or not at all."""
    git(root, "init", "-q")
    git(root, "config", "user.name", "Test")
    git(root, "config", "user.email", "test@example.invalid")
    (root / path).parent.mkdir(parents=True)
    if at_head is not None:
        stage(root, path, at_head)
    git(root, "-c", "core.hooksPath=/dev/null", "commit", "-qm", "base", "--allow-empty")
    stage(root, path, lines)


@pytest.mark.slow
def test_staged_complexity_may_not_increase_above_the_limit(tmp_path):
    git(tmp_path, "init", "-q")
    git(tmp_path, "config", "user.name", "Test")
    git(tmp_path, "config", "user.email", "test@example.invalid")
    source = tmp_path / "sample.py"
    source.write_text(function(11))
    git(tmp_path, "add", "sample.py")
    git(tmp_path, "-c", "core.hooksPath=/dev/null", "commit", "-qm", "base")
    source.write_text(function(12))
    git(tmp_path, "add", "sample.py")
    source.write_text(function(2))  # The hook must inspect the index, not the working tree.
    result = subprocess.run(["python3", str(HOOK), "sample.py"], cwd=tmp_path, capture_output=True, text=True)
    assert result.returncode == 1
    assert "run" in result.stdout and "12" in result.stdout

    source.write_text(function(10))
    git(tmp_path, "add", "sample.py")
    result = subprocess.run(["python3", str(HOOK), "sample.py"], cwd=tmp_path, capture_output=True, text=True)
    assert result.returncode == 0, result.stdout + result.stderr


@pytest.mark.slow
def test_new_complex_function_is_blocked(tmp_path):
    git(tmp_path, "init", "-q")
    source = tmp_path / "new.py"
    source.write_text(function(10))
    git(tmp_path, "add", "new.py")
    result = subprocess.run(["python3", str(HOOK), "new.py"], cwd=tmp_path, capture_output=True, text=True)
    assert result.returncode == 1
    assert "complexity increased from 10 to 11" in result.stdout


@pytest.mark.slow
@pytest.mark.parametrize("left", [None, KEPT], ids=["deleted", "changed"])
def test_a_function_moved_unchanged_keeps_its_score(tmp_path, left):
    moved_from(tmp_path)
    (tmp_path / "b.py").write_text(function(10))
    if left is None:
        (tmp_path / "a.py").unlink()
    else:
        (tmp_path / "a.py").write_text(left)
    git(tmp_path, "add", "-A")
    result = hook(tmp_path)
    assert result.returncode == 0, result.stdout + result.stderr


@pytest.mark.slow
def test_a_copy_takes_no_score_from_a_changed_file_that_keeps_the_function(tmp_path):
    moved_from(tmp_path)
    (tmp_path / "a.py").write_text(function(10) + KEPT.replace("return 1", "return 2"))
    (tmp_path / "b.py").write_text(function(10))
    git(tmp_path, "add", "-A")
    result = hook(tmp_path)
    assert result.returncode == 1
    assert "b.py: run complexity increased from 10 to 11 (limit 10)" in result.stdout


@pytest.mark.slow
def test_an_edited_complex_function_lends_nothing_to_a_copy_of_its_old_body(tmp_path):
    moved_from(tmp_path)
    (tmp_path / "a.py").write_text(function(10).replace("return 0", "return -1") + KEPT)
    (tmp_path / "b.py").write_text(function(10))
    git(tmp_path, "add", "-A")
    result = hook(tmp_path)
    assert result.returncode == 1
    assert "b.py: run complexity increased from 10 to 11 (limit 10)" in result.stdout


@pytest.mark.slow
def test_main_is_reentrant_and_ignores_duplicate_paths(tmp_path, monkeypatch, capsys):
    moved_from(tmp_path)
    (tmp_path / "a.py").unlink()
    (tmp_path / "b.py").write_text(function(10))
    git(tmp_path, "add", "-A")
    monkeypatch.chdir(tmp_path)
    assert complexity_ratchet.main(["b.py", "b.py"]) == 0
    capsys.readouterr()

    (tmp_path / "c.py").write_text(function(10))
    git(tmp_path, "add", "c.py")
    assert complexity_ratchet.main(["b.py", "c.py"]) == 1
    assert capsys.readouterr().out.count("complexity increased from 10 to 11 (limit 10)") == 1


@pytest.mark.slow
def test_a_function_moved_to_two_files_keeps_its_score_once(tmp_path):
    moved_from(tmp_path)
    (tmp_path / "a.py").unlink()
    for name in ("b.py", "c.py"):
        (tmp_path / name).write_text(function(10))
    git(tmp_path, "add", "-A")
    result = hook(tmp_path)
    assert result.returncode == 1
    assert result.stdout.count("complexity increased from 10 to 11 (limit 10)") == 1


@pytest.mark.slow
def test_two_identical_functions_moved_from_two_files_keep_their_scores(tmp_path):
    # red-first: exempt preservation; both copies already borrowed the one score under its key and AST
    moved_from(tmp_path)
    (tmp_path / "b.py").write_text(function(10))
    git(tmp_path, "add", "b.py")
    git(tmp_path, "-c", "core.hooksPath=/dev/null", "commit", "-qm", "second")
    (tmp_path / "a.py").unlink()
    (tmp_path / "b.py").unlink()
    for name in ("c.py", "d.py"):
        (tmp_path / name).write_text(function(10))
    git(tmp_path, "add", "-A")
    result = hook(tmp_path)
    assert result.returncode == 0, result.stdout + result.stderr


@pytest.mark.slow
def test_a_function_changed_in_its_move_is_held_to_the_limit(tmp_path):
    # red-first: exempt preservation; a new path was already held to 10, and a changed body still is
    moved_from(tmp_path)
    (tmp_path / "a.py").unlink()
    (tmp_path / "b.py").write_text(function(11))
    git(tmp_path, "add", "-A")
    result = hook(tmp_path)
    assert result.returncode == 1
    assert "b.py: run complexity increased from 10 to 12 (limit 10)" in result.stdout


@pytest.mark.slow
def test_a_copy_takes_no_score_from_a_file_the_commit_leaves_alone(tmp_path):
    # red-first: exempt preservation; a new path was already held to 10, and a copy still is
    moved_from(tmp_path)
    (tmp_path / "b.py").write_text(function(10))
    git(tmp_path, "add", "-A")
    result = hook(tmp_path)
    assert result.returncode == 1
    assert "b.py: run complexity increased from 10 to 11 (limit 10)" in result.stdout


@pytest.mark.slow
def test_a_new_module_over_the_line_limit_fails(tmp_path):
    staged_module(tmp_path, "pkg/sub/a.py", 6)
    result = hook(tmp_path, *LINE_LIMIT)
    assert result.returncode == 1
    assert "pkg/sub/a.py: 6 lines, over the limit of 5" in result.stdout

    stage(tmp_path, "pkg/sub/a.py", 5)
    result = hook(tmp_path, *LINE_LIMIT)
    assert result.returncode == 0, result.stdout + result.stderr


@pytest.mark.slow
def test_a_module_over_the_limit_may_keep_its_length(tmp_path):
    # red-first: exempt preservation; an over-limit file could already keep its exact length
    staged_module(tmp_path, "pkg/a.py", 8, at_head=8)
    result = hook(tmp_path, *LINE_LIMIT)
    assert result.returncode == 0, result.stdout + result.stderr


@pytest.mark.slow
def test_a_module_already_over_the_limit_may_shrink(tmp_path):
    staged_module(tmp_path, "pkg/a.py", 7, at_head=8)
    result = hook(tmp_path, *LINE_LIMIT)
    assert result.returncode == 0, result.stdout + result.stderr


@pytest.mark.slow
def test_a_module_over_the_limit_may_not_grow(tmp_path):
    staged_module(tmp_path, "pkg/a.py", 9, at_head=8)
    result = hook(tmp_path, *LINE_LIMIT)
    assert result.returncode == 1
    assert "pkg/a.py: 9 lines, over the limit of 5" in result.stdout


@pytest.mark.slow
def test_a_path_outside_the_globs_has_no_line_limit(tmp_path):
    staged_module(tmp_path, "other/a.py", 9)
    result = hook(tmp_path, *LINE_LIMIT)
    assert result.returncode == 0, result.stdout + result.stderr


def js_function(branches, name="run"):
    body = "".join(f"  if (v === {n}) return {n};\n" for n in range(branches))
    return f"export function {name}(v) {{\n{body}  return 0;\n}}\n"


@pytest.mark.pure
def test_js_scores_only_functions_over_ten():
    assert complexity_ratchet.scores("app.js", js_function(9)) == {}
    assert complexity_ratchet.scores("app.js", js_function(10)) == {("run", 1): 11}
    assert complexity_ratchet.scores("mod.mjs", js_function(11, "check")) == {("check", 1): 12}


@pytest.mark.pure
def test_js_arrow_expression_and_class_methods_are_scored():
    branches = " ? 1 : ".join(f"v === {n}" for n in range(10))
    source = (
        f"export const arrow = (v) => {branches} ? 1 : 0;\n"
        "class Widget {\n"
        "  render(v) {\n"
        + "".join(f"    if (v === {n}) return {n};\n" for n in range(10))
        + "    return 0;\n"
        "  }\n"
        "}\n"
    )
    found = complexity_ratchet.scores("widget.js", source)
    assert found == {("arrow", 1): 11, ("Widget.render", 1): 11}


@pytest.mark.pure
def test_js_strings_comments_regex_optional_chain_and_dot_catch_do_not_inflate():
    source = """
    export function clean(obj, p) {
      // if (a && b || c ?? d) { for (;;) {} while (x) {} case 1: catch (e) {} x ? y : z }
      /* if (a && b) ? c : d; for; while; case; catch */
      const s1 = "if (a && b || c ?? d) ? x : y";
      const s2 = 'for while case catch && || ?? ?';
      const s3 = `if && || ?? ? static template`;
      const re = /foo?bar|baz&&qux/gi;
      const v = obj?.a?.b?.c();
      p.catch(() => ({ if: 1, case: 2, for: 3 }));
      if (v) return s1 + s2 + s3 + re.source;
      return "";
    }
    """
    assert complexity_ratchet.scores("clean.js", source) == {}

    # Template interpolation expressions ARE counted, while static template text is not.
    interp = (
        "export function tpl(a) {\n"
        "  return `"
        + "".join(f"if ? && ${{a === {n} ? {n} : 0}} " for n in range(10))
        + "`;\n}\n"
    )
    assert complexity_ratchet.scores("tpl.js", interp) == {("tpl", 1): 11}


@pytest.mark.pure
def test_jsx_expressions_are_counted_and_jsx_text_is_ignored():
    text_heavy = """
    export function Help({ a, b }) {
      const ok = a < b && b > 0;
      return (
        <div title="if a && b ? c : d">
          <p>What's next? Don't stop! if (a && b || c ?? d) for while case catch</p>
          <span>{ok ? "yes" : "no"}</span>
        </div>
      );
    }
    """
    assert complexity_ratchet.scores("Help.jsx", text_heavy) == {}

    expr_heavy = """
    export function Panel({ a, b, c, d, e, f, g, h, i, j }) {
      return (
        <section style={{ color: a ? "red" : "blue" }}>
          {b && <Tag />}
          {c ? <One /> : <Two />}
          {d || <Fallback />}
          {e ?? <Empty />}
          {f && <Item label={g ? "x" : "y"} />}
          {h && <Item />}
          {i && <Item />}
          {j ? <End /> : null}
        </section>
      );
    }
    """
    # 1 base + 10 JSX expression branches (a?, b&&, c?, d||, e??, f&&, g?, h&&, i&&, j?) = 11
    assert complexity_ratchet.scores("Panel.jsx", expr_heavy) == {("Panel", 1): 11}


@pytest.mark.slow
def test_js_staged_complexity_ratchets_at_head_and_blocks_growth(tmp_path):
    git(tmp_path, "init", "-q")
    git(tmp_path, "config", "user.name", "Test")
    git(tmp_path, "config", "user.email", "test@example.invalid")
    source = tmp_path / "app.js"
    source.write_text(js_function(11))  # complexity 12 at HEAD
    git(tmp_path, "add", "app.js")
    git(tmp_path, "-c", "core.hooksPath=/dev/null", "commit", "-qm", "base")

    # Unchanged complexity above 10 passes (ratchet).
    source.write_text(js_function(11) + "// note\n")
    git(tmp_path, "add", "app.js")
    result = hook(tmp_path)
    assert result.returncode == 0, result.stdout + result.stderr

    # Growth from 12 to 13 fails (even if working tree is simpler).
    source.write_text(js_function(12))
    git(tmp_path, "add", "app.js")
    source.write_text(js_function(1))
    result = hook(tmp_path)
    assert result.returncode == 1
    assert "app.js: run complexity increased from 12 to 13 (limit 10)" in result.stdout


@pytest.mark.slow
def test_js_new_functions_respect_limit_of_ten(tmp_path):
    git(tmp_path, "init", "-q")
    (tmp_path / "ok.mjs").write_text(js_function(9))
    git(tmp_path, "add", "ok.mjs")
    result = hook(tmp_path)
    assert result.returncode == 0, result.stdout + result.stderr

    (tmp_path / "bad.jsx").write_text(
        "export function View({ x }) {\n  return <div>"
        + "".join(f"{{x === {n} && <span />}}" for n in range(10))
        + "</div>;\n}\n"
    )
    git(tmp_path, "add", "bad.jsx")
    result = hook(tmp_path)
    assert result.returncode == 1
    assert "bad.jsx: View complexity increased from 10 to 11 (limit 10)" in result.stdout


@pytest.mark.slow
def test_js_function_moved_unchanged_keeps_its_score(tmp_path):
    git(tmp_path, "init", "-q")
    git(tmp_path, "config", "user.name", "Test")
    git(tmp_path, "config", "user.email", "test@example.invalid")
    (tmp_path / "a.js").write_text(js_function(10))
    git(tmp_path, "add", "a.js")
    git(tmp_path, "-c", "core.hooksPath=/dev/null", "commit", "-qm", "base")

    (tmp_path / "a.js").unlink()
    (tmp_path / "b.js").write_text(js_function(10))
    git(tmp_path, "add", "-A")
    result = hook(tmp_path)
    assert result.returncode == 0, result.stdout + result.stderr


@pytest.mark.slow
def test_js_scoring_runs_alone_in_scratch(tmp_path):
    # red-first: exempt preservation; two-file copy-alone scoring already holds on base,
    # this pins it offline so a parser swap cannot break the copied packet.
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    for name in ("js_complexity.py", "complexity_ratchet.py"):
        (scratch / name).write_bytes(HOOK.with_name(name).read_bytes())
    driver = tmp_path / "score.py"
    driver.write_text(
        "import json, sys\n"
        "sys.path.insert(0, sys.argv[1])\n"
        "import complexity_ratchet\n"
        "for label, source in ((\"over\", sys.argv[2]), (\"under\", sys.argv[3])):\n"
        "    found = complexity_ratchet.scores(\"app.js\", source)\n"
        "    print(label, json.dumps([[list(k), v] for k, v in sorted(found.items())]))\n"
    )
    env = {"PATH": "/usr/bin:/bin", "HOME": str(tmp_path), "PYTHONDONTWRITEBYTECODE": "1"}
    result = subprocess.run(
        [sys.executable, str(driver), str(scratch), js_function(10), js_function(9)],
        cwd=scratch, env=env, capture_output=True, text=True,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert result.stdout.splitlines() == ['over [[["run", 1], 11]]', "under []"]
    assert complexity_ratchet.scores("app.js", js_function(10)) == {("run", 1): 11}
    assert sorted(p.name for p in scratch.iterdir()) == ["complexity_ratchet.py", "js_complexity.py"]


@pytest.mark.pure
def test_js_complexity_parses_under_python_3_11():
    for name in ("complexity_ratchet.py", "js_complexity.py"):
        source = HOOK.with_name(name).read_text(encoding="utf-8")
        ast.parse(source, filename=name, feature_version=(3, 11))


@pytest.mark.pure
def test_js_scores_for_while_case_catch_and_logical_assignments():
    # red-first: exempt pins existing JS branch keywords and logical assignment operators
    source = """
    export function branches(v, a, b, c) {
      for (let i = 0; i < v; i++) { a &&= i; }
      while (v > 0) { b ||= v; v--; }
      try { c ??= 1; } catch (e) { return -1; }
      switch (v) {
        case 1: return 1;
        case 2: return 2;
        case 3: return 3;
        case 4: return 4;
        default: return a + b + c;
      }
    }
    """
    # 1 base + for + &&= + while + ||= + ??= + catch + 4 cases = 11
    assert complexity_ratchet.scores("branches.js", source) == {("branches", 1): 11}


@pytest.mark.slow
def test_js_changed_move_and_untouched_copy_are_held_to_limit(tmp_path):
    # red-first: exempt pins existing JS fingerprint lending boundaries
    git(tmp_path, "init", "-q")
    git(tmp_path, "config", "user.name", "Test")
    git(tmp_path, "config", "user.email", "test@example.invalid")
    (tmp_path / "a.js").write_text(js_function(10))
    git(tmp_path, "add", "a.js")
    git(tmp_path, "-c", "core.hooksPath=/dev/null", "commit", "-qm", "base")

    # Copy from untouched file must not borrow score.
    (tmp_path / "copy.js").write_text(js_function(10))
    git(tmp_path, "add", "copy.js")
    result = hook(tmp_path)
    assert result.returncode == 1
    assert "copy.js: run complexity increased from 10 to 11 (limit 10)" in result.stdout

    # Changed body in a move must not borrow score.
    (tmp_path / "copy.js").unlink()
    (tmp_path / "a.js").unlink()
    (tmp_path / "moved.js").write_text(js_function(11))
    git(tmp_path, "add", "-A")
    result = hook(tmp_path)
    assert result.returncode == 1
    assert "moved.js: run complexity increased from 10 to 12 (limit 10)" in result.stdout


def commit(root, message):
    git(root, "-c", "core.hooksPath=/dev/null", "commit", "-q", "--allow-empty", "-m", message)


def merge_of_main(root, main_change, branch_change):
    """A repo on `feature` with main merged in and MERGE_HEAD set, origin/main at main's tip.

    Both sides start from a.py and c.py at complexity 6. `main_change`/`branch_change` edit the
    worktree before their commit; keep them on different files so the merge stages cleanly.
    """
    git(root, "init", "-q", "-b", "main")
    git(root, "config", "user.name", "Test")
    git(root, "config", "user.email", "test@example.invalid")
    (root / "a.py").write_text(function(5))
    (root / "c.py").write_text(function(5))
    git(root, "add", "-A")
    commit(root, "base")
    git(root, "checkout", "-qb", "feature")
    branch_change(root)
    git(root, "add", "-A")
    commit(root, "branch")
    git(root, "checkout", "-q", "main")
    main_change(root)
    git(root, "add", "-A")
    commit(root, "main")
    git(root, "update-ref", "refs/remotes/origin/main", git(root, "rev-parse", "HEAD").stdout.strip())
    git(root, "checkout", "-q", "feature")
    git(root, "merge", "--no-commit", "--no-ff", "main")


def noop(root):
    pass


@pytest.mark.slow
def test_a_merge_of_main_passes_main_own_complexity(tmp_path):
    # red-first: without the exemption a.py is judged against the branch parent (6 -> 11).
    def main_change(root):
        (root / "a.py").write_text(function(10))  # complexity 11, main's own rot

    merge_of_main(tmp_path, main_change, lambda root: (root / "b.py").write_text(function(3)))
    result = hook(tmp_path)
    assert result.returncode == 0, result.stdout + result.stderr


@pytest.mark.slow
def test_a_merge_of_main_still_refuses_branch_complexity(tmp_path):
    # red-first: without the exemption main's a.py is refused against the branch parent; with it
    # main's a.py passes and only the branch's c.py growth, staged in the merge, is refused.
    def main_change(root):
        (root / "a.py").write_text(function(10))

    merge_of_main(tmp_path, main_change, noop)
    (tmp_path / "c.py").write_text(function(12))  # complexity 13, the branch's delta in the merge
    git(tmp_path, "add", "c.py")
    result = hook(tmp_path)
    assert result.returncode == 1
    assert "c.py: run complexity increased" in result.stdout
    assert "a.py" not in result.stdout


@pytest.mark.slow
def test_a_merge_of_main_passes_main_module_length_and_refuses_branch_growth(tmp_path):
    # red-first: without the exemption pkg/a.py at 8 lines is refused against the branch's 5.
    def main_change(root):
        (root / "pkg").mkdir()
        (root / "pkg/a.py").write_text(module(8))  # over the 5-line limit, main's rot

    merge_of_main(tmp_path, main_change, noop)
    result = hook(tmp_path, *LINE_LIMIT)
    assert result.returncode == 0, result.stdout + result.stderr

    # The branch growing the same file past main's 8 lines in the merge is still refused.
    (tmp_path / "pkg/a.py").write_text(module(9))
    git(tmp_path, "add", "pkg/a.py")
    result = hook(tmp_path, *LINE_LIMIT)
    assert result.returncode == 1
    assert "pkg/a.py: 9 lines, over the limit of 5" in result.stdout
