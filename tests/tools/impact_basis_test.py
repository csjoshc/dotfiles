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
from impact_support import impact, pytest, repo  # noqa: E402

pytestmark = pytest.mark.slow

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


def test_shadow_matches_live_on_a_quiet_store_and_logs_no_divergence(repo, tmp_path, monkeypatch):
    branch_a(repo)
    monkeypatch.setenv("TEST_IMPACT_PINNED_BASIS", "shadow")
    gate = push_gate.PinnedGate(repo, "shadow", lambda key: (key,))

    assert gate.stale_of(None) == impact.stale_units(repo)
    assert gate.counts_of(None, None) == impact.reader_counts(repo)
    basis = gate.basis_for(None)
    assert not (basis.store_dir / "basis-divergences.log").exists()


def test_shadow_logs_a_divergence_only_when_a_publication_lands_mid_evaluation(repo, monkeypatch):
    branch_a(repo)
    gate = push_gate.PinnedGate(repo, "shadow", lambda key: (key,))
    assert gate.stale_of(None) == {SUM: []}
    basis = gate.basis_for(None)

    branch_b(repo)

    # The shadow decision stays live; the divergence is logged against the pinned basis.
    assert gate.stale_of(None) == {}
    lines = (basis.store_dir / "basis-divergences.log").read_text().splitlines()
    entries = [json.loads(line) for line in lines]
    [entry] = [item for item in entries if item["leg"] == "stale"]
    assert entry["basis"] == basis.digest
    assert set(entry["changed_units"]) == {GREET, SUM}
    assert entry["pinned"] == [SUM] and entry["live"] == []


def test_shadow_counts_a_corrupt_at_capture_record_in_its_log(repo):
    branch_a(repo)
    record_path(repo, COUNT).write_text("not json\n")
    gate = push_gate.PinnedGate(repo, "shadow", lambda key: (key,))

    # Today's per-leg semantics stay: corrupt reads as cold to the live decision.
    assert COUNT in gate.stale_of(None)
    basis = gate.basis_for(None)
    text = (basis.store_dir / "basis-divergences.log").read_text()
    assert COUNT in text and "corrupt" in text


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
