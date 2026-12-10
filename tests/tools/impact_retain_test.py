"""impact retain: count-and-order bounded expiry in a scratch store, dry-run by default."""

# ruff: noqa: F401, F811 - fixtures are imported for pytest to discover, and a test may shadow one

import fcntl
import json
import os
import subprocess
import sys
import time

from impact_support import impact, pytest, repo, slot_dir

pytestmark = pytest.mark.slow


def store_for(root):
    config = impact.tomllib.loads((root / "test-impact.toml").read_text())
    return impact.Store(root, config)


def make_records(store, filename, count, prefix):
    """One record file with `count` records, newest first, each referencing its own name list."""
    names_dir = store.kept / "names"
    names_dir.mkdir(parents=True, exist_ok=True)
    records = []
    for index in range(count):
        (names_dir / f"{prefix}{index}").write_text(f"{prefix}{index}\n")
        records.append({"inputs": {}, "seconds": 0.1, "names": f"{prefix}{index}"})
    records_dir = store.kept / "records"
    records_dir.mkdir(parents=True, exist_ok=True)
    (records_dir / filename).write_text(json.dumps(records))
    return records


def dead_pid() -> int:
    done = subprocess.Popen([sys.executable, "-c", "pass"])
    done.wait()
    return done.pid


def make_slot(root, number, pid, hold=False):
    slots = slot_dir(root)
    slots.mkdir(parents=True, exist_ok=True)
    clone = slots / str(number)
    clone.mkdir(parents=True, exist_ok=True)
    (clone / "clone.txt").write_text(f"slot {number}\n")
    lock = slots / f"{number}.lock"
    lock.write_text(f"{pid}\n")
    handle = None
    if hold:
        handle = lock.open("a+")
        fcntl.flock(handle, fcntl.LOCK_EX)
    return clone, lock, handle


def store_bytes(store):
    """Every byte under the kept store and the slot clones, lock files included."""
    found = {}
    roots = [store.kept, store.dir / "slots"]
    seen = set()
    for base in roots:
        if base in seen or not base.is_dir():
            continue
        seen.add(base)
        for path in sorted(base.rglob("*")):  # scan-ok: this scratch store is snapshotted whole to prove dry-run writes nothing
            if path.is_file():
                found[path.relative_to(store.dir).as_posix()] = path.read_bytes()
    return found


def kept_bytes(store):
    """Records and name lists only (no lock files), as an archive round trip preserves them."""
    found = {}
    for folder in ("records", "names"):
        directory = store.kept / folder
        if directory.is_dir():
            for path in sorted(directory.iterdir()):  # scan-ok: the kept records and names this test seeded, compared whole
                if path.is_file() and path.suffix != ".lock":
                    found[f"{folder}/{path.name}"] = path.read_bytes()
    return found


def test_retain_dry_run_reports_and_changes_nothing(repo, capsys):
    store = store_for(repo)
    make_records(store, "alpha.json", impact.KEPT + 2, "list-")
    clone, _lock, _handle = make_slot(repo, 3, dead_pid())
    assert clone.is_dir()
    before = store_bytes(store)
    assert impact.main(["retain"]) == 0
    out = capsys.readouterr().out
    assert "would drop" in out, out
    assert "alpha.json" in out and "list-8" in out and "list-9" in out, out
    assert str(clone) in out, out
    assert store_bytes(store) == before, "a dry run changes no bytes"


def test_retain_expires_only_dead_unheld_slots(repo, tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    store = store_for(repo)
    make_records(store, "alpha.json", 1, "list-")
    dead_clone, _dead_lock, _dead_handle = make_slot(repo, 3, dead_pid())
    held_clone, _held_lock, held_handle = make_slot(repo, 4, os.getpid(), hold=True)
    live_clone, _live_lock, _live_handle = make_slot(repo, 5, os.getpid())
    try:
        assert impact.main(["retain", "--apply"]) == 0
    finally:
        if held_handle is not None:
            held_handle.close()
    assert not dead_clone.exists(), "the dead unheld slot expires"
    assert held_clone.is_dir(), "a held slot never expires"
    assert live_clone.is_dir(), "an unheld slot whose recorded holder pid is alive stays"


def test_retain_expires_only_unreferenced_names(repo, tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    store = store_for(repo)
    make_records(store, "alpha.json", 2, "keep-")
    (store.kept / "names" / "orphan").write_text("orphan\n")
    assert impact.main(["retain", "--apply"]) == 0
    assert (store.kept / "names" / "keep-0").is_file()
    assert (store.kept / "names" / "keep-1").is_file()
    assert not (store.kept / "names" / "orphan").exists()


def test_retain_archives_first_and_round_trips(repo, tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    store = store_for(repo)
    make_records(store, "alpha.json", impact.KEPT + 2, "list-")
    before = kept_bytes(store)
    assert impact.main(["retain", "--apply"]) == 0
    trimmed = json.loads((store.kept / "records" / "alpha.json").read_text())
    assert len(trimmed) == impact.KEPT, "apply dropped the records past the kept count"
    store_for(repo).restore()
    assert kept_bytes(store) == before, "the archive retain took first restores records and names whole"


def test_retain_never_expires_by_age(repo, tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    store = store_for(repo)
    records = make_records(store, "alpha.json", impact.KEPT, "list-")
    records[-1]["seconds"] = 9999.0
    records[-1]["started"] = 0
    (store.kept / "records" / "alpha.json").write_text(json.dumps(records))
    old = time.time() - 10 * 365 * 86400
    for path in [store.kept / "records" / "alpha.json", *(store.kept / "names").iterdir()]:  # scan-ok: this test's own seeded files, aged whole
        os.utime(path, (old, old))
    assert impact.main(["retain", "--apply"]) == 0
    kept = json.loads((store.kept / "records" / "alpha.json").read_text())
    assert len(kept) == impact.KEPT, "records inside the kept count never expire by age"
    for index in range(impact.KEPT):
        assert (store.kept / "names" / f"list-{index}").is_file()
