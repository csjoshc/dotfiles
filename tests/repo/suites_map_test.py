"""tests/suites.toml accounts for the repo, so `run.sh --changed` cannot skip a test by forgetting a path.

Every tracked file is covered by a group, runs everything, or is listed as untested or e2e only; every
pytest file runs in exactly one group; every test file of a file-level group is listed; every entry still names something; and every list stays one entry per line.

Editing a tracked path a test file names runs that file. The names come from the strings in the file, its
same-directory helpers and its conftests, plus what the shell scripts it names source, one level down.
Not seen: the Python imports of a script a test runs (what utils/tools/dt.py imports), imports from another
directory, and paths built at run time.
"""

import ast
import fnmatch
import functools
import itertools
import re
import subprocess
import sys
import tomllib
from collections.abc import Iterator
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import scope  # noqa: E402

REPO = Path(__file__).resolve().parents[2]
SUITES = REPO / "tests/suites.toml"
RUN = "".join(p.read_text() for p in sorted((REPO / "tests").glob("suites/*.sh")))  # the suites own the --ignore lines
MAP = scope.load(SUITES)
# The text of the map: suites.toml and each suites.d table, for the format checks.
MAP_TEXT = [p.read_text() for p in (SUITES, *sorted(SUITES.with_name("suites.d").glob("*.toml")))]
TRACKED = subprocess.run(["git", "-C", str(REPO), "ls-files"], capture_output=True, text=True, timeout=30,
                         check=True).stdout.splitlines()
PYTEST = tomllib.loads((REPO / "pyproject.toml").read_text())["tool"]["pytest"]["ini_options"]
COLLECTED = [p for p in TRACKED
             if any(p.startswith(root + "/") for root in PYTEST["testpaths"])
             and any(fnmatch.fnmatchcase(Path(p).name, pat) for pat in PYTEST["python_files"])]
SKILLS_TESTS = {p for p in TRACKED if p.startswith("skills/") and fnmatch.fnmatchcase(Path(p).name, "test_*.py")}
# run_bootstrap's pytest run ignores a file another suite runs by name.
BY_NAME = set(re.findall(r"--ignore=(tests/[\w/]+\.py)", RUN))


def patterns() -> list[str]:
    """Every pattern the map holds: covers, files entries and keys, and the top-level lists."""
    files = [p for g in MAP.groups.values() for key, reads in g.files.items() for p in (key, *reads)]
    return [p for g in MAP.groups.values() for p in g.covers] + files + [*MAP.everything, *MAP.untested, *MAP.e2e_only]


def selected(*paths: str) -> scope.Selection:
    return scope.select(paths, MAP.groups, MAP.untested, MAP.everything, MAP.e2e_only)


def planned(*paths: str) -> scope.Plan:
    return scope.plan(selected(*paths), MAP.groups)


def test_every_tracked_file_is_covered_runs_everything_or_is_untested():
    assert [p for p in TRACKED if not scope.covered(p, patterns())] == []


def test_every_pytest_file_runs_in_exactly_one_group():
    owners = {p: [g.name for g in MAP.groups.values() if any(p.startswith(t.rstrip("/") + "/") for t in g.tests)]
              for p in COLLECTED if p not in BY_NAME}
    assert {p: names for p, names in owners.items() if len(names) != 1} == {}


def test_every_test_file_of_a_file_level_group_is_listed():
    level = [g for g in MAP.groups.values() if g.files]
    assert {"bootstrap", "skills"} <= {g.name for g in level}
    for group in level:
        tests = SKILLS_TESTS if group.suite == scope.SKILLS_SUITE else {
            p for p in COLLECTED if any(p.startswith(t + "/") for t in group.tests)}
        assert sorted(set(group.files) ^ tests) == [], group.name


def test_editing_a_test_path_runs_it():
    def runs(path: str, group: str) -> bool:
        selection = selected(path)
        return group in selection.groups and path in selection.files.get(group, (path,))
    in_test_dir = [(p, g.name) for g in MAP.groups.values() for t in g.tests for p in TRACKED if p.startswith(t + "/")]
    keys = [(p, g.name) for g in MAP.groups.values() for p in g.files]
    assert [hit for hit in in_test_dir + keys if not runs(*hit)] == []


def test_e2e_only_entries_are_literal_tracked_paths_no_cover_matches():
    others = [p for p in patterns() if p not in MAP.e2e_only]
    assert [p for p in MAP.e2e_only if re.search(r"[*?\[]", p) or p not in TRACKED or scope.covered(p, others)] == []


def test_every_entry_names_something_that_exists():
    suites = set(re.search(r"^suites=\(([^)]*)\)", (REPO / "tests/run.sh").read_text(), re.MULTILINE).group(1).split())  # type: ignore[union-attr]
    assert {g.suite for g in MAP.groups.values() if g.suite} <= suites
    assert [t for g in MAP.groups.values() for t in g.tests if not (REPO / t).is_dir()] == []
    assert [p for p in patterns() if not any(fnmatch.fnmatchcase(f, p) for f in TRACKED)] == [], "a stale entry"


