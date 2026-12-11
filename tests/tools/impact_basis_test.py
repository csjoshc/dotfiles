"""A pinned evidence basis: one evaluation judges the records it captured, however the store moves.

Branch B publishing wider and narrower records while branch A's evaluation is paused must leave
A's pinned verdict byte-identical; a fresh evaluation may differ. Corruption after capture is
invisible to the pin, and corruption at capture is named, never silently re-read.
"""

# ruff: noqa: F401, F811 - fixtures are imported for pytest to discover, and a test may shadow one

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "lib" / "tools"))
import push_gate  # noqa: E402  # link-ok: base package owns the repository tooling
from impact_support import git, impact, pytest, repo  # noqa: E402

pytestmark = pytest.mark.slow

ROOT = Path(__file__).resolve().parents[2]

GREET = "checks/greet.check"
SUM = "checks/sum.check"
COUNT = "checks/count.check"
TOLD = "checks/told.check"
NAMES_UNIT = "names"
HUB = "src/hub.py"


def publish(root, reads: dict[str, list[str]]) -> None:
    """Record a pass for each unit reading exactly `reads[name]` at its current hashes."""
    config = impact.tomllib.loads(impact.settings(root))
    all_units = impact.units(config, sorted(impact.blobs(root)))
    store = impact.Store(root, config)
    now = impact.state(impact.blobs(root))
    for name, paths in reads.items():
        store.add(name, all_units[name], {path: now[path] for path in paths}, 0.1, now)


def record_path(root, name: str):
    config = impact.tomllib.loads(impact.settings(root))
    all_units = impact.units(config, sorted(impact.blobs(root)))
    return impact.Store(root, config).path(name, all_units[name])


def branch_a(root) -> None:
    """A's records: greet and count read the hub, sum has never run, the rest are fresh."""
    (root / HUB).write_text("hub = 1\n")
    publish(root, {
        GREET: [GREET, "src/greet.sh", HUB],
        COUNT: [COUNT, "data/one.txt", HUB],
        TOLD: [TOLD, "src/greet.sh"],
        NAMES_UNIT: [impact.NAMES],
    })


def branch_b(root) -> None:
    """B's records: greet narrows off the hub and sum runs for the first time, reading it."""
    publish(root, {
        GREET: [GREET, "src/greet.sh"],
        SUM: [SUM, "src/sum.sh", HUB],
    })


def verdicts(root, basis=None):
    return (impact.stale_units(root, basis=basis), impact.reader_counts(root, basis=basis))


def test_b_publishing_wider_and_narrower_leaves_the_pinned_verdict_byte_identical(repo):
    branch_a(repo)
    basis = impact.capture_basis(repo)
    before = verdicts(repo, basis)
    assert before[0] == {SUM: []}
    assert before[1][HUB] == [COUNT, GREET]

    branch_b(repo)

    after = verdicts(repo, basis)
    assert json.dumps(after, sort_keys=True) == json.dumps(before, sort_keys=True)
    # A fresh evaluation sees B: greet narrowed away, sum now reads the hub and is fresh.
    live = verdicts(repo)
    assert live[0] == {}
    assert live[1][HUB] == [COUNT, SUM]


def test_corrupt_and_deleted_records_after_capture_cannot_move_the_pinned_verdict(repo):
    branch_a(repo)
    basis = impact.capture_basis(repo)
    before = verdicts(repo, basis)

    record_path(repo, GREET).unlink()
    record_path(repo, COUNT).write_text("not json\n")

    assert verdicts(repo, basis) == before
    # Live, both files vanish as evidence: greet and count go cold and leave the hub count.
    live = verdicts(repo)
    assert set(live[0]) == {COUNT, GREET, SUM}
    assert live[1][HUB] == []


def test_a_corrupt_record_at_capture_is_named_corrupt_not_cold(repo):
    branch_a(repo)
    record_path(repo, COUNT).write_text("not json\n")

    basis = impact.capture_basis(repo)

    assert basis.unit_status(COUNT) == "corrupt"
    assert basis.corrupt_units() == [COUNT]
    assert COUNT not in basis.cold_units()
    assert SUM in basis.cold_units()
    described = basis.describe()
    assert basis.digest[:12] in described and COUNT in described and SUM in described


