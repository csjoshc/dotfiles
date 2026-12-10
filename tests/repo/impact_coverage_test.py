"""Listing inputs (`dir/`, `:names`) rerun a unit only when its reads were listing-shaped.

A directory an import merely listed, or the repo-wide name list a `git ls-files` read, must not
rerun every unit that recorded it when one unrelated file arrives; a unit that opened nothing
under the listing, opened the changed entry, or opened a whole suffix class of it still reruns.
"""

import subprocess
import sys
import tomllib
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "lib/tools"))  # link-ok: base package owns the repository tooling
import impact  # noqa: E402  # link-ok: base package owns the repository tooling
import push_gate  # noqa: E402  # link-ok: base package owns the repository tooling


class StubStore:
    """The snapshot and removed-name answers `changed` asks a store for, nothing else."""

    def __init__(self, before: list[str] | None) -> None:
        self.before = before
        self.listing_indexes: dict = {}
        self.launchers: set[str] = set()

    def snapshot(self, record: dict) -> list[str] | None:
        return self.before

    def removed(self, record: dict, now: dict[str, str]) -> list[str]:
        return [path for path in self.before or [] if path not in now]


def state_of(files: list[str]) -> dict[str, str]:
    return impact.state({name: "100644:blob" for name in files})


def record_of(before: list[str], opened: list[str], listings: list[str]) -> dict:
    was = state_of(before)
    inputs = {path: was[path] for path in [*opened, *listings]}
    return {"inputs": inputs, "names": "snapshot", "seconds": 0.1}


def changed_of(before: list[str], opened: list[str], listings: list[str], current: list[str],
               name: str | None = None, launchers: set[str] | None = None) -> list[str]:
    store = StubStore(before)
    store.launchers = launchers or set()
    return impact.changed(record_of(before, opened, listings), state_of(current), store, name=name)


@pytest.mark.pure
def test_an_unrelated_addition_does_not_rerun_a_unit_that_opened_one_of_forty():
    before = [f"pkg/f{i:02d}.py" for i in range(40)]
    assert changed_of(before, ["pkg/f00.py"], ["pkg/"], [*before, "pkg/new.py"]) == []


@pytest.mark.pure
def test_a_same_suffix_addition_reruns_a_unit_that_opened_every_file_of_that_suffix():
    before = ["cfg/a.lua", "cfg/b.lua", "cfg/c.lua", "cfg/readme.md"]
    opened = ["cfg/a.lua", "cfg/b.lua", "cfg/c.lua"]
    assert changed_of(before, opened, ["cfg/"], [*before, "cfg/d.lua"]) == ["cfg/"]
    assert changed_of(before, opened, ["cfg/"], [*before, "cfg/notes.md"]) == []


@pytest.mark.pure
def test_a_listing_only_unit_reruns_on_any_addition():
    before = ["pkg/a.py", "pkg/b.py"]
    assert changed_of(before, [], ["pkg/"], [*before, "pkg/c.py"]) == ["pkg/"]
    # Reads elsewhere in the tree do not make this a listing of them.
    assert changed_of([*before, "other.py"], ["other.py"], ["pkg/"], [*before, "other.py", "pkg/c.py"]) == ["pkg/"]


@pytest.mark.pure
def test_a_removal_reruns_only_through_the_entry_or_suffix_that_was_opened():
    before = ["pkg/a.py", "pkg/b.py", "pkg/c.py"]
    # b.py was never opened and its suffix class was not opened in full.
    assert changed_of(before, ["pkg/a.py"], ["pkg/"], ["pkg/a.py", "pkg/c.py"]) == []
    # Removing the opened file itself reruns: its own input and its entry both moved.
    assert changed_of(before, ["pkg/a.py"], ["pkg/"], ["pkg/b.py", "pkg/c.py"]) == ["pkg/", "pkg/a.py (removed)"]