def sorted_one_per_line(body: str) -> bool:
    entries = re.findall(r'"([^"]+)"', body)
    lines = [line.strip() for line in body.strip().splitlines()]
    return (len(entries) <= 1 or lines == [f'"{e}",' for e in entries]) and entries == sorted(entries)


def test_every_list_is_one_entry_per_line_and_sorted():
    blocks = [b for text in MAP_TEXT for b in re.finditer(r"^(\w+) = \[(.*?)\]$", text, re.MULTILINE | re.DOTALL)]
    assert [b.group(1) for b in blocks if not sorted_one_per_line(b.group(2))] == []


def test_every_files_table_is_sorted_one_entry_per_line():
    tables = [t for text in MAP_TEXT for t in re.findall(r"^\[(\w+)\.files\]\n(.*?)(?=^\[|\Z)", text, re.MULTILINE | re.DOTALL)]
    assert sorted(name for name, _ in tables) == sorted(g.name for g in MAP.groups.values() if g.files)
    bad = []
    for name, table in tables:
        lists = re.findall(r'^"([^"]+)" = \[(.*?)\]$', table, re.MULTILINE | re.DOTALL)
        keys = [key for key, _ in lists]
        if keys != sorted(keys) or len(keys) != len(MAP.groups[name].files):
            bad.append(name)
        bad += [key for key, body in lists if not sorted_one_per_line(body)]
    assert bad == []


def test_the_files_a_suite_loads_select_it():
    # iterm2/agent.py imports the first; iterm2/install.sh snapshots all three.
    for path in ("wsl/program_clone_lease.py", "wsl/procinfo.py", "wsl/opencode_session_owner.py",
                 "wsl/herdr_backend.py"):
        assert "iterm2" in selected(path).groups, path
    assert "wezterm" in selected("zsh/zshrc").groups  # wezterm/omp/e2e_test.py reads it


FILES = set(TRACKED)
DIRS = {d.as_posix() for p in TRACKED for d in Path(p).parents} - {"."}
# Leads that start a path at the checkout: `./`, or a shell variable the tests set to it or a dir in it
# (git_test.py and vscode_test.py set LIB to utils/lib/).
AT_CHECKOUT = {"./": "", "$REPO/": "", "$repo/": "", "$LIB/": "utils/lib/"}
PATH_TOKEN = re.compile(r"(\$\w+/|\./|/)?([\w.-]+(?:/[\w.-]+)*)")
# `. "$REPO/utils/lib/common.sh"`, the way utils/lib/check.sh and the bootstrap scripts load a library.
SOURCE_LINE = re.compile(r'^\s*(?:\.|source) "?\$(?:REPO|repo)/([\w./-]+)', re.MULTILINE)
# A tracked path a test names without reading it: a fixture laid out like the checkout, an output needle,
# a skip reason, or a utils/ folder that is only a LIB or sys.path root (each file there is mapped to the
# tests that read it). One shape each, so a list is simpler than a rule per shape.
NOT_READS = {
    ("tests/bootstrap/fix_links_test.py", "wezterm/tmux"),
    ("tests/bootstrap/git_test.py", "utils/lib"),
    ("tests/bootstrap/layers_test.py", "secrets/work.env.example"),
    ("tests/bootstrap/layers_test.py", "utils/lib"),
    ("tests/dt/hook_test.py", "zsh/zshrc"),
    ("tests/dt/real_repo_test.py", "docs/dt.md"),
    ("tests/dt/real_repo_test.py", "windows/tests/run.ps1"),
    ("tests/bootstrap/skills_sh_test.py", "utils/lib"),
    ("tests/bootstrap/vscode_test.py", "utils/lib"),
    ("tests/terminal/herdr_test.py", "utils/tools"),
}


@functools.cache
def parsed(path: str) -> ast.Module:
    return ast.parse((REPO / path).read_text())


def at_checkout(node: ast.expr) -> bool:
    # REPO and ROOT name the checkout; a lowercase name is a home, a tmp_path or a fixture repo.
    return isinstance(node, ast.Name) and node.id.isupper()


def strings(tree: ast.Module) -> Iterator[tuple[str, bool]]:
    """Each string the code spells, docstrings aside, and whether it starts at the checkout: a pathlib join
    onto a constant (`REPO / "utils" / "lib" / "common.sh"` is utils/lib/common.sh), or what follows `{REPO}` in an f-string."""
    docstrings = set()
    for node in ast.walk(tree):  # breadth first, so a docstring's owner comes before the docstring
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            if node.body and isinstance(first := node.body[0], ast.Expr):
                docstrings.add(id(first.value))
        elif isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in docstrings:
            yield node.value, False
        elif isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div):
            root: ast.expr = node
            parts: list[ast.expr] = []
            while isinstance(root, ast.BinOp) and isinstance(root.op, ast.Div):
                parts.insert(0, root.right)
                root = root.left
            names = []
            for part in parts:
                if not (isinstance(part, ast.Constant) and isinstance(part.value, str)):
                    break
                names.append(part.value)
            if names:
                yield "/".join(names), at_checkout(root)
        elif isinstance(node, ast.JoinedStr):
            for before, part in itertools.pairwise(node.values):
                if isinstance(before, ast.FormattedValue) and at_checkout(before.value) and isinstance(part, ast.Constant):
                    yield str(part.value), True


