"""Unreachable hub budget entries refuse instead of passing silently (lib/tools/push_gate.py).

Split from push_gate_test.py, which sits at the 600-line ratchet ceiling; the scratch-repo
style and helpers mirror that file."""

import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "lib" / "tools"))
import impact  # noqa: E402  # link-ok: base package owns the repository tooling
import push_gate  # noqa: E402  # link-ok: base package owns the repository tooling

CAP = '[[hub]]\npath = "src/hub.py"\nkind = "cap"\nreaders = 2\nreason = "keep bounded"\n'


def git_in(root: Path, *args: str, stdin: str | None = None) -> str:
    return subprocess.run(["git", "-C", str(root), "-c", "user.name=Test", "-c", "user.email=test@example.invalid",
                           *args], input=stdin, check=True, capture_output=True, text=True).stdout.strip()


def hub_repo(root: Path, budget: str | None, path: str = "src/hub-budget.toml") -> str:
    """A scratch repo whose HEAD commits `budget` at `path` (None: no budget file) beside src/hub.py."""
    git_in(root.parent, "init", "-q", "--template=", str(root))
    (root / "src").mkdir()
    (root / "src" / "hub.py").write_text("x = 1\n")
    if budget is not None:
        target = root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(budget)
    git_in(root, "add", "-A")
    git_in(root, "commit", "-qm", "budget")
    return git_in(root, "rev-parse", "HEAD")


def hub_tree_problems(root: Path, rev: str) -> list[str]:
    return push_gate.hub_problems({"src/hub.py": ["a", "b", "c"]},
                                  push_gate.hub_entries(push_gate.hub_budget_at(root, rev)))


def test_hub_budget_text_needs_exactly_the_hub_key():
    # Blank text is a tree with no budget file; anything else must carry the hub key with entries,
    # or a misspelling would silently drop every cap the file was filed to enforce.
    assert push_gate.hub_entries("") == []
    assert push_gate.hub_entries(CAP)[0]["path"] == "src/hub.py"
    for text in (CAP.replace("[[hub]]", "[[hubs]]"), "hub = []\n", "# no entries\n",
                 CAP + '\nextra = 1\n'):
        with pytest.raises(ValueError, match="hub"): push_gate.hub_entries(text)


def test_a_committed_budget_with_a_misspelled_hub_key_refuses_naming_the_file(tmp_path):
    rev = hub_repo(tmp_path / "repo", CAP.replace("[[hub]]", "[[hubs]]"))
    with pytest.raises(ValueError) as caught: hub_tree_problems(tmp_path / "repo", rev)
    assert "src/hub-budget.toml" in str(caught.value) and "top level" in str(caught.value)


def test_a_committed_empty_budget_file_refuses_naming_it(tmp_path):
    rev = hub_repo(tmp_path / "repo", "")
    with pytest.raises(ValueError, match=r"src/hub-budget\.toml: .*empty"): hub_tree_problems(tmp_path / "repo", rev)


@pytest.mark.parametrize("path", ["src/typoed.py", "./src/hub.py"], ids=["typoed", "dot-slash"])
def test_a_hub_entry_for_no_file_of_the_tree_refuses_naming_it(tmp_path, path):
    # The held counts hold every tracked file, so a path they lack caps nothing: typoed, ./-prefixed
    # or renamed away, it must refuse instead of passing over its cap.
    rev = hub_repo(tmp_path / "repo", CAP.replace("src/hub.py", path))
    problems = hub_tree_problems(tmp_path / "repo", rev)
    assert len(problems) == 1 and f"{path} has a hub entry" in problems[0]


def test_a_budget_file_below_a_folder_refuses_naming_it(tmp_path):
    rev = hub_repo(tmp_path / "repo", CAP, path="src/sub/hub-budget.toml")
    with pytest.raises(ValueError, match=r"src/sub/hub-budget\.toml"): hub_tree_problems(tmp_path / "repo", rev)


def test_hub_budget_at_an_unknown_rev_refuses(tmp_path):
    hub_repo(tmp_path / "repo", CAP)
    with pytest.raises(ValueError, match="cannot list the tree"): push_gate.hub_budget_at(tmp_path / "repo", "no-such-rev")