@pytest.mark.pure
def test_a_singleton_suffix_group_confers_no_sensitivity():
    before = ["lib/a.py", "lib/b.py", "lib/only.txt"]
    opened = ["lib/a.py", "lib/only.txt"]
    # Opening the sole .txt file is reading a shared file, not enumerating a suffix class.
    assert changed_of(before, opened, ["lib/"], [*before, "lib/new.txt"]) == []
    # A second .txt at record time makes the same shape a suffix class worth rerunning for.
    before = ["lib/a.py", "lib/b.py", "lib/one.txt", "lib/two.txt"]
    opened = ["lib/a.py", "lib/one.txt", "lib/two.txt"]
    assert changed_of(before, opened, ["lib/"], [*before, "lib/new.txt"]) == ["lib/"]


@pytest.mark.pure
def test_a_singleton_globber_misses_its_first_match_but_a_one_entry_directory_reruns():
    # Accepted residual, pinned as-is: the globber was its directory's only .txt reader among
    # other entries, so the first new .txt passes it by (its suffix class had one file).
    before = ["lib/a.py", "lib/b.py", "lib/only.txt"]
    assert changed_of(before, ["lib/a.py", "lib/only.txt"], ["lib/"], [*before, "lib/new.txt"]) == []
    # The other side of the boundary: that same sole .txt is the directory's only entry, so
    # opening it was opening every entry, and a new entry reruns the unit.
    assert changed_of(["lib/only.txt"], ["lib/only.txt"], ["lib/"], ["lib/only.txt", "lib/new.txt"]) == ["lib/"]


@pytest.mark.pure
def test_the_suffix_threshold_at_three_drops_a_two_file_suffix_class(monkeypatch: pytest.MonkeyPatch):
    before = ["cfg/a.lua", "cfg/b.lua", "cfg/readme.md"]
    opened = ["cfg/a.lua", "cfg/b.lua"]
    current = [*before, "cfg/c.lua"]
    assert impact.listing_sensitive("cfg/", opened, before, current)
    monkeypatch.setattr(impact, "LISTING_SUFFIX_MIN", 3)
    assert not impact.listing_sensitive("cfg/", opened, before, current)


@pytest.mark.pure
def test_opened_files_map_to_their_immediate_entry_before_grouping():
    before = ["lib/a.py", "lib/tools/impact.py", "lib/tools/other.py"]
    # The subdir entry counts as covered when any file under it was opened.
    assert impact.listing_sensitive("lib/", ["lib/tools/impact.py"], before, ["lib/a.py"])
    # A new subdir is judged by the files beneath it: the recursive .py class under lib/ was
    # not opened in full (only one of its three files was), so this stays insensitive.
    assert not impact.listing_sensitive("lib/", ["lib/tools/impact.py"], before, [*before, "lib/newsub/x.py"])
    # A file added inside an existing subdir does not change the parent listing at all.
    assert not impact.listing_sensitive("lib/", ["lib/tools/impact.py"], before, [*before, "lib/tools/new.py"])


@pytest.mark.pure
def test_a_new_subdirectory_reruns_a_recursive_suffix_pattern_finder_through_changed():
    # Every .lua under wezterm/ was opened; the .txt class was not (notes.txt stayed unread).
    before = ["wezterm/a.lua", "wezterm/sub/b.lua", "wezterm/sub/c.lua", "wezterm/readme.md", "wezterm/notes.txt"]
    opened = ["wezterm/a.lua", "wezterm/sub/b.lua", "wezterm/sub/c.lua"]
    assert changed_of(before, opened, ["wezterm/"], [*before, "wezterm/__newsub__/x.lua"]) == ["wezterm/"]
    assert changed_of(before, opened, ["wezterm/"], [*before, "wezterm/__newsub__/x.txt"]) == []


@pytest.mark.pure
def test_a_finder_that_never_entered_a_subtree_reruns_for_a_new_subdir_beside_it():
    # The windows-reach shape: every .lua under wezterm/ was opened except those under
    # wezterm/tests/, a subtree the unit never entered, so those files are out of its group.
    before = ["wezterm/a.lua", "wezterm/lib/b.lua", "wezterm/lib/c.lua",
              "wezterm/tests/d.lua", "wezterm/tests/e.lua", "wezterm/tests/f.lua",
              "wezterm/readme.md", "wezterm/notes.txt"]
    opened = ["wezterm/a.lua", "wezterm/lib/b.lua", "wezterm/lib/c.lua"]
    listings = ["wezterm/", "wezterm/tests/"]
    assert changed_of(before, opened, listings, [*before, "wezterm/__newsub__/x.lua"]) == ["wezterm/"]
    # The .txt group outside the skipped subtree was not opened in full (notes.txt unread).
    assert changed_of(before, opened, listings, [*before, "wezterm/__newsub__/x.txt"]) == []
    # Inside the skipped subtree the parent listing does not rerun it; wezterm/tests/ itself
    # does, by the listing-only rule for a directory it opened nothing under.
    assert changed_of(before, opened, listings, [*before, "wezterm/tests/x.lua"]) == ["wezterm/tests/"]


