#!/usr/bin/env python3
"""red_first.py: every test added or changed between base and head must fail without the change.

Runs those tests at head, then against base source plus head tests, with names that head adds
stubbed to return None. A test that still passes there does not pin the change and is flagged.
Read-only on git: both trees are `git archive` exports in a temp dir.

Exit 0 PASS, 1 FAIL, 2 could not run. JSON verdict on stdout.
"""
from __future__ import annotations

import argparse
import ast
import fnmatch
import json
import os
import re
import shlex
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from collections.abc import Callable
from pathlib import Path
from typing import Any, cast

FLAG_HINT = ("passes without the change: assert on a value only the new code produces; if it pins "
             "existing behavior on purpose, put `# red-first: exempt <reason>` inside the test")
EXEMPT = re.compile(r"(?:#|//|--|/\*|<!--)\s*red-first:\s*exempt\b\s*(.*?)\s*(?:\*/|-->)?$")
# Two stubs for names head adds: a test that passes against the raising one never really calls
# the new code (FAIL); one that passes only against the None one asserts little (WEAK).
STUBS: dict[str, Callable[[], list[ast.stmt]]] = {
    "raise": lambda: [ast.Raise(exc=ast.Call(func=ast.Name(id="NotImplementedError", ctx=ast.Load()),
                                             args=[ast.Constant("red-first stub")], keywords=[]))],
    "none": lambda: [ast.Return(value=ast.Constant(value=None))],
}
# An editable install's finder resolves modules missing from the export to the real working tree.
RUN_PYTEST = ("import sys; sys.meta_path[:] = [f for f in sys.meta_path "
              "if 'editable' not in getattr(f, '__name__', type(f).__name__).lower()]; "
              "import pytest; sys.exit(pytest.main(sys.argv[1:]))")


class GateError(Exception):
    pass


def git(repo: Path, *args: str) -> str:
    r = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True)
    if r.returncode:
        raise GateError(f"git {' '.join(args)}: {r.stderr.strip()}")
    return r.stdout.strip()


def resolve(repo: Path, rev: str) -> str:
    # A rev that starts with '-' would be parsed as an option by later git calls.
    if rev.startswith("-"):
        raise GateError(f"bad revision {rev!r}")
    return git(repo, "rev-parse", "--verify", "--end-of-options", f"{rev}^{{commit}}")


def snapshot_worktree(repo: Path) -> str:
    """Commit object for the working tree, untracked files included, via a throwaway index.
    Writes git objects only: the real index, refs and files are untouched."""
    with tempfile.TemporaryDirectory(prefix="red-first-idx.") as d:
        env = {**os.environ, "GIT_INDEX_FILE": str(Path(d, "index"))}
        def run(*args: str) -> str:
            r = subprocess.run(["git", "-C", str(repo), *args], env=env, capture_output=True, text=True)
            if r.returncode:
                raise GateError(f"git {' '.join(args)}: {r.stderr.strip()}")
            return r.stdout.strip()
        run("read-tree", "HEAD")
        run("add", "-A")
        tree = run("write-tree")
        return run("-c", "user.name=red-first", "-c", "user.email=red-first@invalid",
                   "commit-tree", tree, "-p", "HEAD", "-m", "red-first worktree snapshot")


def default_base(repo: Path, head: str) -> str:
    for ref in ("main", "origin/main", "master", "origin/master"):
        try:
            return git(repo, "merge-base", head, resolve(repo, ref))
        except GateError:
            continue
    raise GateError("no main or master branch to diff against; pass --base <the commit you branched from>")


def export(repo: Path, rev: str, dest: Path) -> None:
    dest.mkdir(parents=True)
    archive = subprocess.run(["git", "-C", str(repo), "archive", rev], capture_output=True)
    if archive.returncode:
        raise GateError(f"git archive {rev}: {archive.stderr.decode().strip()}")
    subprocess.run(["tar", "-x", "-C", str(dest)], input=archive.stdout, check=True)


def is_test_path(path: str) -> bool:
    p = Path(path)
    return (p.suffix == ".py" and (
        "tests" in p.parts or "test" in p.parts or p.name.startswith("test_")
        or p.name.endswith("_test.py") or p.name == "conftest.py"))