def test_hub_budget_reads_the_committed_tree_not_the_worktree_or_index(tmp_path):
    # A raise to 99 held only in the working tree, or only in the index, must not clear the
    # committed cap of 2 over 3 readers: hub_budget_at reads the pushed tree by git show.
    root = tmp_path / "repo"
    rev = hub_repo(root, CAP)
    assert len(hub_tree_problems(root, rev)) == 1 and "src/hub.py" in hub_tree_problems(root, rev)[0]
    (root / "src" / "hub-budget.toml").write_text(CAP.replace("readers = 2", "readers = 99"))
    assert "src/hub.py" in hub_tree_problems(root, rev)[0]
    git_in(root, "add", "src/hub-budget.toml")
    assert "src/hub.py" in hub_tree_problems(root, rev)[0]
    assert "readers = 2" in push_gate.hub_budget_at(root, rev)


DIR_CAP = '[[dirs]]\npath = "src/"\nkind = "cap"\nreaders = 2\nreason = "keep listings bounded"\n'
DIR_CLASSIFIED = DIR_CAP.replace('kind = "cap"', 'kind = "classified"')


def test_a_budget_text_accepts_a_dirs_section_and_refuses_an_empty_one():
    assert push_gate.hub_entries(DIR_CAP) == []
    assert push_gate.dir_entries(DIR_CAP)[0]["path"] == "src/"
    assert push_gate.dir_entries(CAP) == []
    for text in ("dirs = []\n", '[[dirs]]\npath = "src/hub.py"\nkind = "cap"\nreaders = 2\nreason = "x"\n'):
        with pytest.raises(ValueError, match="hub"): push_gate.dir_entries(text)


def test_a_cap_refusal_names_delta_readers_against_the_base_not_the_alphabetical_tail():
    # b is the only new reader vs the base; c sorted last but was already a reader there, so
    # naming c (the old readers[count:] tail) would send the author to narrow the wrong unit.
    problems = push_gate.hub_problems({"src/hub.py": ["a", "b", "c"]}, push_gate.hub_entries(CAP),
                                      base_counts={"src/hub.py": ["a", "c"]})
    assert len(problems) == 1 and "delta readers vs the base: b" in problems[0] and "past its count: c" not in problems[0]


def test_a_cap_refusal_with_no_new_readers_vs_the_base_says_so():
    problems = push_gate.hub_problems({"src/hub.py": ["a", "b", "c"]}, push_gate.hub_entries(CAP),
                                      base_counts={"src/hub.py": ["a", "b", "c"]})
    assert len(problems) == 1 and "no new readers vs the base" in problems[0]


def test_a_new_dir_reader_past_a_cap_dir_entry_refuses_naming_the_delta():
    problems = push_gate.hub_problems({}, [], dirs=push_gate.DirBudget(
        {"src/": ["a", "b", "c"]}, push_gate.dir_entries(DIR_CAP), {"src/": ["a", "c"]}))
    assert len(problems) == 1 and "cap entry" in problems[0] and "delta readers vs the base: b" in problems[0]


def test_a_new_dir_reader_past_a_classified_dir_entry_passes_without_an_update():
    # A classified count is derived at run time, so it is never a refusal: storing it would make
    # every branch that adds a reader edit the same line.
    assert push_gate.hub_problems({}, [], dirs=push_gate.DirBudget(
        {"src/": ["a", "b", "c"]}, push_gate.dir_entries(DIR_CLASSIFIED), None)) == []


def test_a_classified_entry_may_omit_its_count_and_a_cap_may_not():
    bare = DIR_CLASSIFIED.replace("readers = 2\n", "")
    assert push_gate.dir_entries(bare)[0]["path"] == "src/"
    with pytest.raises(ValueError, match="cap entry .* needs its readers ceiling"):
        push_gate.dir_entries(DIR_CAP.replace("readers = 2\n", ""))


def test_a_dir_reader_at_an_updated_classified_dir_count_passes():
    updated = DIR_CLASSIFIED.replace("readers = 2", "readers = 3").replace("keep listings bounded", "listing recorded, growth noted")
    assert push_gate.hub_problems({}, [], dirs=push_gate.DirBudget(
        {"src/": ["a", "b", "c"]}, push_gate.dir_entries(updated), None)) == []