@pytest.mark.pure
def test_opening_every_entry_reruns_on_any_addition_including_a_new_suffix():
    before = ["pkg/a.py", "pkg/b.md", "pkg/sub/c.txt"]
    opened = ["pkg/a.py", "pkg/b.md", "pkg/sub/c.txt"]
    assert changed_of(before, opened, ["pkg/"], [*before, "pkg/d.zzz"]) == ["pkg/"]
    assert changed_of(before, opened, ["pkg/"], [*before, "pkg/newsub/d.py"]) == ["pkg/"]


@pytest.mark.pure
def test_the_root_listing_maps_entries_the_same_way():
    before = ["top.py", "lib/a.py"]
    assert not impact.listing_sensitive("./", ["lib/a.py"], before, [*before, "lib/b.py"])
    # Both root entries opened (the file, and the subdir through a file under it): any new entry reruns it.
    assert impact.listing_sensitive("./", before, before, [*before, "new.py"])
    assert not impact.listing_sensitive("./", ["top.py"], before, [*before, "lib/b.py"])


@pytest.mark.pure
def test_the_root_listing_through_changed():
    before = ["top.py", "lib/a.py"]
    assert changed_of(before, before, ["./"], [*before, "new.py"]) == ["./"]
    assert changed_of(before, ["lib/a.py"], ["./"], [*before, "lib/b.py"]) == []


@pytest.mark.pure
def test_a_names_unit_that_opened_few_files_does_not_rerun_on_an_unrelated_addition():
    before = [f"lib/m{i}.py" for i in range(10)] + ["notes.md"]
    assert changed_of(before, ["lib/m0.py"], [impact.NAMES], [*before, "lib/new.py"]) == []


@pytest.mark.pure
def test_a_names_unit_asserting_over_names_but_opening_unrelated_files_misses_most_additions():
    # Residual, pinned as-is: this unit read the index to assert over the names themselves, but
    # opened only src/app.py, and the snapshot cannot tell it from an incidental index reader,
    # so additions outside a suffix class it opened in full pass it by.
    before = ["src/app.py", "src/b.py", "docs/a.md", "docs/b.md"]
    assert changed_of(before, ["src/app.py"], [impact.NAMES], [*before, "src/new.py"]) == []
    assert changed_of(before, ["src/app.py"], [impact.NAMES], [*before, "docs/new.md"]) == []


@pytest.mark.pure
def test_a_names_unit_reruns_only_for_the_suffix_class_it_opened_in_full():
    before = [f"lib/m{i}.py" for i in range(4)] + ["a.md", "b.md", "c.txt"]
    opened = [f"lib/m{i}.py" for i in range(4)]
    assert changed_of(before, opened, [impact.NAMES], [*before, "elsewhere/new.py"]) == [impact.NAMES]
    assert changed_of(before, opened, [impact.NAMES], [*before, "elsewhere/new.md"]) == []
    # Opening every file in the repo reruns on any addition, a new suffix included: the
    # whole-list group, not a suffix group, is what such a unit asserted over.
    assert changed_of(before, [*before], [impact.NAMES], [*before, "x.zzz"]) == [impact.NAMES]
    # A unit that opened nothing at all recorded only the list itself.
    assert impact.listing_sensitive(impact.NAMES, [], before, [*before, "x.md"])


@pytest.mark.pure
def test_an_import_listing_does_not_rerun_its_unit_for_an_unrelated_lib_addition():
    before = ["lib/a.py", "lib/b.py", "lib/c.py", "lib/tools/t.py", "tests/unit_test.py"]
    opened = ["lib/a.py", "tests/unit_test.py"]
    listings = ["lib/", impact.NAMES]
    assert changed_of(before, opened, listings, [*before, "lib/unrelated.py"]) == []


