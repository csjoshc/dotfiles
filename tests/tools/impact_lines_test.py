"""A record's executed line ranges: additive to `inputs`, merged, and unioned across the records that hold."""
# ruff: noqa: F401, F811 - the repo fixture is imported for pytest to discover

import json
import sqlite3
import subprocess

from impact_support import impact, pytest, repo

pytestmark = pytest.mark.slow


@pytest.mark.pure
def test_many_adjacent_ranges_normalise_to_one():
    ranges = [[number, number] for number in range(1, 2001)]
    assert impact.merge_ranges(ranges) == [[1, 2000]]
    assert impact.normalize_lines({"big.py": ranges}) == {"big.py": [[1, 2000]]}


@pytest.mark.pure
def test_ranges_merge_when_overlapping_adjacent_or_duplicated():
    assert impact.merge_ranges([[5, 6], [1, 2], [2, 3], [3, 3], [8, 9], [9, 12]]) == [[1, 3], [5, 6], [8, 12]]
    assert impact.merge_ranges([[4, 2], [7, 6]]) == []  # inverted ranges are dropped
    assert impact.merge_ranges([]) == []


@pytest.mark.pure
def test_a_file_with_no_ranges_is_omitted_never_stored_empty():
    assert impact.normalize_lines({"a.py": [[1, 1], [2, 3]], "b.py": [], "c.py": [[7, 7]]}) == {
        "a.py": [[1, 3]], "c.py": [[7, 7]]}


def test_a_record_roundtrips_its_lines_and_inputs_unchanged(repo):
    store = impact.Store(repo, {})
    now = impact.state({"a.py": "100644:1", "b.py": "100644:2"})
    inputs = {"a.py": now["a.py"], "b.py": now["b.py"]}
    store.add("unit", "cmd", inputs, 0.1, now,
              lines={"a.py": [[1, 2], [2, 4], [9, 9]], "b.py": [[5, 5], [6, 6]]})

    [record] = store.records("unit", "cmd")
    assert record["inputs"] == inputs
    assert record["lines"] == {"a.py": [[1, 4], [9, 9]], "b.py": [[5, 6]]}


def test_store_collects_container_launchers_from_inside_units(repo):
    store = impact.Store(repo, {"unit": [
        {"name": "wsl", "run": "x"},
        {"inside": "wsl", "name": "check", "run": "y"},
        {"name": "plain", "run": "z"},
    ]})
    assert store.launchers == {"wsl"}


def test_an_old_record_reads_and_a_file_without_lines_is_whole_file(repo):
    store = impact.Store(repo, {})
    now = impact.state({"a.py": "100644:1", "data.txt": "100644:2"})
    store.add("unit", "cmd", {"a.py": now["a.py"]}, 0.1, now, lines={"a.py": [[1, 2]]})

    path = store.path("unit", "cmd")
    kept = json.loads(path.read_text())
    kept.append({"inputs": {"data.txt": now["data.txt"]}, "seconds": 0.1, "names": now[impact.NAMES]})
    path.write_text(json.dumps(kept))

    records = store.records("unit", "cmd")
    assert "lines" not in records[-1]
    # Absent from the line map is whole-file fallback (None), never an empty set.
    assert impact._line_union(records) == {"a.py": [[1, 2]], "data.txt": None}
    assert impact._line_union([records[-1]]) == {"data.txt": None}


def test_the_union_spans_every_kept_record_that_holds(repo):
    store = impact.Store(repo, {})
    now = impact.state({"a.py": "100644:1"})
    store.add("unit", "cmd", {"a.py": now["a.py"]}, 0.1, now, lines={"a.py": [[1, 2]]})
    store.add("unit", "cmd", {"a.py": now["a.py"]}, 0.1, now, lines={"a.py": [[2, 3], [8, 9]]})

    records = store.records("unit", "cmd")
    assert len(records) == 2
    assert impact._line_union(records) == {"a.py": [[1, 3], [8, 9]]}