def test_default_gate_verdicts_are_pinned_against_a_mid_evaluation_publication(repo, monkeypatch):
    branch_a(repo)
    monkeypatch.delenv("TEST_IMPACT_PINNED_BASIS", raising=False)
    assert push_gate.pinned_mode() == "on"
    gate = push_gate.PinnedGate(repo, push_gate.pinned_mode(), lambda key: (key,))

    before_stale = gate.stale_of(None)
    before_counts = gate.counts_of(None, None)
    assert before_stale == {SUM: []}
    assert before_counts[HUB] == [COUNT, GREET]

    branch_b(repo)

    # The default evaluation still judges the basis it captured; a fresh live read sees B.
    assert gate.stale_of(None) == before_stale
    assert gate.counts_of(None, None)[HUB] == [COUNT, GREET]
    assert impact.stale_units(repo) == {}
    assert impact.reader_counts(repo)[HUB] == [COUNT, SUM]


def test_explicit_off_is_the_live_escape_hatch_and_unknown_values_pin(repo, monkeypatch):
    branch_a(repo)
    monkeypatch.setenv("TEST_IMPACT_PINNED_BASIS", "off")
    assert push_gate.pinned_mode() == "off"
    gate = push_gate.PinnedGate(repo, push_gate.pinned_mode(), lambda key: (key,))
    assert gate.basis_for(None) is None
    assert gate.stale_of(None) == {SUM: []}

    branch_b(repo)
    assert gate.stale_of(None) == {}  # the explicit opt-out reads live, as before the flip

    # No shadow mode remains to construct, and a leftover value pins rather than falling back live.
    monkeypatch.setenv("TEST_IMPACT_PINNED_BASIS", "shadow")
    assert push_gate.pinned_mode() == "on"
    with pytest.raises(ValueError, match="pinned-basis mode"):
        push_gate.PinnedGate(repo, "shadow", lambda key: (key,))


def test_corrupt_at_capture_refuses_the_hub_counts_but_stale_stays_fail_closed(repo):
    branch_a(repo)
    record_path(repo, COUNT).write_text("not json\n")
    basis = impact.capture_basis(repo)

    # Stale and work keep today's fail-closed meaning: corrupt reads as no usable record.
    assert COUNT in impact.stale_units(repo, basis=basis)
    report = impact.work_report(repo, basis=basis)
    assert report is not None and report["stale"] >= 1

    # The hub counts refuse by name instead of silently skipping the corrupt unit.
    for counts in (impact.reader_counts, impact.dir_reader_counts):
        with pytest.raises(ValueError, match="record for unit checks/count.check is unreadable; rerun it"):
            counts(repo, basis=basis)
    gate = push_gate.PinnedGate(repo, "on", lambda key: (key,))
    with pytest.raises(ValueError, match="record for unit checks/count.check is unreadable; rerun it"):
        gate.counts_of(None, None)

    # Live counts keep today's skip: the corrupt unit is simply absent, and nothing raises.
    assert COUNT not in impact.reader_counts(repo)[HUB]


def test_the_pinned_store_serves_captured_records_and_name_lists(repo):
    branch_a(repo)
    basis = impact.capture_basis(repo)
    record_path(repo, GREET).unlink()
    branch_b(repo)

    store = basis.store_for(None)
    assert store is not None
    config = impact.tomllib.loads(impact.settings(repo))
    all_units = impact.units(config, sorted(impact.blobs(repo)))
    records = store.records(GREET, all_units[GREET])
    assert records[0]["inputs"].keys() >= {HUB}
    # The names snapshot is the captured list, not whatever the store holds now.
    assert store.snapshot(records[0]) is not None
    assert HUB in (store.snapshot(records[0]) or [])