@pytest.mark.pure
def test_genuine_pattern_finders_keep_their_sensitivity():
    # windows-reach shape: every .lua under a tree must be checked, so a new one reruns it.
    before = ["wezterm/a.lua", "wezterm/b.lua", "wezterm/c.lua", "wezterm/readme.md"]
    opened = ["wezterm/a.lua", "wezterm/b.lua", "wezterm/c.lua"]
    assert changed_of(before, opened, ["wezterm/"], [*before, "wezterm/d.lua"]) == ["wezterm/"]
    # Registry shape: every component manifest is an immediate .json file of its folder.
    before = ["components/a.json", "components/b.json", "components/c.json", "components/note.txt"]
    opened = ["components/a.json", "components/b.json", "components/c.json"]
    assert changed_of(before, opened, ["components/"], [*before, "components/d.json"]) == ["components/"]


@pytest.mark.pure
def test_a_rename_is_a_remove_and_add_pair_through_changed():
    before = ["pkg/a.py", "pkg/b.py", "pkg/c.py"]
    # Renaming the unopened b.py: neither the removed nor the added entry was opened, and the
    # .py class was not opened in full (c.py stayed unread), so the listing does not rerun it.
    assert changed_of(before, ["pkg/a.py"], ["pkg/"], ["pkg/a.py", "pkg/c.py", "pkg/d.py"]) == []
    # Renaming the opened a.py: removing it reruns the unit, under its own name as the reason.
    assert changed_of(before, ["pkg/a.py"], ["pkg/"], ["pkg/b.py", "pkg/c.py", "pkg/z.py"]) == [
        "pkg/", "pkg/a.py (removed)"]


@pytest.mark.pure
def test_removing_a_whole_directory_reruns_its_listing_readers():
    before = ["other.py", "pkg/a.py", "pkg/sub/b.py"]
    opened = ["other.py", "pkg/a.py"]
    assert changed_of(before, opened, ["pkg/", "pkg/sub/"], ["other.py"]) == [
        "pkg/ (removed)", "pkg/a.py (removed)", "pkg/sub/ (removed)", "pkg/sub/b.py (removed)"]


@pytest.mark.pure
def test_mixed_sensitive_and_insensitive_listings_in_one_record():
    before = ["pkg/a.py", "pkg/b.py", "cfg/x.lua", "cfg/y.lua", "cfg/z.md"]
    opened = ["pkg/a.py", "cfg/x.lua", "cfg/y.lua"]
    # One current tree, two listings: pkg/ is insensitive to its .py addition, cfg/ is not to its .lua.
    assert changed_of(before, opened, ["pkg/", "cfg/"], [*before, "pkg/new.py", "cfg/new.lua"]) == ["cfg/"]


@pytest.mark.pure
def test_an_old_record_without_a_snapshot_stays_sensitive():
    before = ["pkg/a.py", "pkg/b.py"]
    was = state_of(before)
    current = state_of([*before, "pkg/c.py"])
    no_names_key = {"inputs": {"pkg/": was["pkg/"], "pkg/a.py": was["pkg/a.py"]}, "seconds": 0.1}
    named_but_gone = {**no_names_key, "names": "snapshot"}
    assert impact.changed(no_names_key, current, StubStore(None)) == ["pkg/"]
    assert impact.changed(named_but_gone, current, StubStore(None)) == ["pkg/"]


@pytest.mark.pure
def test_a_content_edit_to_an_opened_file_reruns_even_when_the_listing_did_not_move():
    before = ["pkg/a.py", "pkg/b.py"]
    record = record_of(before, ["pkg/a.py"], ["pkg/"])
    now = state_of(before)
    now["pkg/a.py"] = "100644:edited"
    assert impact.changed(record, now, StubStore(before)) == ["pkg/a.py"]