def changed_files(repo: Path, base: str, head: str) -> list[tuple[str, str]]:
    out = git(repo, "diff", "--name-status", "--no-renames", base, head)
    return [(line[0], line.split("\t", 1)[1]) for line in out.splitlines() if line]


def read(tree: Path, rel: str) -> str | None:
    p = tree / rel
    return p.read_text() if p.is_file() else None


# --- which tests changed -------------------------------------------------------------------

def _testcase_classes(tree: ast.Module) -> set[str]:
    """Names pytest collects as unittest TestCase subclasses, including aliases and local chains."""
    imported = {alias.asname or alias.name for node in tree.body
                if isinstance(node, ast.ImportFrom) and node.module == "unittest"
                for alias in node.names if alias.name.endswith("TestCase")}
    classes = {node.name: node for node in tree.body if isinstance(node, ast.ClassDef)}
    cases: set[str] = set()
    while True:
        found = {name for name, node in classes.items() if name not in cases and any(
            (isinstance(base, ast.Name)
             and (base.id in imported or base.id in cases or base.id.endswith("TestCase")))
            or (isinstance(base, ast.Attribute) and base.attr.endswith("TestCase"))
            for base in node.bases)}
        if not found:
            return cases
        cases |= found


def test_defs(src: str | None) -> dict[str, ast.FunctionDef | ast.AsyncFunctionDef]:
    if not src:
        return {}
    try:
        tree = ast.parse(src)
    except SyntaxError:
        return {}
    out: dict[str, ast.FunctionDef | ast.AsyncFunctionDef] = {}
    cases = _testcase_classes(tree)
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith("test"):
            out[node.name] = node
        elif isinstance(node, ast.ClassDef) and (node.name.startswith("Test") or node.name in cases):
            for sub in node.body:
                if isinstance(sub, (ast.FunctionDef, ast.AsyncFunctionDef)) and sub.name.startswith("test"):
                    out[f"{node.name}::{sub.name}"] = sub
    return out


def exemption(src: str, node: ast.FunctionDef | ast.AsyncFunctionDef) -> str | None:
    lines = src.splitlines()
    start = min([d.lineno for d in node.decorator_list] + [node.lineno]) - 2  # one line above too
    for line in lines[max(start, 0):node.end_lineno or node.lineno]:
        m = EXEMPT.search(line)
        if m:
            return m.group(1).strip() or "no reason given"
    return None


def candidate_tests(head_tree: Path, base_tree: Path, test_files: list[str]) -> list[dict]:
    found = []
    for rel in test_files:
        head_src = read(head_tree, rel)
        if head_src is None or Path(rel).name == "conftest.py":
            continue
        base_defs = {k: ast.dump(v) for k, v in test_defs(read(base_tree, rel)).items()}
        for name, node in test_defs(head_src).items():
            if base_defs.get(name) != ast.dump(node):
                found.append({"id": f"{rel}::{name}", "exempt": exemption(head_src, node)})
    return found


# --- base source with head's new names stubbed ---------------------------------------------

