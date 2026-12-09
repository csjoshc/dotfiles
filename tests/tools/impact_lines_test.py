"""A record's executed line ranges: additive to `inputs`, merged, and unioned across the records that hold."""
# ruff: noqa: F401, F811 - the repo fixture is imported for pytest to discover

import json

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
    assert store.executed_lines(records, now) == {"a.py": [[1, 2]], "data.txt": None}
    assert store.executed_lines([records[-1]], now) == {"data.txt": None}


def test_the_union_spans_every_kept_record_that_holds(repo):
    store = impact.Store(repo, {})
    now = impact.state({"a.py": "100644:1"})
    store.add("unit", "cmd", {"a.py": now["a.py"]}, 0.1, now, lines={"a.py": [[1, 2]]})
    store.add("unit", "cmd", {"a.py": now["a.py"]}, 0.1, now, lines={"a.py": [[2, 3], [8, 9]]})

    records = store.records("unit", "cmd")
    assert len(records) == 2
    assert store.executed_lines(records, now) == {"a.py": [[1, 3], [8, 9]]}


def test_a_record_that_no_longer_holds_is_left_out_of_the_union(repo):
    store = impact.Store(repo, {})
    was = impact.state({"a.py": "100644:1"})
    now = impact.state({"a.py": "100644:2"})
    store.add("unit", "cmd", {"a.py": was["a.py"]}, 0.1, was, lines={"a.py": [[1, 2]]})
    store.add("unit", "cmd", {"a.py": now["a.py"]}, 0.1, now, lines={"a.py": [[5, 6]]})

    records = store.records("unit", "cmd")
    assert store.executed_lines(records, now) == {"a.py": [[5, 6]]}