def test_a_real_store_snapshot_branches_and_removed_naming(tmp_path: Path):
    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run(["git", "init", "-q", str(repo)], check=True, capture_output=True)
    store = impact.Store(repo, {})
    before = ["other.py", "pkg/a.py", "pkg/sub/b.py"]
    was = state_of(before)
    inputs = {"pkg/": was["pkg/"], "pkg/sub/": was["pkg/sub/"], "pkg/a.py": was["pkg/a.py"],
              "other.py": was["other.py"]}
    store.add("pkg_test.py", "true", inputs, 0.1, was)
    record = store.records("pkg_test.py", "true")[0]
    assert set(store.snapshot(record) or []) == set(before)
    # Both missing-snapshot branches on the real store: no names key, and a names hash whose
    # kept list was never written (or is gone).
    assert store.snapshot({"inputs": {}}) is None
    assert store.snapshot({"names": "no-such-snapshot"}) is None
    added = state_of([*before, "pkg/c.py"])
    assert impact.changed({"inputs": {"pkg/": was["pkg/"]}}, added, store) == ["pkg/"]
    assert impact.changed({"inputs": {"pkg/": was["pkg/"]}, "names": "no-such-snapshot"}, added, store) == ["pkg/"]
    # The why-naming path through the real store: removing pkg/ whole names the unopened file
    # under it that the removed listing is being rerun for.
    assert impact.changed(record, state_of(["other.py"]), store) == [
        "pkg/ (removed)", "pkg/a.py (removed)", "pkg/sub/ (removed)", "pkg/sub/b.py (removed)"]


def test_reader_counts_use_the_newest_record_not_whichever_held(tmp_path: Path):
    # The count basis is canonical: the newest record only. Here the newest record narrowed
    # (it no longer reads src/hub.py) and no longer holds (its src/other.py hash is stale),
    # so held() falls back to the older wide record. Old basis: src/a.py reads src/hub.py.
    # New basis: it does not, at this same tree, whichever records were refreshed last.
    repo = tmp_path / "repo"
    (repo / "src").mkdir(parents=True)
    subprocess.run(["git", "init", "-q", str(repo)], check=True, capture_output=True)  # boundary reason: scratch repo setup
    for name in ("src/a.py", "src/hub.py", "src/other.py"):
        (repo / name).write_text("x = 1\n")
    (repo / "test-impact.toml").write_text('[[unit]]\nfiles = ["src/*.py"]\nrun = "true"\n')
    git = ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t"]
    subprocess.run([*git, "add", "-A"], check=True, capture_output=True)  # boundary reason: scratch repo setup
    subprocess.run([*git, "commit", "-qm", "base"], check=True, capture_output=True)  # boundary reason: scratch repo setup
    config = tomllib.loads((repo / "test-impact.toml").read_text())
    unit = "src/a.py"
    command = impact.units(config, impact.listed(repo))[unit]
    store = impact.Store(repo, config)
    now = impact.state(impact.blobs(repo))
    store.add(unit, command, {"src/hub.py": now["src/hub.py"], "src/": now["src/"]}, 0.1, now)
    store.add(unit, command, {"src/other.py": "100644:" + "0" * 40, "src/": now["src/"]}, 0.1, now)
    held_record = impact.held(store.records(unit, command), now, store)
    assert held_record is not None and "src/hub.py" in held_record["inputs"], "the held fallback reads hub"
    counts = impact.reader_counts(repo)
    assert counts is not None and counts["src/hub.py"] == [], "newest basis: a.py no longer reads hub"
    assert counts["src/other.py"] == [unit] and counts["src/a.py"] == [unit]
    listings = impact.dir_reader_counts(repo)
    assert listings is not None and listings["src/"] == [unit] and listings[impact.NAMES] == []


def reader_repo(tmp_path: Path) -> Path:
    repo = tmp_path / "repo"
    (repo / "src").mkdir(parents=True)
    subprocess.run(["git", "init", "-q", str(repo)], check=True, capture_output=True)  # boundary reason: scratch repo setup
    for name in ("src/a.py", "src/b.py", "src/hub.py", "src/other.py"):
        (repo / name).write_text("x = 1\n")
    (repo / "test-impact.toml").write_text('[[unit]]\nfiles = ["src/*.py"]\nrun = "true"\n')
    git = ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t"]
    subprocess.run([*git, "add", "-A"], check=True, capture_output=True)  # boundary reason: scratch repo setup
    subprocess.run([*git, "commit", "-qm", "base"], check=True, capture_output=True)  # boundary reason: scratch repo setup
    return repo