def _coverage_db(path, files, arcs="0", schema=7):
    """A coverage data file with the schema the decoder reads: line n is bit n of the numbits blob."""
    db = sqlite3.connect(path)
    db.executescript("create table meta (key text, value text);"
                     "create table coverage_schema (version integer);"
                     "create table file (id integer primary key, path text);"
                     "create table line_bits (file_id integer, context_id integer, numbits blob);")
    db.execute("insert into meta values ('has_arcs', ?)", (arcs,))
    db.execute("insert into coverage_schema values (?)", (schema,))
    for file_id, name, nums in files:
        db.execute("insert into file values (?, ?)", (file_id, name))
        blob: bytearray = bytearray(max(nums, default=0) // 8 + 1) if nums else bytearray()
        for num in nums:
            blob[num // 8] |= 1 << num % 8
        db.execute("insert into line_bits values (?, 1, ?)", (file_id, bytes(blob)))
    db.commit()
    db.close()


@pytest.mark.pure
def test_coverage_data_decodes_to_merged_executed_lines(tmp_path):
    slot = tmp_path / "slot"
    (slot / "pkg").mkdir(parents=True)
    (slot / "pkg/mod.py").write_text("a\nb\nc\nd\ne\n")
    (slot / "data.txt").write_text("a\nb\nc\nd\ne\n")
    _coverage_db(tmp_path / "coverage", [
        (1, str(slot / "pkg/mod.py"), [1, 3]),
        (2, str(slot / "data.txt"), [2]),
        (3, "/outside/mod.py", [4]),
    ])
    _coverage_db(tmp_path / "coverage.host.pid1.X", [(1, str(slot / "pkg/mod.py"), [3, 5, 99])])

    lines, found = impact._coverage_lines(slot, tmp_path / "coverage", {"pkg/mod.py", "data.txt"})

    assert found
    # Parallel files merge; the data file and the outside path contribute nothing, and line 99 is past the file's end.
    assert lines == {"pkg/mod.py": [1, 3, 5]}


@pytest.mark.pure
def test_a_coverage_json_report_decodes_to_executed_lines(tmp_path):
    slot = tmp_path / "slot"
    (slot / "pkg").mkdir(parents=True)
    (slot / "pkg/mod.py").write_text("a\nb\nc\n")
    (slot / "data.txt").write_text("a\nb\nc\n")
    report = {"files": {
        str(slot / "pkg/mod.py"): {"executed_lines": [1, 3, 99]},
        str(slot / "data.txt"): {"executed_lines": [2]},
        "/outside/mod.py": {"executed_lines": [1]},
    }}

    assert impact._coverage_json_lines(report, slot, {"pkg/mod.py", "data.txt"}) == {"pkg/mod.py": [1, 3]}


@pytest.mark.pure
def test_branch_coverage_data_is_not_decoded(tmp_path):
    slot = tmp_path / "slot"
    slot.mkdir()
    (slot / "mod.py").write_text("a\n")
    _coverage_db(tmp_path / "coverage", [(1, str(slot / "mod.py"), [1])], arcs="1")

    lines, found = impact._coverage_lines(slot, tmp_path / "coverage", {"mod.py"})

    assert found and lines == {}, "branch data keeps the whole-file rule rather than a guessed line set"


@pytest.mark.pure
def test_an_unknown_coverage_schema_is_not_decoded(tmp_path):
    slot = tmp_path / "slot"
    slot.mkdir()
    (slot / "mod.py").write_text("a\n")
    _coverage_db(tmp_path / "coverage", [(1, str(slot / "mod.py"), [1])], schema=8)

    lines, found = impact._coverage_lines(slot, tmp_path / "coverage", {"mod.py"})

    assert found and lines == {}, "a schema this reader predates keeps the whole-file rule"


def unified(*lines: str) -> str:
    """A unified diff from its lines, headers included, each written with its diff prefix."""
    return "".join(f"{line}\n" for line in lines)


EXECUTED = [[3, 5]]


@pytest.mark.pure
def test_a_change_to_an_executed_line_is_affected():
    diff = unified("@@ -4 +4 @@", "-old", "+new")
    assert impact.affected_lines(diff, EXECUTED) == [[4, 4]]


@pytest.mark.pure
def test_a_change_to_only_unexecuted_lines_is_not_affected():
    diff = unified("@@ -8 +8 @@", "-old", "+new")
    assert impact.affected_lines(diff, EXECUTED) == []


@pytest.mark.pure
def test_deleting_an_executed_line_is_affected_and_maps_to_its_neighbours():
    diff = unified("@@ -4 +3,0 @@", "-old")
    assert impact.affected_lines(diff, EXECUTED) == [[3, 4]]


@pytest.mark.pure
def test_deleting_only_unexecuted_lines_is_not_affected():
    diff = unified("@@ -8 +7,0 @@", "-old")
    assert impact.affected_lines(diff, EXECUTED) == []


@pytest.mark.pure
def test_an_insertion_between_executed_lines_is_affected():
    diff = unified("@@ -5,0 +6 @@", "+new")
    assert impact.affected_lines(diff, [[3, 3], [7, 7]]) == [[6, 6]]


@pytest.mark.pure
def test_an_insertion_before_the_first_or_after_the_last_executed_line_is_affected():
    assert impact.affected_lines(unified("@@ -0,0 +1 @@", "+new"), EXECUTED) == [[1, 1]]
    assert impact.affected_lines(unified("@@ -9,0 +10 @@", "+new"), EXECUTED) == [[10, 10]]


@pytest.mark.pure
def test_a_new_file_that_no_longer_parses_maps_every_line():
    diff = unified("@@ -4 +4 @@", "-old", "+new")
    assert impact.affected_lines(diff, EXECUTED, parses=False) is None


@pytest.mark.pure
def test_no_line_set_maps_every_line():
    diff = unified("@@ -4 +4 @@", "-old", "+new")
    assert impact.affected_lines(diff, None) is None


@pytest.mark.pure
def test_a_diff_that_does_not_parse_maps_every_line():
    diff = unified("@@ -4,2 +4 @@", "-old")  # the header promises two old lines, the body has one
    assert impact.affected_lines(diff, EXECUTED) is None


@pytest.mark.pure
def test_an_empty_diff_touches_nothing():
    assert impact.affected_lines("", EXECUTED) == []


@pytest.mark.pure
def test_context_lines_keep_the_line_numbers_right():
    diff = unified("@@ -3,3 +3,3 @@", " three", "-four", "+FOUR", " five")
    assert impact.affected_lines(diff, [[4, 4]]) == [[4, 4]]
    assert impact.affected_lines(diff, [[3, 3]]) == []


def test_the_union_spans_kept_records_even_when_one_no_longer_holds(repo):
    # stale() judges each record against its own inputs; the union feeding it spans every kept
    # record, so a line only the older run reached is still judged (over-selection, never a skip).
    store = impact.Store(repo, {})
    was = impact.state({"a.py": "100644:1"})
    now = impact.state({"a.py": "100644:2"})
    store.add("unit", "cmd", {"a.py": was["a.py"]}, 0.1, was, lines={"a.py": [[1, 2]]})
    store.add("unit", "cmd", {"a.py": now["a.py"]}, 0.1, now, lines={"a.py": [[5, 6]]})

    records = store.records("unit", "cmd")
    assert impact._line_union(records) == {"a.py": [[1, 2], [5, 6]]}


SOURCE = "\n".join(f"{word} = {number}" for number, word in enumerate(
    ["one", "two", "three", "four", "five", "six", "seven", "eight", "nine"], 1)) + "\n"


def commit_all(root, message: str) -> None:
    subprocess.run(["git", "-C", str(root), "add", "-A"], check=True, capture_output=True)
    subprocess.run(["git", "-C", str(root), "-c", "user.name=t", "-c", "user.email=t@t",
                    "commit", "-q", "-m", message], check=True, capture_output=True)


def committed(root, name: str, text: str) -> str:
    """Write and commit a file, returning its blob id: both versions stay in the object store."""
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    # A same-size edit backdated by Repo.write_text can match the index stat, so `git add` stages
    # nothing and the commit exits 1 (reproduced 6/10 without this, 0/10 with it): touch breaks the tie.
    path.touch()
    commit_all(root, name)
    return impact.blobs(root)[name]


def recorded(inputs: dict[str, str], lines: dict[str, list[list[int]]] | None = None) -> dict:
    record = {"inputs": inputs, "seconds": 0.1}
    if lines is not None:
        record["lines"] = lines
    return record


def test_a_change_to_an_executed_line_stales(repo):
    old = committed(repo, "mod.py", SOURCE)
    store = impact.Store(repo, {})
    record = recorded({"mod.py": old}, {"mod.py": [[5, 5]]})
    committed(repo, "mod.py", SOURCE.replace("five = 5", "five = 50"))
    assert impact.stale([record], impact.state(impact.blobs(repo)), store) == ["mod.py"]


def test_a_change_to_only_unexecuted_lines_holds(repo):
    old = committed(repo, "mod.py", SOURCE)
    store = impact.Store(repo, {})
    record = recorded({"mod.py": old}, {"mod.py": [[5, 5]]})
    committed(repo, "mod.py", SOURCE.replace("nine = 9", "nine = 90"))
    assert impact.stale([record], impact.state(impact.blobs(repo)), store) is None


def test_a_record_without_a_line_map_is_whole_file(repo):
    old = committed(repo, "mod.py", SOURCE)
    store = impact.Store(repo, {})
    record = recorded({"mod.py": old})
    committed(repo, "mod.py", SOURCE.replace("nine = 9", "nine = 90"))
    assert impact.stale([record], impact.state(impact.blobs(repo)), store) == ["mod.py"]


def test_a_data_file_keeps_the_whole_file_rule_even_with_a_line_map(repo):
    old = committed(repo, "rows.txt", "a\nb\n")
    store = impact.Store(repo, {})
    record = recorded({"rows.txt": old}, {"rows.txt": [[1, 1]]})
    committed(repo, "rows.txt", "a\nB\n")  # only line 2 changed, and the unit executed line 1
    assert impact.stale([record], impact.state(impact.blobs(repo)), store) == ["rows.txt"]


def test_a_listing_input_is_still_judged_whole_file(repo):
    committed(repo, "pkg/a.py", "a = 1\n")
    store = impact.Store(repo, {})
    was = impact.state(impact.blobs(repo))
    record = recorded({"pkg/": was["pkg/"], ":names": was[":names"]}, {"pkg/a.py": [[1, 1]]})
    committed(repo, "pkg/b.py", "b = 1\n")
    assert impact.changed(record, impact.state(impact.blobs(repo)), store, {}) == [":names", "pkg/"]


def test_a_new_file_stales_through_the_name_list(repo):
    store = impact.Store(repo, {})
    was = impact.state(impact.blobs(repo))
    record = recorded({":names": was[":names"]})
    committed(repo, "new.py", "x = 1\n")
    assert impact.stale([record], impact.state(impact.blobs(repo)), store) == [":names"]


def test_a_deleted_file_stales(repo):
    old = committed(repo, "mod.py", SOURCE)
    store = impact.Store(repo, {})
    record = recorded({"mod.py": old}, {"mod.py": [[5, 5]]})
    (repo / "mod.py").unlink()
    commit_all(repo, "remove mod.py")
    assert impact.stale([record], impact.state(impact.blobs(repo)), store) == ["mod.py (removed)"]


def test_a_file_that_no_longer_parses_stales_on_any_change(repo):
    old = committed(repo, "mod.py", SOURCE)
    store = impact.Store(repo, {})
    record = recorded({"mod.py": old}, {"mod.py": [[5, 5]]})
    # Line 9 is unexecuted, so a compiling edit would hold; a syntax error maps every line.
    committed(repo, "mod.py", SOURCE.replace("nine = 9", "nine = ("))
    assert impact.stale([record], impact.state(impact.blobs(repo)), store) == ["mod.py"]


def test_each_blob_and_diff_is_fetched_once_per_store_however_often_it_is_judged(repo, monkeypatch):
    old = committed(repo, "mod.py", SOURCE)
    store = impact.Store(repo, {})
    record = recorded({"mod.py": old}, {"mod.py": [[5, 5]]})
    committed(repo, "mod.py", SOURCE.replace("nine = 9", "nine = 90"))
    now = impact.state(impact.blobs(repo))

    real_run = subprocess.run
    fetches: list = []

    def counting(argv, *args, **kwargs):
        if isinstance(argv, (list, tuple)) and argv[:1] == ["git"] and ("cat-file" in argv or "--unified=0" in argv):
            fetches.append(argv)
        return real_run(argv, *args, **kwargs)

    monkeypatch.setattr(impact.subprocess, "run", counting)
    assert impact.changed(record, now, store, {"mod.py": [[5, 5]]}) == []
    assert impact.changed(record, now, store, {"mod.py": [[5, 5]]}) == []
    assert impact.stale([record], now, store) is None
    assert len(fetches) == 3, "two blobs and one diff, however often the same change is judged on this Store"
    # The same blobs judged against different executed lines are a different question: a fresh
    # verdict from the cached fetches, never the earlier unit's answer, and still no new fetch.
    assert impact.changed(record, now, store, {"mod.py": [[9, 9]]}) == ["mod.py"]
    assert len(fetches) == 3
    # The cache lives on the Store (one stale_units call): a new Store fetches again.
    assert impact.changed(record, now, impact.Store(repo, {}), {"mod.py": [[5, 5]]}) == []
    assert len(fetches) == 6


def test_stale_units_agrees_with_stale_held_and_run_selection_on_an_unexecuted_only_change(repo, capsys):
    committed(repo, "hub.py", SOURCE)
    (repo / "checks/u1.py").write_text("value = 1\n")
    (repo / "test-impact.toml").write_text('[[unit]]\nfiles = ["checks/*.py"]\nrun = "true {file}"\n')
    commit_all(repo, "parity fixture")
    store = impact.Store(repo, {})
    unit = "checks/u1.py"
    config = impact.tomllib.loads((repo / "test-impact.toml").read_text())
    command = impact.units(config, impact.listed(repo))[unit]
    before = impact.state(impact.blobs(repo))
    store.add(unit, command, {unit: before[unit], "hub.py": before["hub.py"]}, 0.1, before,
              lines={"hub.py": [[5, 5]], unit: [[1, 1]]})
    committed(repo, "hub.py", SOURCE.replace("nine = 9", "nine = 90"))

    records = store.records(unit, command)
    now = impact.state(impact.blobs(repo))
    assert impact.stale(records, now, store) is None
    assert impact.held(records, now, store) is not None
    # The push gate's call shape (`lambda sha: impact.stale_units(root, sha)` in push_gate.main).
    assert impact.stale_units(repo) == {}
    assert impact.stale_units(repo, "HEAD") == {}
    assert impact.main(["stale"]) == 0 and capsys.readouterr().out == ""
    # tests/run.sh --fast delegates its selection to this same `impact.py run` pending() path.
    assert impact.main(["run"]) == 0 and "1 unchanged" in capsys.readouterr().out

    committed(repo, "hub.py", SOURCE.replace("five = 5", "five = 50"))
    now = impact.state(impact.blobs(repo))
    assert impact.stale(records, now, store) == ["hub.py"]
    assert impact.held(records, now, store) is None
    assert impact.stale_units(repo, "HEAD") == {unit: ["hub.py"]}
    assert impact.main(["stale"]) == 0 and capsys.readouterr().out == "stale by input:\n  hub.py: 1 unit\n"


def test_a_radius_baseline_that_holds_by_the_line_rule_is_not_missing_evidence(repo):
    committed(repo, "hub.py", SOURCE)
    store = impact.Store(repo, {})
    store.add("unit", "cmd", {"hub.py": impact.state(impact.blobs(repo))["hub.py"]}, 0.1,
              impact.state(impact.blobs(repo)), lines={"hub.py": [[5, 5]]})
    committed(repo, "hub.py", SOURCE.replace("nine = 9", "nine = 90"))
    base = impact.state(impact.blobs(repo))
    committed(repo, "hub.py", SOURCE.replace("nine = 9", "nine = 900"))
    now = impact.state(impact.blobs(repo))

    affected, missing = impact.changed_units(((store, base), (store, now)), {"unit": "cmd"}, {"unit": "cmd"})

    assert (affected, missing) == ({}, set())
