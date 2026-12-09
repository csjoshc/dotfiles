"""Property proof for line-level staleness: the judge may hold a unit only when the mutation site cannot reach it.

Cases are structured mutations (replace, delete, insert, span edits, comment/blank-only edits) applied to known files
against known executed-line sets. The expected verdict is computed in this file from the mutation site alone - the old
lines removed or rewritten, whether the edit is a pure insertion, and whether the new text parses - never from
`impact.affected_lines` or its diff parsing. A case holds exactly when the implementation judges honestly: a pure
insertion holds only for a file with no executed line, a removal or rewrite holds only when no removed old line was
executed, and a new file that does not parse never holds.

Two diff producers feed the same parser. The site-true diff is built here from the mutation site, so it tests the
parser and the rule. The difflib diff is built by stdlib `difflib` from the old and new text, so it tests whether a
different producer would still be sound. A third, end-to-end test uses real git blobs through `Store.changed`, because
that is the path `stale` takes in production.

Repeated identical contiguous lines are the known ambiguity: several old lines with the same text can be deleted or
inserted at indistinguishable sites, and a diff producer attributes the edit to one copy (git to the last copy of a
run). The generated repeat cases therefore execute a whole run or none of it - a verdict derived from the site is
only well-defined there - and one end-to-end case with a partially executed run is marked xfail rather than silently
excluded.
"""
# ruff: noqa: F401, F811 - the repo fixture is imported for pytest to discover

import difflib
import subprocess
from typing import NamedTuple

from impact_support import impact, pytest, repo

pytestmark = pytest.mark.slow


class Case(NamedTuple):
    ident: str
    old: tuple[str, ...]
    new: tuple[str, ...]
    executed: frozenset[int] | None  # None: no line set at all (whole-file fallback)
    removed: frozenset[int]  # old lines removed or rewritten; empty for a pure insertion
    insertion: bool
    parses: bool
    start: int  # first removed old line (1-based), or old lines before a pure insertion
    added: tuple[str, ...]


def _parses(lines: tuple[str, ...]) -> bool:
    try:
        compile("".join(lines), "mod.py", "exec")
    except (SyntaxError, ValueError):
        return False
    return True


def _ranges(executed: frozenset[int] | None) -> list[list[int]] | None:
    if executed is None:
        return None
    return impact.merge_ranges([[line, line] for line in sorted(executed)])


def expected_hold(case: Case) -> bool | None:
    """None means the judge must map every line (no line set, or the new file does not parse)."""
    if case.executed is None or not case.parses:
        return None
    if case.insertion:
        return not case.executed
    return case.removed.isdisjoint(case.executed)


def site_diff(case: Case) -> str:
    """A unified diff with no context, built from the site: removed lines then added lines, one hunk."""
    removed = [case.old[line - 1] for line in sorted(case.removed)]
    if removed and case.added:
        header = f"@@ -{case.start},{len(removed)} +{case.start},{len(case.added)} @@\n"
    elif removed:
        header = f"@@ -{case.start},{len(removed)} +{case.start - 1},0 @@\n"
    elif case.added:
        header = f"@@ -{case.start},0 +{case.start + 1},{len(case.added)} @@\n"
    else:
        return ""
    return header + "".join("-" + line for line in removed) + "".join("+" + line for line in case.added)


def difflib_diff(case: Case) -> str:
    return "".join(difflib.unified_diff(case.old, case.new, lineterm="\n", n=0))


def _mutate(ident: str, old: tuple[str, ...], executed: frozenset[int] | None, start: int,
            removed_count: int, added: tuple[str, ...]) -> Case:
    """One case: replace `removed_count` old lines from `start` (1-based) with `added`; start is the insertion point
    (old lines before it) when removed_count is 0."""
    if removed_count:
        removed = frozenset(range(start, start + removed_count))
        new = old[:start - 1] + added + old[start - 1 + removed_count:]
    else:
        removed = frozenset()
        new = old[:start] + added + old[start:]
    assert new != old, ident
    return Case(ident, old, tuple(new), executed, removed, not removed_count, _parses(tuple(new)), start, added)


def _replacement(line: str, pos: int) -> str:
    if line.startswith("#"):
        return f"# replaced {pos}\n"
    if not line.strip():
        return "   \n"
    return f"mut{pos} = {pos}0\n"


DISTINCT = tuple(f"v{i} = {i}\n" for i in range(1, 13))
MIXED = (
    "# header comment\n", "a = 1\n", "\n", "b = 2\n", "# middle comment\n",
    "c = 3\n", "\n", "d = 4\n", "e = 5  # trailing\n", "# final comment\n",
)
REPEATED = ("head = 0\n",) + ("pass\n",) * 5 + ("foot = 9\n",)
REPEATED_CODE = ("total = 0\n",) + ("total += 1\n",) * 6 + ("done = total\n",)
REPEATED_NOTES = (
    "first = 1\n", "# note\n", "# note\n", "# note\n", "# note\n", "second = 2\n", "\n", "\n", "\n", "third = 3\n",
)
NONCONTIGUOUS = ("x = 1\n", "a = 2\n", "x = 1\n", "b = 3\n", "x = 1\n", "c = 4\n")