def stub_def(node: ast.AST, kind: str) -> ast.AST:
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
        node.body = STUBS[kind]()
    elif isinstance(node, ast.ClassDef):
        for sub in node.body:
            if isinstance(sub, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                stub_def(sub, kind)
    return node


def defined_names(body: list[ast.stmt]) -> set[str]:
    names = set()
    for node in body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            names.add(node.name)
        elif isinstance(node, (ast.Assign, ast.AnnAssign)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            names |= {t.id for t in targets if isinstance(t, ast.Name)}
    return names


def stubbed_source(base_src: str | None, head_src: str, kind: str) -> str:
    """Base module plus a stub for every top-level name or method head adds."""
    head = ast.parse(head_src)
    base = ast.parse(base_src or "")
    have = defined_names(base.body)
    base_imports = {ast.dump(n) for n in base.body if isinstance(n, (ast.Import, ast.ImportFrom))}
    base_classes = {n.name: n for n in base.body if isinstance(n, ast.ClassDef)}

    # New imports go after any __future__ imports so stubbed classes can resolve their bases.
    new_imports = [n for n in head.body if isinstance(n, (ast.Import, ast.ImportFrom))
                   and ast.dump(n) not in base_imports
                   and not (isinstance(n, ast.ImportFrom) and n.module == "__future__")]
    added: list[ast.stmt] = []
    for node in head.body:
        if isinstance(node, ast.ClassDef) and node.name in base_classes:
            bc = base_classes[node.name]
            methods = defined_names(bc.body)
            bc.body += [cast(ast.stmt, stub_def(m, kind)) for m in node.body
                        if isinstance(m, (ast.FunctionDef, ast.AsyncFunctionDef)) and m.name not in methods]
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and node.name not in have:
            added.append(cast(ast.stmt, stub_def(node, kind)))
        elif isinstance(node, (ast.Assign, ast.AnnAssign)):
            new = defined_names([node]) - have
            added += [ast.Assign(targets=[ast.Name(id=n, ctx=ast.Store())], value=ast.Constant(None))
                      for n in sorted(new)]
    cut = next((i for i, n in enumerate(base.body)
                if not (isinstance(n, ast.ImportFrom) and n.module == "__future__")
                and not (i == 0 and isinstance(n, ast.Expr) and isinstance(n.value, ast.Constant))), len(base.body))
    base.body = base.body[:cut] + new_imports + base.body[cut:] + added
    return ast.unparse(ast.fix_missing_locations(base)) + "\n"


def build_base(base_tree: Path, head_tree: Path, files: list[tuple[str, str]], kind: str) -> None:
    """Turn the base export into base source + head tests + stubs for head's new names."""
    for _st, rel in files:
        head_src = read(head_tree, rel)
        dest = base_tree / rel
        if is_test_path(rel) or not rel.endswith(".py"):
            if is_test_path(rel):
                if head_src is None:
                    dest.unlink(missing_ok=True)
                else:
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    dest.write_text(head_src)
            continue
        if head_src is None:
            continue
        try:
            text = stubbed_source(read(base_tree, rel), head_src, kind)
        except SyntaxError:
            continue
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(text)


# --- running pytest ------------------------------------------------------------------------

def find_python(repo: Path, override: str | None) -> str:
    if override:
        return override
    for cand in (repo / ".venv/bin/python", repo / "venv/bin/python"):
        if cand.exists():
            return str(cand)
    raise GateError("no .venv/bin/python or venv/bin/python in the repo; pass --python <interpreter with pytest>")


def run_pytest(python: str, tree: Path, ids: list[str], timeout: int) -> tuple[dict[str, str], str]:
    """Return {test_id: passed|failed|error|missing} plus a log tail."""
    xml = tree / ".red_first.xml"
    env = {**os.environ, "PYTHONPATH": str(tree) + os.pathsep + os.environ.get("PYTHONPATH", ""),
           "PYTHONDONTWRITEBYTECODE": "1"}
    cmd = [python, "-c", RUN_PYTEST, "-q", "-p", "no:cacheprovider", f"--junitxml={xml}", *ids]
    try:
        r = subprocess.run(cmd, cwd=tree, env=env, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        raise GateError(f"pytest timed out after {timeout}s in {tree.name}") from None
    log = (r.stdout + r.stderr)[-3000:]
    results: dict[str, list[str]] = {}
    if xml.exists():
        for case in ET.parse(xml).iter("testcase"):
            # junit classname is dotted path + optional class; rebuild the pytest node id.
            name = re.sub(r"\[.*\]$", "", case.get("name", ""))
            parts = case.get("classname", "").split(".")
            outcome = "passed"
            if case.find("failure") is not None or case.find("error") is not None:
                outcome = "failed"
            elif case.find("skipped") is not None:
                outcome = "skipped"
            for tid in ids:
                rel, _, func = tid.partition("::")
                mod = rel[:-3].replace("/", ".")
                cls, _, meth = func.rpartition("::")
                if name == meth and ".".join(parts) == (f"{mod}.{cls}" if cls else mod):
                    results.setdefault(tid, []).append(outcome)
    out = {}
    for tid in ids:
        got = results.get(tid)
        if not got:
            out[tid] = "error" if r.returncode in (2, 3, 4) or "error" in log.lower() else "missing"
        elif "failed" in got:
            out[tid] = "failed"
        elif all(o == "skipped" for o in got):
            out[tid] = "skipped"
        else:
            out[tid] = "passed"
    return out, log


# --- any shape: one command, run at head and at base -----------------------------------------

CHECK_DIRS = {"test", "tests", "__tests__", "spec", "specs", "e2e"}
CHECK_NAME = re.compile(r"(\.(test|spec)\.\w+$)|(^test_.*\.py$)|(_test\.\w+$)|(Tests?\.(java|kt)$)")
# Base failing for these reasons proves only that a name is missing, not that an assertion holds.
MISSING_SYMBOL = re.compile(
    r"ModuleNotFoundError|ImportError|cannot import name|Cannot find module|Failed to resolve import"
    r"|is not exported|does not provide an export named|error TS2305|error TS2307|error TS2339"
    r"|cannot find symbol|is not a function|is not defined|has no attribute|does not exist", re.I)
TOOLCHAIN = (".venv", "venv", "node_modules")


def is_check_path(path: str) -> bool:
    p = Path(path)
    return bool(CHECK_DIRS & set(p.parts[:-1])) or bool(CHECK_NAME.search(p.name))


def mirror_node_modules(src: Path, dest: Path) -> None:
    """Rebuild node_modules from links. Relative links (pnpm workspace packages, .pnpm store
    entries) are copied verbatim so a workspace package resolves to the export, not the repo."""
    dest.mkdir()
    for entry in src.iterdir():
        target = dest / entry.name
        if entry.is_symlink():
            target.symlink_to(os.readlink(entry))
        elif entry.is_dir() and entry.name.startswith("@"):
            mirror_node_modules(entry, target)
        else:
            target.symlink_to(entry)


def link_toolchain(repo: Path, tree: Path) -> None:
    """Symlink every installed toolchain dir (monorepos have one per package) into the export."""
    for root, dirs, _ in os.walk(repo):
        hits = [d for d in dirs if d in TOOLCHAIN]
        for d in hits:
            rel = Path(root, d).relative_to(repo)
            if not (tree / rel.parent).is_dir() or (tree / rel).exists():
                continue
            if d == "node_modules":
                mirror_node_modules(repo / rel, tree / rel)
            else:
                (tree / rel).symlink_to(repo / rel)
        dirs[:] = [d for d in dirs if d not in TOOLCHAIN and d != ".git"]


def run_cmd(cmd: str, tree: Path, timeout: int) -> tuple[int, str]:
    try:
        r = subprocess.run(cmd, shell=True, cwd=tree, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        raise GateError(f"--cmd timed out after {timeout}s in {tree.name}") from None
    return r.returncode, (r.stdout + r.stderr)[-3000:]


def junit_cases(path: Path) -> dict[str, str] | None:
    """{classname::name: passed|skipped|failed: <first line of message>} from any runner's JUnit XML."""
    if not path.exists():
        return None
    out = {}
    for case in ET.parse(path).iter("testcase"):
        key = f"{case.get('classname', '')}::{re.sub(r'\[.*\]$', '', case.get('name', ''))}"
        bad = case.find("failure") if case.find("failure") is not None else case.find("error")
        if bad is not None or case.get("failure"):
            msg = ((bad.get("message") if bad is not None else None) or (bad.text if bad is not None else "")
                   or case.get("failure", "") or "")
            out[key] = "failed: " + " ".join(msg.split())[:160]
        elif case.find("skipped") is not None:
            out.setdefault(key, "skipped")
        else:
            out.setdefault(key, "passed")
    return out


def case_exemption(case_id: str, files: list[list[str]]) -> dict | None:
    """An exempt marker in any comment style within a few lines of the case's name."""
    name = case_id.rsplit("::", 1)[-1].split(" > ")[-1]
    for lines in files:
        for i, line in enumerate(lines):
            if name and name in line:
                for near in lines[max(i - 2, 0):i + 6]:
                    m = EXEMPT.search(near)
                    if m:
                        return {"status": "exempt", "detail": m.group(1) or "no reason given"}
    return None


def judge_case(at_base: str | None) -> dict:
    if at_base == "passed":
        return {"status": "flagged", "detail": FLAG_HINT}
    if at_base and MISSING_SYMBOL.search(at_base):
        return {"status": "weak", "detail": f"fails at base only on a missing name: {at_base[8:]}"}
    if at_base is None:
        # The case never ran at base, usually because its file failed to import there.
        return {"status": "weak", "detail": "did not run at base (file-level error, likely a missing import)"}
    return {"status": "red", "detail": at_base}


def gate_cmd(repo: Path, base: str, head: str, cmd: str, checks: list[str] | None, timeout: int,
             only: str | None = None) -> dict:
    files = changed_files(repo, base, head)
    auto = [rel for st, rel in files if st != "D" and is_check_path(rel)]
    # A mixed commit (say Python backend plus TS frontend) needs one run per shape.
    checks = checks or [rel for rel in auto if not only or fnmatch.fnmatch(rel, only)]
    others = [rel for _, rel in files if rel not in auto]
    verdict: dict[str, Any] = {"mode": "cmd", "base": base, "head": head, "cmd": cmd, "checks": checks,
               "kind": "feature" if others else "tests-only"}
    if not others:
        return {**verdict, "verdict": "PASS", "detail": "only checks changed, so nothing can be red-first"}
    if not checks:
        return {**verdict, "verdict": "FAIL", "detail": "the change adds or edits no checks; pass --checks"}
    def expand(tree: Path, tag: str | None = None) -> str:
        # Absolute paths, so runners that resolve filters from a sub-package root still match.
        return (cmd.replace("{checks}", " ".join(shlex.quote(str(tree / c)) for c in checks))
                .replace("{junit}", shlex.quote(str(tree.parent / f"{tag or tree.name}.junit.xml"))))

    per_case = "{junit}" in cmd

    with tempfile.TemporaryDirectory(prefix="red-first.") as tmp:
        head_tree, base_tree = Path(tmp).resolve() / "head", Path(tmp).resolve() / "base"
        export(repo, head, head_tree)
        export(repo, base, base_tree)
        if per_case:
            # Cases base's own checks already report are pre-existing; only new ones are judged.
            # Runs on the raw export, so parametrized names expand exactly as the runner sees them.
            link_toolchain(repo, base_tree)
            run_cmd(expand(base_tree, "orig"), base_tree, timeout)
            existing = set(junit_cases(Path(tmp).resolve() / "orig.junit.xml") or {})
        for rel in checks:
            dest = base_tree / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes((head_tree / rel).read_bytes())
        for tree in (head_tree, base_tree):
            link_toolchain(repo, tree)
        head_rc, head_log = run_cmd(expand(head_tree), head_tree, timeout)
        if head_rc:
            return {**verdict, "verdict": "FAIL", "detail": f"fails at head (exit {head_rc}); fix the checks first",
                    "head_log_tail": head_log[-1500:]}
        base_rc, base_log = run_cmd(expand(base_tree), base_tree, timeout)
        if per_case:
            head_cases = junit_cases(Path(tmp).resolve() / "head.junit.xml")
            base_cases = junit_cases(Path(tmp).resolve() / "base.junit.xml")
            if head_cases is None:
                raise GateError("--cmd has {junit} but the runner wrote no JUnit XML at head")
            head_text = [(head_tree / c).read_text(errors="replace").splitlines() for c in checks]
            verdict["tests"] = [{"id": k, **(case_exemption(k, head_text) or judge_case((base_cases or {}).get(k)))}
                                for k, o in head_cases.items() if o == "passed" and k not in existing]
    verdict["base_log_tail"] = base_log[-1500:]
    if any(t["status"] == "flagged" for t in verdict.get("tests", [])):
        n = sum(t["status"] == "flagged" for t in verdict["tests"])
        return {**verdict, "verdict": "FAIL", "detail": f"{n} new case(s) pass without the change"}
    if base_rc == 0:
        return {**verdict, "verdict": "FAIL",
                "detail": FLAG_HINT}
    if "tests" in verdict:
        weak = sum(t["status"] == "weak" for t in verdict["tests"])
        if weak:
            return {**verdict, "verdict": "WEAK", "detail": (
                f"{weak} new case(s) fail at base only on a missing name; a reviewer must confirm "
                "they would catch a wrong implementation")}
        return {**verdict, "verdict": "PASS", "detail": f"all {len(verdict['tests'])} new cases fail at base"}
    if MISSING_SYMBOL.search(base_log):
        return {**verdict, "verdict": "WEAK", "detail": (
            f"base fails (exit {base_rc}) but on a missing name, not an assertion; "
            "a reviewer must confirm the checks would catch a wrong implementation")}
    return {**verdict, "verdict": "PASS", "detail": f"checks fail at base (exit {base_rc}) and pass at head"}


# --- main ----------------------------------------------------------------------------------

def gate(repo: Path, base_rev: str | None, head_rev: str, python: str | None, timeout: int,
         cmd: str | None = None, checks: list[str] | None = None, only: str | None = None) -> dict:
    head = resolve(repo, head_rev)
    base = resolve(repo, base_rev) if base_rev else default_base(repo, head)
    if git(repo, "rev-parse", f"{base}^{{tree}}") == git(repo, "rev-parse", f"{head}^{{tree}}"):
        raise GateError("base equals head: nothing to check")
    if cmd:
        return gate_cmd(repo, base, head, cmd, checks, timeout, only)
    files = changed_files(repo, base, head)
    test_files = [rel for _, rel in files if is_test_path(rel)]
    source_py = [rel for _, rel in files if rel.endswith(".py") and not is_test_path(rel)]
    verdict: dict[str, Any] = {"mode": "python", "base": base, "head": head,
               "kind": "feature" if source_py else "tests-only", "tests": []}
    if not source_py:
        verdict.update(verdict="PASS", detail="no source change, so no test can be red-first")
        return verdict

    py = find_python(repo, python)
    with tempfile.TemporaryDirectory(prefix="red-first.") as tmp:
        head_tree, base_tree = Path(tmp).resolve() / "head", Path(tmp).resolve() / "base"
        export(repo, head, head_tree)
        export(repo, base, base_tree)
        cands = candidate_tests(head_tree, base_tree, test_files)
        if not cands:
            verdict.update(verdict="PASS", detail="source changed but no tests were added or changed")
            return verdict
        ids = [c["id"] for c in cands]
        at_head, head_log = run_pytest(py, head_tree, ids, timeout)
        green = [i for i in ids if at_head[i] == "passed"]
        build_base(base_tree, head_tree, files, "raise")
        at_base, base_log = run_pytest(py, base_tree, green, timeout) if green else ({}, "")
        # Rerun what failed against the raising stub with a None stub, to spot weak asserts.
        retry = [i for i in green if at_base[i] != "passed"]
        none_tree = Path(tmp).resolve() / "base-none"
        export(repo, base, none_tree)
        build_base(none_tree, head_tree, files, "none")
        at_none, _ = run_pytest(py, none_tree, retry, timeout) if retry else ({}, "")

    for c in cands:
        tid, h = c["id"], at_head[c["id"]]
        if h == "skipped":
            row = {"status": "skipped", "detail": "skipped at head (marker or missing dependency); not judged"}
        elif h != "passed":
            row = {"status": "fails_at_head", "detail": f"{h} at head; fix it before red-first can judge it"}
        elif c["exempt"]:
            row = {"status": "exempt", "detail": c["exempt"]}
        elif at_base[tid] == "passed":
            row = {"status": "flagged", "detail": FLAG_HINT}
        elif at_none.get(tid) == "passed":
            row = {"status": "weak", "detail": "passes when the new code just returns None; assert on a "
                                                "value only the new code produces, or justify it"}
        elif at_base[tid] == "error":
            row = {"status": "red", "detail": "errors at base (collection or import), not a clean failure"}
        else:
            row = {"status": "red", "detail": f"{at_base[tid]} at base"}
        verdict["tests"].append({"id": tid, **row})
    bad = [t for t in verdict["tests"] if t["status"] in ("flagged", "fails_at_head")]
    weak = [t for t in verdict["tests"] if t["status"] == "weak"]
    verdict["verdict"] = "FAIL" if bad else "WEAK" if weak else "PASS"
    verdict["detail"] = (f"{len(bad)} of {len(cands)} changed tests do not pin the change" if bad
                         else f"{len(weak)} of {len(cands)} changed tests only fail on a raising stub" if weak
                         else f"all {len(cands)} changed tests fail without the change")
    if bad:
        verdict["log_tail"] = {"head": head_log[-1500:], "base": base_log[-1500:]}
    return verdict


EPILOG = """\
how it works: it exports --head (or, with --worktree, your uncommitted work) and --base with
`git archive` into a temp dir and never touches your working tree, index or refs. Base gets head's
changed tests copied in; every command runs from the export's root, sees the repo's installed
.venv/node_modules, and globs are repo-relative. No commit needed: use --worktree while iterating.

  python3 red_first.py --worktree                    the usual inner loop: judge what's on disk now

  python3 red_first.py                               Python: each added or changed test function
  python3 red_first.py --base HEAD~1                 judge only the last commit
  python3 red_first.py --python "$(which python)"    no <repo>/.venv; any interpreter with pytest
  python3 red_first.py --cmd 'cd web && npx vitest run --reporter=junit --outputFile={junit} {checks}' \\
      --only 'web/*'                                 any runner; {junit} gives per-case verdicts
  python3 red_first.py --cmd 'JEST_JUNIT_OUTPUT_FILE={junit} npx jest --ci --reporters=jest-junit {checks}'
  {checks} = absolute paths of the changed check files in each tree; --checks picks them by hand

Python mode stubs every name head adds, twice: once raising, once returning None.
Passing against the raising stub means the test never exercises the new code (flagged);
passing only against the None stub means it asserts little (weak). Changed names run base code.

verdicts (JSON on stdout; stderr always ends with one summary line):
  PASS   every added or changed test fails without the change            exit 0
  WEAK   some fail at base only on a missing name, a None stub, or never  exit 0 (1 with --strict)
         ran there; say why in the PR or tighten the assert
  FAIL   flagged (passes without the change) or fails at head            exit 1
  ERROR  could not run: bad ref, no main (pass --base), no interpreter    exit 2
"kind" is feature, or tests-only when no source changed (nothing to judge: PASS).

fixing a flag: assert on a value only the new code produces. A test that pins existing behavior
on purpose (characterization before a refactor) gets a `red-first: exempt <reason>` comment inside
its body, in the file's own comment style (# or //). With --cmd this needs {junit}.
"""


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0], epilog=EPILOG,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--base", help="default: merge-base with main")
    ap.add_argument("--head", default="HEAD")
    ap.add_argument("--worktree", action="store_true",
                    help="judge uncommitted work (untracked files included) instead of --head")
    ap.add_argument("--repo", default=".")
    ap.add_argument("--python", help="default: <repo>/.venv/bin/python")
    ap.add_argument("--timeout", type=int, default=120, help="seconds per test run")
    ap.add_argument("--strict", action="store_true", help="WEAK exits 1 too (for hooks and CI)")
    ap.add_argument("--cmd", help="any shape: shell command that must pass at head and fail at base; "
                                  "{checks} expands to the changed check files")
    ap.add_argument("--checks", nargs="+", help="with --cmd: check files to carry to base (default: auto)")
    ap.add_argument("--only", help="with --cmd: glob that scopes auto-detected checks to one shape")
    args = ap.parse_args(argv)
    try:
        repo = Path(git(Path(args.repo), "rev-parse", "--show-toplevel"))
        head = snapshot_worktree(repo) if args.worktree else args.head
        v = gate(repo, args.base, head, args.python, args.timeout, args.cmd, args.checks, args.only)
    except GateError as e:
        print(json.dumps({"verdict": "ERROR", "error": str(e)}, indent=2))
        print(f"red-first: ERROR: {e}", file=sys.stderr)
        return 2
    print(json.dumps(v, indent=2))
    for t in v.get("tests", []):
        if t["status"] in ("flagged", "fails_at_head"):
            print(f"red-first: {t['id']}: {t['detail']}", file=sys.stderr)
    for t in v.get("tests", []):
        if t["status"] == "weak":
            print(f"red-first: weak: {t['id']}: {t['detail']}", file=sys.stderr)
    print(f"red-first: {v['verdict']}: {v['detail']}", file=sys.stderr)
    # WEAK passes, but the verdict tells the reviewer what still needs a human look.
    return 0 if v["verdict"] == "PASS" or (v["verdict"] == "WEAK" and not args.strict) else 1


if __name__ == "__main__":
    sys.exit(main())