def add_reads(repo: Path, unit: str, reads: list[str]) -> None:
    config = tomllib.loads((repo / "test-impact.toml").read_text())
    command = impact.units(config, impact.listed(repo))[unit]
    now = impact.state(impact.blobs(repo))
    impact.Store(repo, config).add(unit, command, {path: now[path] for path in reads}, 0.1, now)


def test_reader_display_lowers_after_narrowed_read(tmp_path: Path):
    # red-first: exempt ruling rescinds the union-for-caps split; tests pin the newest basis already landed
    repo = reader_repo(tmp_path)
    add_reads(repo, "src/a.py", ["src/hub.py", "src/other.py"])  # wide record, kept
    add_reads(repo, "src/a.py", ["src/other.py"])  # newest record narrowed, and it holds
    add_reads(repo, "src/b.py", ["src/hub.py"])
    config = tomllib.loads((repo / "test-impact.toml").read_text())
    records = impact.Store(repo, config).records("src/a.py", impact.units(config, impact.listed(repo))["src/a.py"])
    assert "src/hub.py" in records[1]["inputs"], "the older wide record is still kept"
    counts = impact.reader_counts(repo)
    assert counts is not None and counts["src/hub.py"] == ["src/b.py"], "display drops a.py at the next count"
    assert counts["src/other.py"] == ["src/a.py"]


def test_reader_cap_never_undercounts(tmp_path: Path):
    # red-first: exempt ruling rescinds the union-for-caps split; tests pin the newest basis already landed
    repo = reader_repo(tmp_path)
    add_reads(repo, "src/a.py", ["src/hub.py", "src/other.py"])  # wide record, kept
    add_reads(repo, "src/a.py", ["src/other.py"])  # newest record narrowed away from the hub
    add_reads(repo, "src/b.py", ["src/hub.py"])  # b's newest record still reads the hub
    counts = impact.reader_counts(repo)
    assert counts is not None and counts["src/hub.py"] == ["src/b.py"]
    at_cap = [{"path": "src/hub.py", "kind": "cap", "readers": 1, "reason": "hold at one"}]
    assert push_gate.hub_problems(counts, at_cap, base_counts={}) == [], "no union resurrection of a.py"
    below_cap = [{"path": "src/hub.py", "kind": "cap", "readers": 0, "reason": "hold at none"}]
    problems = push_gate.hub_problems(counts, below_cap, base_counts={})
    assert len(problems) == 1 and "src/hub.py has 1 readers" in problems[0], "b is never missed by the cap"
    assert "delta readers vs the base: src/b.py" in problems[0]


@pytest.mark.pure
def test_a_launcher_ignores_listing_changes_its_inside_units_do_not_read():
    # A container launcher execs through a directory without enumerating it: a sibling addition
    # must not smear it stale. The same record under a non-launcher name keeps the verdict.
    before = ["lib/tools/a.py", "lib/tools/b.py", "tests/run.sh"]
    opened = [*before]
    current = [*before, "lib/tools/c.py"]
    assert changed_of(before, opened, ["lib/tools/"], current) == ["lib/tools/"]
    assert changed_of(before, opened, ["lib/tools/"], current, name="wsl", launchers={"wsl"}) == []


@pytest.mark.pure
def test_a_launcher_ignores_names_listing_changes_too():
    # The :names half of the launcher filter: a repo-wide name-list addition that stales a
    # listing-only unit must not stale the launcher (its inside units judge listings themselves).
    before = ["lib/tools/a.py", "lib/tools/b.py"]
    assert changed_of(before, [], [impact.NAMES], [*before, "new.py"]) == [impact.NAMES]
    assert changed_of(before, [], [impact.NAMES], [*before, "new.py"], name="wsl", launchers={"wsl"}) == []


@pytest.mark.pure
def test_a_launcher_still_stales_on_its_own_file_change():
    before = ["lib/tools/a.py", "tests/run.sh"]
    record = record_of(before, [*before], ["lib/tools/"])
    store = StubStore(before)
    store.launchers = {"wsl"}
    now = state_of([*before, "lib/tools/c.py"])
    now["tests/run.sh"] = "100644:other"
    assert impact.changed(record, now, store, name="wsl") == ["tests/run.sh"]