def test_a_dir_entry_for_no_listing_of_the_tree_refuses_naming_it():
    problems = push_gate.hub_problems({}, [], dirs=push_gate.DirBudget(
        {"src/": []}, push_gate.dir_entries(DIR_CAP.replace('"src/"', '"gone/"')), None))
    assert len(problems) == 1 and "gone/" in problems[0] and "not a listing of this tree" in problems[0]


BRANCH = [("refs/heads/feature", "a" * 40)]


def test_check_passes_a_classified_dir_reader_past_its_entry(tmp_path):
    # A classified count is derived, so neither the stored number nor its update is a refusal;
    # this pins dirs_of threading through check/hub_refusals. hub_base_of/dir_base_of are
    # supplied but unpinned here (the cap leg below pins base threading).
    def run(budget):
        return push_gate.check(BRANCH, tmp_path, {"a" * 40: "b" * 40}.__getitem__, lambda _: "", lambda _: {},
                               hubs_of=lambda _: {}, hub_budget_of=lambda _: budget,
                               hub_base_of=lambda _: {}, dirs_of=lambda _: {"src/": ["a", "b", "c"]},
                               dir_base_of=lambda _: {"src/": ["a", "b"]})

    assert run(DIR_CLASSIFIED) == ""
    updated = DIR_CLASSIFIED.replace("readers = 2", "readers = 3").replace(
        "keep listings bounded", "listing recorded, growth noted")
    assert run(updated) == ""


def test_a_classified_count_growth_is_noted_not_refused(tmp_path, capsys):
    # The disposition is unchanged, so the push passes; the growth is printed so it is not
    # silently accepted. A cap entry would refuse instead.
    budget = CAP.replace('kind = "cap"', 'kind = "classified"')

    def run(hubs, base):
        return push_gate.check(BRANCH, tmp_path, {"a" * 40: "b" * 40}.__getitem__, lambda _: "", lambda _: {},
                               hubs_of=lambda _: hubs, hub_budget_of=lambda _: budget,
                               hub_base_of=lambda _: base)

    assert run({"src/hub.py": ["a", "b", "c"]}, {"src/hub.py": ["a", "b"]}) == ""
    assert "note: src/hub.py grew 2 -> 3 readers, classified (disposition unchanged)" in capsys.readouterr().err
    assert run({"src/hub.py": ["a", "b"]}, {"src/hub.py": ["a", "b"]}) == ""
    assert "note:" not in capsys.readouterr().err


def test_check_names_cap_dir_delta_readers_vs_the_base(tmp_path):
    # Cap leg through check/hub_refusals at the empty-stale callsite (push_gate.py:563): the
    # refusal must name the readers the base lacked. Dropping dir_base_of threading there turns
    # it into the excess-count fallback, going red here; a wrong (empty) base changes the named
    # delta, so the base values are pinned, not decorative. The stale-branch callsite
    # (push_gate.py:577) is pinned by the next test.
    def run(dir_base_of):
        return push_gate.check(BRANCH, tmp_path, {"a" * 40: "b" * 40}.__getitem__, lambda _: "", lambda _: {},
                               hubs_of=lambda _: {}, hub_budget_of=lambda _: DIR_CAP,
                               hub_base_of=lambda _: {}, dirs_of=lambda _: {"src/": ["a", "b", "c"]},
                               dir_base_of=dir_base_of)

    message = run(lambda _: {"src/": ["a"]})
    assert "src/" in message and "delta readers vs the base: b, c" in message
    wrong_base = run(lambda _: {})
    assert "delta readers vs the base: a, b, c" in wrong_base and wrong_base != message
    no_base = run(None)
    assert "1 reader(s) past its count" in no_base and "delta readers" not in no_base


def test_check_names_cap_dir_delta_readers_on_the_stale_branch(tmp_path):
    # The other hub_refusals callsite in check() (push_gate.py:577), reached only when stale
    # units are non-empty and the empty-stale branch above is not taken. Severing dir_base_of
    # threading at that callsite alone turns this leg red (excess-count fallback, no delta
    # names) while the empty-stale leg above stays green.
    message = push_gate.check(BRANCH, tmp_path, {"a" * 40: "b" * 40}.__getitem__, lambda _: "",
                              lambda _: {"some_unit": ["src/app.py"]},
                              hubs_of=lambda _: {}, hub_budget_of=lambda _: DIR_CAP,
                              hub_base_of=lambda _: {}, dirs_of=lambda _: {"src/": ["a", "b", "c"]},
                              dir_base_of=lambda _: {"src/": ["a"]})
    assert "some_unit" in message, "the stale branch was not taken"
    assert "delta readers vs the base: b, c" in message