def test_corrupt_record_only_in_the_other_trees_unit_set_does_not_refuse_this_trees_counts(repo):
    branch_a(repo)
    base = impact.git(repo, "rev-parse", "HEAD").strip()
    record_path(repo, COUNT).write_text("not json\n")
    # The candidate drops count.check, so its unit set never addresses the corrupt record.
    (repo / COUNT).unlink()
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "drop count")
    candidate = impact.git(repo, "rev-parse", "HEAD").strip()
    basis = impact.capture_basis(repo, (candidate, base))

    assert basis.corrupt_units(candidate) == []
    assert basis.corrupt_units(base) == [COUNT]
    # The whole-basis disclosure still names the corrupt unit; only the refusal is per-tree.
    assert COUNT in basis.describe()

    counts = impact.reader_counts(repo, candidate, basis)
    assert counts is not None and COUNT not in counts
    assert impact.dir_reader_counts(repo, candidate, basis) is not None
    for judge in (impact.reader_counts, impact.dir_reader_counts):
        with pytest.raises(ValueError, match="record for unit checks/count.check is unreadable; rerun it"):
            judge(repo, base, basis)


def test_basis_has_no_dead_pin_fields_and_describe_stays_honest(repo):
    branch_a(repo)
    record_path(repo, COUNT).write_text("not json\n")
    basis = impact.capture_basis(repo)

    assert not hasattr(basis, "segments")
    assert not hasattr(basis, "store_dir")
    assert not hasattr(impact.Basis, "size_bytes")
    # The capture types carry exactly the fields gate code consumes; a dead
    # field added back fails here, on the objects, not on source text.
    assert impact._UnitBasis._fields == ("path", "digest", "status", "records")
    assert impact._TreeBasis._fields == ("tree", "config_digest", "traced", "store",
                                         "units", "names_lists", "names_digests")
    described = basis.describe()
    assert basis.digest[:12] in described and COUNT in described and SUM in described
    assert "segments" not in described


def test_a_publication_between_tree_captures_cannot_tear_identical_trees(repo, monkeypatch):
    """Identical candidate/base trees judged from one capture cannot disagree over a mid-capture publication.

    The narrower record is published after the candidate capture and before the base
    capture starts - the interleaving that used to refuse an unchanged hub file.
    """
    branch_a(repo)
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "a")
    git(repo, "commit", "-q", "--allow-empty", "-m", "b")
    base = impact.git(repo, "rev-parse", "HEAD~1").strip()
    candidate = impact.git(repo, "rev-parse", "HEAD").strip()
    assert impact.git(repo, "rev-parse", f"{candidate}^{{tree}}").strip() == \
        impact.git(repo, "rev-parse", f"{base}^{{tree}}").strip()

    published: list[bool] = []
    real_settings = impact.settings

    def publishing_settings(root, tree=None):
        if tree == base and not published:
            published.append(True)
            branch_b(repo)
        return real_settings(root, tree)

    monkeypatch.setattr(impact, "settings", publishing_settings)
    basis = impact.capture_basis(repo, (candidate, base))
    assert published, "the interleaving was not exercised"

    for tree in (candidate, base):
        counts = impact.reader_counts(repo, tree, basis)
        assert counts is not None and counts[HUB] == [COUNT, GREET]

    # Captured once: both trees hold the very same frozen unit capture.
    cand_units = basis.captures[candidate].units
    base_units = basis.captures[base].units
    shared = set(cand_units) & set(base_units)
    assert shared
    for pair in shared:
        assert cand_units[pair] is base_units[pair]

    # A caller mutating what a pinned store served cannot reach the other tree's pin.
    config = impact.tomllib.loads(impact.settings(repo))
    all_units = impact.units(config, sorted(impact.blobs(repo)))
    served = basis.store_for(candidate).records(GREET, all_units[GREET])
    served[0]["inputs"].clear()
    again = basis.store_for(base).records(GREET, all_units[GREET])
    assert HUB in again[0]["inputs"]


def test_caller_env_drops_the_test_impact_session_overrides():
    entries = {line.split()[0] for line in (ROOT / "lib/caller_env.txt").read_text().splitlines()
               if line.strip() and not line.startswith("#")}
    assert {"TEST_IMPACT_PINNED_BASIS", "TEST_IMPACT_JOBS", "TEST_IMPACT_MAX_PROCESSES"} <= entries