def paths_in(text: str, at_root: bool) -> Iterator[str]:
    """The tracked files and dirs `text` names, relative to the checkout."""
    for match in PATH_TOKEN.finditer(text):
        lead, path = match.group(1) or "", match.group(2)
        rooted = lead in AT_CHECKOUT or (at_root and match.start() == 0)
        path = AT_CHECKOUT.get(lead, "") + path
        # A one-segment dir (git, lib, zsh) is as often a command or a word, and a root-level file needs a
        # spelling from the root: a bare README.md or AGENTS.md is as often in a home or a temp repo.
        if (path in DIRS and "/" in path) or (path in FILES and ("/" in path or rooted)):
            yield path


def sources(test: str) -> tuple[list[str], list[str]]:
    """The code that runs for `test`: itself and the modules it imports from its own directory (dtcase.py),
    then the conftest.py of its directory and of each parent, all of which pytest loads for it."""
    names = []
    for node in ast.walk(parsed(test)):
        if isinstance(node, ast.Import):
            names += [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom) and node.module:
            names.append(node.module)
    helpers = [h for h in (Path(test).with_name(f"{name}.py").as_posix() for name in names) if h in FILES]
    conftests = [c for c in ((d / "conftest.py").as_posix() for d in Path(test).parents) if c in FILES]
    return [test, *helpers], conftests


@functools.cache
def named(path: str) -> frozenset[str]:
    return frozenset(p for text, at_root in strings(parsed(path)) for p in paths_in(text, at_root))


@functools.cache
def sourced(script: str) -> frozenset[str]:
    if not script.endswith(".sh"):
        return frozenset()
    return frozenset(p for p in SOURCE_LINE.findall((REPO / script).read_text()) if p in FILES)


def reads(test: str) -> set[str]:
    own, conftests = sources(test)
    found = {p for src in own for p in named(src)}
    # Not bootstrap.sh's: it sources every lib/*.sh, each mapped to the tests that exercise it, and requiring
    # all of them for every test that runs it would make any lib edit select every e2e test.
    found |= {p for script in found - {"bootstrap.sh"} for p in sourced(script)}
    # Nor a conftest's: it loads for every test below it, so the sandbox's utils/lib/check.sh would tie each one to the
    # nine files that script sources.
    return found | {p for conftest in conftests for p in named(conftest)}


def test_editing_a_path_a_test_file_names_runs_that_file():
    skills = next(g.name for g in MAP.groups.values() if g.suite == scope.SKILLS_SUITE)
    owner = {p: g.name for g in MAP.groups.values() for t in g.tests for p in COLLECTED
             if p.startswith(t + "/") and p not in BY_NAME} | dict.fromkeys(SKILLS_TESTS, skills)
    pairs = {(test, path) for test in owner for path in reads(test)}
    selection = functools.cache(selected)

    def runs(test: str, path: str) -> bool:
        group = owner[test]
        under = [path] if path in FILES else [f for f in TRACKED if f.startswith(path + "/")]
        # `untested` means no test reads a path, so a test that names one is a gap too.
        return all(group in selection(f).groups and test in selection(f).files.get(group, (test,))
                   and not scope.covered(f, MAP.untested) for f in under)

    misses = sorted(pair for pair in pairs - NOT_READS if not runs(*pair))
    # The message, since pytest's diff names only the first: one run should show every gap.
    assert misses == [], "editing these does not run the file that names them:\n" + "\n".join(map(" ".join, misses))
    assert sorted(NOT_READS - pairs) == [], "a NOT_READS pair its test no longer names"


def test_a_path_no_test_of_a_suite_reads_does_not_select_it():
    wsl_test = next(p for p in TRACKED if p.startswith("wsl/tests/"))
    for path, not_run in (("utils/lib/common.sh", {"iterm2", "wezterm", "skills"}), (wsl_test, {"wezterm", "dt"}),
                          ("wezterm/lib/util.lua", {"dt"}), ("config/global-agent-rules.md", {"skills"}), (".gitignore", {"skills"})):
        assert not_run & set(selected(path).groups) == set(), path


def test_a_skill_reference_edit_runs_only_the_skill_audit():
    result = planned("skills/spec/references/ticket-template.md")
    assert (result.pytest, result.skills) == (("tests/repo",), ("skills/skillsmith/test_skill_audit.py",))


def test_a_tidy_edit_runs_the_git_group_without_the_bootstrap_files():
    # bootstrap, dt and skills read other git/ files; pulling them in made a tidy.py edit cost minutes.
    selection = selected("git/tidy.py")
    assert selection.groups == ("git", "repo", "skills", "wsl")
    assert planned("git/tidy.py").skills == ("skills/todo/scripts/test_todo_git.py",)