def test_hub_budget_at_keeps_a_classified_entry_that_has_no_count(tmp_path):
    # The merged text is rebuilt from parsed entries: a classified entry without a count must
    # survive it (the count is derived later), while a cap keeps its ceiling.
    root = tmp_path / "repo"
    rev = hub_repo(root, CAP + DIR_CLASSIFIED.replace("readers = 2\n", ""))
    merged = push_gate.hub_budget_at(root, rev)
    assert push_gate.hub_entries(merged)[0]["path"] == "src/hub.py"
    assert "readers" not in push_gate.dir_entries(merged)[0]
    assert push_gate.hub_problems({}, [], dirs=push_gate.DirBudget(
        {"src/": ["a", "b"]}, push_gate.dir_entries(merged), None)) == []


def test_a_dirs_section_survives_hub_budget_at_into_a_dir_budget(tmp_path):
    root = tmp_path / "repo"
    rev = hub_repo(root, CAP + DIR_CLASSIFIED)
    merged = push_gate.hub_budget_at(root, rev)
    listed = push_gate.dir_entries(merged)
    assert [(e["path"], e["kind"], e["readers"], e["reason"]) for e in listed] == [
        ("src/", "classified", 2, "keep listings bounded")]
    assert push_gate.hub_entries(merged)[0]["path"] == "src/hub.py"
    problems = push_gate.hub_problems({}, [], dirs=push_gate.DirBudget({"src/": ["a", "b", "c"]}, listed, None))
    assert problems == []


LOCK = '[[hub]]\npath = "package-lock.json"\nkind = "classified"\nreason = "not an interface"\n'
MANY = [f"unit{i}" for i in range(100)]


def test_a_lockfile_or_built_asset_with_many_readers_is_not_a_hub():
    # Tests scan the tree, so a lockfile collects readers; nothing imports it, so neither its
    # count nor an entry for it is judged, while the same count on source code still refuses.
    assert push_gate.hub_problems({"package-lock.json": MANY}, []) == []
    assert push_gate.hub_problems({"package-lock.json": MANY}, push_gate.hub_entries(LOCK)) == []
    assert push_gate.hub_problems({"av/web/dist/bundle.js": MANY}, []) == []
    assert len(push_gate.hub_problems({"src/hub.py": MANY}, [])) == 1
    # A source file that merely looks generated is not excluded.
    assert len(push_gate.hub_problems({"src/generated.py": MANY}, [])) == 1


def test_a_file_already_past_the_limit_at_the_base_needs_no_entry():
    # Derived disposition: already a hub at the base, its category is reported (hub_budget.py
    # counts), not maintained as a committed entry. Crossing since the base still refuses.
    assert push_gate.hub_problems({"src/hub.py": MANY}, [], base_counts={"src/hub.py": MANY}) == []
    crossed = push_gate.hub_problems({"src/hub.py": MANY}, [], base_counts={"src/hub.py": ["a"]})
    assert len(crossed) == 1 and "crossed the hub limit since the base" in crossed[0]
    # A record restart evicts base-vintage records, collapsing base counts; the base listing
    # (in git history) grandfathers the same file, while a never-listed file still refuses.
    assert push_gate.hub_problems({"src/hub.py": MANY}, [], base_counts={},
                                  base_listed={"src/hub.py"}) == []
    assert len(push_gate.hub_problems({"src/hub.py": MANY}, [], base_counts={},
                                      base_listed={"src/other.py"})) == 1


def test_derived_categories_come_from_reader_breadth():
    counts = {f"f{i}.py": ["scanner"] for i in range(10)} | {"src/hub.py": ["scanner"], "src/other.py": ["unit"]}
    scanners = push_gate.scanner_units(counts)
    assert scanners == {"scanner"}
    assert push_gate.derived_category("src/hub.py", ["scanner"], scanners) == "scan"
    assert push_gate.derived_category("src/hub.py", ["unit"], scanners) == "runtime"