def _cases_for(name: str, old: tuple[str, ...], variants: list[frozenset[int] | None]) -> list[Case]:
    """Single-line and span edits at every position, insertions at the edges and the middle, for each executed set."""
    cases: list[Case] = []
    n = len(old)
    for vi, executed in enumerate(variants):
        tag = f"{name}/v{vi}"
        spots = [1, n // 2, n] if executed is None else list(range(1, n + 1))
        for pos in spots:
            cases.append(_mutate(f"{tag}/replace{pos}", old, executed, pos, 1, (_replacement(old[pos - 1], pos),)))
            cases.append(_mutate(f"{tag}/delete{pos}", old, executed, pos, 1, ()))
        if executed is not None:
            for pos in (1, n // 2, n - 1):
                if pos + 1 <= n:
                    cases.append(_mutate(f"{tag}/replace2-{pos}", old, executed, pos, 2,
                                         (f"span{pos} = {pos}\n", f"span{pos}b = {pos}\n")))
                    cases.append(_mutate(f"{tag}/delete2-{pos}", old, executed, pos, 2, ()))
            for pos in (0, n // 2, n):
                cases.append(_mutate(f"{tag}/ins-code{pos}", old, executed, pos, 0, (f"ins{pos} = {pos}\n",)))
                cases.append(_mutate(f"{tag}/ins-blank{pos}", old, executed, pos, 0, ("\n",)))
                cases.append(_mutate(f"{tag}/ins-comment{pos}", old, executed, pos, 0, ("# inserted\n",)))
            for pos in (2, n - 1):
                if pos <= n and old[pos - 1].strip() and not old[pos - 1].startswith("#"):
                    cases.append(_mutate(f"{tag}/trailing{pos}", old, executed, pos, 1,
                                         (old[pos - 1].rstrip("\n") + "  # note\n",)))
                if pos <= n:
                    cases.append(_mutate(f"{tag}/syntax{pos}", old, executed, pos, 1, ("broken = (\n",)))
    return cases


def _generated() -> list[Case]:
    cases: list[Case] = []
    cases += _cases_for("distinct", DISTINCT, [frozenset({5}), frozenset({1, 12}), frozenset({3, 4, 5}), frozenset(), None])
    cases += _cases_for("mixed", MIXED, [frozenset({2, 4}), frozenset({6, 9}), frozenset({4, 6, 8})])
    # Contiguous repeat runs execute whole or not at all: a site verdict is only well-defined then (see the module note).
    cases += _cases_for("repeated", REPEATED, [frozenset({1, 7}), frozenset({2, 3, 4, 5, 6}), frozenset({1, 2, 3, 4, 5, 6, 7})])
    cases += _cases_for("repeated-code", REPEATED_CODE, [frozenset({1, 8}), frozenset({2, 3, 4, 5, 6, 7}), frozenset({1, 8}) | frozenset(range(2, 8))])
    cases += _cases_for("repeated-notes", REPEATED_NOTES, [frozenset({1}), frozenset({6, 10}), frozenset({1, 6, 10})])
    # Identical lines separated by distinct lines are anchored by their neighbours, so a partially executed set is sound.
    cases += _cases_for("noncontiguous", NONCONTIGUOUS, [frozenset({1}), frozenset({3}), frozenset({5}), frozenset({1, 3, 5})])
    # Inserting a copy of a repeated line, inside the run and at its edges.
    for vi, executed in enumerate((frozenset({1, 7}), frozenset({2, 3, 4, 5, 6}))):
        for pos in (1, 3, 6):
            cases.append(_mutate(f"repeated/v{vi}/ins-copy{pos}", REPEATED, executed, pos, 0, ("pass\n",)))
    return cases


CASES = _generated()


@pytest.mark.pure
@pytest.mark.parametrize("case", CASES, ids=[case.ident for case in CASES])
def test_the_site_true_diff_is_judged_by_the_mutation_site(case: Case):
    """Equality, not just implication: the parser maps a removed executed line, spares an unexecuted one, and treats
    every insertion into a file with executed lines as affected."""
    affected = impact.affected_lines(site_diff(case), _ranges(case.executed), case.parses)
    want = expected_hold(case)
    if want is None:
        assert affected is None, case.ident
    elif want:
        assert affected == [], f"{case.ident}: judge reached executed lines the site does not touch: {affected}"
    else:
        assert affected, f"{case.ident}: judge held a unit whose executed lines the site removes or rewrites"


def _difflib_params() -> list[object]:
    params: list[object] = []
    for case in CASES:
        if case.ident == "noncontiguous/v1/delete2-3":
            # Deleting lines 3-4 (a repeated `x = 1` and its anchor `b = 3`) leaves the same text as deleting
            # lines 1-2, and difflib picks the latter, away from the executed line 3. Git picks lines 4-5 likewise.
            params.append(pytest.param(case, marks=pytest.mark.xfail(
                strict=True, reason="a span deletion overlapping a repeated line and its anchor has several "
                                    "alignments with the same resulting text; difflib and git both pick one away "
                                    "from the executed site")))
        else:
            params.append(case)
    return params


@pytest.mark.pure
@pytest.mark.parametrize("case", _difflib_params(), ids=[case.ident for case in CASES])
def test_a_difflib_produced_diff_is_sound_on_the_same_sites(case: Case):
    """Soundness only: difflib may over-select on repeats, but holding must never reach an executed removal, a
    rewrite, or an insertion into a file with executed lines. Agreement counts for this oracle are in REPLAY.md."""
    affected = impact.affected_lines(difflib_diff(case), _ranges(case.executed), case.parses)
    if affected == []:
        assert expected_hold(case) is True, (
            f"{case.ident}: difflib diff held a unit the site reaches (removed={sorted(case.removed)}, "
            f"insertion={case.insertion}, executed={sorted(case.executed or ())})")


def commit_all(root, message: str) -> None:
    subprocess.run(["git", "-C", str(root), "add", "-A"], check=True, capture_output=True)
    subprocess.run(["git", "-C", str(root), "-c", "user.name=t", "-c", "user.email=t@t",
                    "commit", "-q", "-m", message], check=True, capture_output=True)


def committed(root, name: str, text: str) -> str:
    """Write and commit a file, returning its blob id: both versions stay in the object store."""
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    path.touch()
    commit_all(root, name)
    return impact.blobs(root)[name]


def _by_id(ident: str) -> Case:
    return next(case for case in CASES if case.ident == ident)


# A representative subset through real git blobs: the production path (`Store.changed` via `stale`), not a hand diff.
END_TO_END = [
    "distinct/v0/replace5", "distinct/v0/replace9", "distinct/v0/delete5", "distinct/v1/delete3",
    "distinct/v1/ins-code6", "distinct/v2/replace2-6", "distinct/v2/delete2-1", "distinct/v0/syntax11",
    "mixed/v0/replace3", "mixed/v0/replace5", "mixed/v1/delete8", "mixed/v1/ins-blank5",
    "mixed/v2/trailing9", "mixed/v2/delete1", "repeated/v0/replace3", "repeated/v0/delete6",
    "repeated/v1/replace4", "repeated/v1/delete2", "repeated/v1/ins-copy3", "repeated-code/v0/replace5",
    "repeated-code/v1/delete7", "repeated-notes/v1/replace2", "repeated-notes/v2/delete8",
    "repeated-notes/v0/ins-comment0", "noncontiguous/v1/delete3", "noncontiguous/v2/replace5",
    "noncontiguous/v3/delete1",
]


@pytest.mark.parametrize("ident", END_TO_END)
def test_git_blobs_are_judged_by_the_mutation_site(repo, ident: str):
    case = _by_id(ident)
    was = committed(repo, "mod.py", "".join(case.old))
    store = impact.Store(repo, {})
    record = {"inputs": {"mod.py": was}, "seconds": 0.1, "lines": {"mod.py": _ranges(case.executed)}}
    now_blob = committed(repo, "mod.py", "".join(case.new))
    now = impact.state({"mod.py": now_blob})
    held = impact.stale([record], now, store) is None
    assert impact.changed(record, now, store, impact._line_union([record])) == ([] if held else ["mod.py"])
    assert held == (expected_hold(case) is True), ident


@pytest.mark.xfail(strict=True, reason="git diff attributes deleting one of several identical contiguous lines to the "
                                       "last copy of the run, so a partially executed run can lose its executed copy "
                                       "while the judge holds; no diff text can tell which copy went")
def test_deleting_the_executed_copy_of_a_repeated_line_stales(repo):
    old = ("head = 0\n",) + ("pass\n",) * 5 + ("foot = 9\n",)
    was = committed(repo, "mod.py", "".join(old))
    store = impact.Store(repo, {})
    record = {"inputs": {"mod.py": was}, "seconds": 0.1, "lines": {"mod.py": [[3, 3]]}}
    new = old[:2] + old[3:]  # the site deletes line 3, an executed copy; git reports the deletion at the run's end
    committed(repo, "mod.py", "".join(new))
    assert impact.stale([record], impact.state(impact.blobs(repo)), store) == ["mod.py"]