def test_an_entry_for_an_excluded_path_is_ignored_with_a_note(tmp_path, capsys):
    # The entry is dropped with a note, not refused as an entry for no file of the tree.
    def run(hubs):
        return push_gate.check(BRANCH, tmp_path, {"a" * 40: "b" * 40}.__getitem__, lambda _: "", lambda _: {},
                               hubs_of=lambda _: hubs, hub_budget_of=lambda _: LOCK)

    assert run({"package-lock.json": MANY}) == ""
    err = capsys.readouterr().err
    assert "note: package-lock.json" in err and "ignored" in err
    assert run({}) == ""


def test_hub_counts_are_read_once_for_the_notes_and_the_refusal(tmp_path):
    # One verdict, one vintage: growth notes and the cap refusal judge the same read, so a
    # publication landing between them cannot make the note and the refusal disagree.
    calls: dict[str, int] = {"hubs": 0, "dirs": 0}

    def hubs(_sha):
        calls["hubs"] += 1
        return {"src/hub.py": ["a", "b", "c"]}

    def dirs(_sha):
        calls["dirs"] += 1
        return {"src/": ["a", "b", "c"]}

    message = push_gate.check(BRANCH, tmp_path, {"a" * 40: "b" * 40}.__getitem__, lambda _: "", lambda _: {},
                              hubs_of=hubs, hub_budget_of=lambda _: CAP + DIR_CAP,
                              hub_base_of=lambda _: {}, dirs_of=dirs, dir_base_of=lambda _: {})
    assert "src/hub.py" in message and "src/" in message
    assert calls == {"hubs": 1, "dirs": 1}


class StubBasis:
    """A basis stand-in naming its digest and cold set, for check()'s disclosure plumbing."""

    def __init__(self, digest: str, changed: tuple[str, ...] = ()) -> None:
        self.digest, self._changed = digest, changed

    def describe(self) -> str:
        return f"basis {self.digest}: 3 unit(s) captured, 1 cold (u3)"

    def changed_vs(self, other: "StubBasis") -> list[str]:
        return list(self._changed)


def test_check_discloses_the_basis_and_names_a_repair_segment_break(tmp_path, capsys):
    bases = iter([StubBasis("aaaa1111"), StubBasis("bbbb2222", ("u1", "u2"))])
    stale_calls: list[str] = []

    def stale_of(sha):
        stale_calls.append(sha)
        return {"u1": ["src/app.py"]}

    message = push_gate.check(BRANCH, tmp_path, {"a" * 40: "b" * 40}.__getitem__, lambda _: "", stale_of,
                              repair=lambda _sha: (True, "repaired"),
                              basis_of=lambda _sha: next(bases))
    err = capsys.readouterr().err
    assert "basis aaaa1111" in err and "1 cold (u3)" in err
    assert "basis changed after repair: aaaa1111 -> bbbb2222" in message
    assert "changed units: u1, u2" in message and stale_calls == ["a" * 40, "a" * 40]


def _hub_counts_repo(root: Path) -> impact.Store:
    """A committed repo whose units a and b each read src/hub.py and list src/, with both halves classified."""
    import tomllib

    git_in(root.parent, "init", "-q", "--template=", str(root))
    (root / "src").mkdir()
    (root / "src" / "hub.py").write_text("x = 1\n")
    (root / "src" / "hub-budget.toml").write_text(
        CAP.replace('kind = "cap"', 'kind = "classified"').replace("readers = 2\n", "")
        + DIR_CLASSIFIED.replace("readers = 2\n", ""))
    (root / "test-impact.toml").write_text(
        '[[unit]]\nname = "a"\nrun = "true"\n[[unit]]\nname = "b"\nrun = "true"\n')
    git_in(root, "add", "-A")
    git_in(root, "commit", "-qm", "budget and units")
    config = tomllib.loads((root / "test-impact.toml").read_text())
    store = impact.Store(root, config)
    now = impact.state(impact.blobs(root))
    for name in ("a", "b"):
        store.add(name, "true", {"src/hub.py": now["src/hub.py"], "src/": now["src/"]}, 0.1, now)
    return store


def _readers_by_path(rows) -> dict[str, int]:
    return {row["path"]: row["readers"] for row in rows}


def test_hub_rows_judge_both_count_halves_over_one_captured_basis(tmp_path):
    # The counts report's two halves (files and listings) come from one vintage: a narrower
    # record published after capture moves neither half of the pinned rows.
    root = tmp_path / "repo"
    store = _hub_counts_repo(root)
    basis = impact.capture_basis(root, ("HEAD",))
    before = push_gate.hub_rows(root, "HEAD", basis)
    assert _readers_by_path(before)["src/hub.py"] == 2 and _readers_by_path(before)["src/"] == 2

    now = impact.state(impact.blobs(root))
    store.add("a", "true", {}, 0.1, now)

    assert push_gate.hub_rows(root, "HEAD", basis) == before
    assert _readers_by_path(push_gate.hub_rows(root, "HEAD"))["src/hub.py"] == 1


def test_hub_rows_refuse_a_corrupt_record_at_capture_but_stale_fails_closed(tmp_path):
    # A corrupt record held at capture refuses the hub leg by name; the stale leg over the
    # same basis still fails closed, listing the unit stale rather than excusing it.
    root = tmp_path / "repo"
    store = _hub_counts_repo(root)
    store.path("a", "true").write_text("not json\n")
    basis = impact.capture_basis(root, ("HEAD",))

    with pytest.raises(ValueError, match="record for unit a is unreadable; rerun it"):
        push_gate.hub_rows(root, "HEAD", basis)
    assert "a" in impact.stale_units(root, "HEAD", basis)


@pytest.mark.slow
def test_hub_budget_counts_refuses_a_corrupt_record_at_capture_by_name(tmp_path):
    # The counts CLI names the corrupt record on stderr and exits nonzero, never a traceback.
    root = tmp_path / "repo"
    store = _hub_counts_repo(root)
    store.path("a", "true").write_text("not json\n")
    env = {name: value for name, value in os.environ.items() if name != "TEST_IMPACT_PINNED_BASIS"}
    done = subprocess.run([sys.executable, "-B", str(ROOT / "lib" / "tools" / "hub_budget.py"),
                           "counts", "--tree", "HEAD"], cwd=root, capture_output=True, text=True,
                          check=False, env=env)
    assert done.returncode != 0, done.stdout + done.stderr
    assert "record for unit a is unreadable; rerun it" in done.stderr
    assert "Traceback" not in done.stderr


@pytest.mark.slow
def test_hub_budget_counts_discloses_its_basis_on_stderr(tmp_path):
    # The CLI captures once and discloses on stderr, so the table on stdout stays machine-clean.
    # Run as a subprocess: importing hub_budget here would grow this tree's import closure.
    root = tmp_path / "repo"
    _hub_counts_repo(root)
    done = subprocess.run([sys.executable, "-B", str(ROOT / "lib" / "tools" / "hub_budget.py"),
                           "counts", "--tree", "HEAD"], cwd=root, capture_output=True, text=True, check=False)
    assert done.returncode == 0, done.stderr
    assert "src/hub.py" in done.stdout and "readers 2" in done.stdout
    assert "basis " in done.stderr


def test_a_smoke_log_listed_after_capture_cannot_enter_the_evaluation(tmp_path):
    # The smoke leg is pinned to the log list captured with the basis: a passing log that
    # appears after capture belongs to the next evaluation, not this one.
    tree, sha = "b" * 40, "a" * 40
    logs = tmp_path / ".agent-local" / "logs"
    logs.mkdir(parents=True)
    command = "uv run pytest -q -n 4 tests/av/board_ui -m board_smoke"
    (logs / "board-ui.log").write_text(
        f"state={tree}\nlongrun: board-ui in {tmp_path}: {command} \n5 passed in 1.0s\n")
    (logs / "board-ui.log.exit").write_text("0\n")

    def run(snapshot):
        return push_gate.check(BRANCH, tmp_path, {sha: tree}.__getitem__, lambda _: "", lambda _: {},
                               touches_gate=lambda _: True, smoke_of=lambda _: command.split(),
                               source_of=lambda _: "av/web/src/", log_snapshot_of=lambda _: snapshot)

    assert run(None) == ""
    assert "extra gate smoke" in run([])
