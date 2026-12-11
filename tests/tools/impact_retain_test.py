"""impact retain: count-and-order bounded expiry in a scratch store, dry-run by default."""

# ruff: noqa: F401, F811 - fixtures are imported for pytest to discover, and a test may shadow one

import fcntl
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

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


def addressed_name(store) -> str:
    """The record filename the fixture repo's `names` unit addresses."""
    return store.path("names", "git ls-files >/dev/null").name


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
    # red-first: exempt preservation pin; only the seeded record path changed to the addressed one
    store = store_for(repo)
    filename = addressed_name(store)
    make_records(store, filename, impact.KEPT + 2, "list-")
    clone, _lock, _handle = make_slot(repo, 3, dead_pid())
    assert clone.is_dir()
    before = store_bytes(store)
    assert impact.main(["retain"]) == 0
    out = capsys.readouterr().out
    assert "would drop" in out, out
    assert filename in out and "list-8" in out and "list-9" in out, out
    assert str(clone) in out, out
    assert store_bytes(store) == before, "a dry run changes no bytes"


def test_retain_expires_only_dead_unheld_slots(repo, tmp_path, monkeypatch):
    # red-first: exempt preservation pin; only the seeded record path changed to the addressed one
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    store = store_for(repo)
    make_records(store, addressed_name(store), 1, "list-")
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
    # red-first: exempt preservation pin; only the seeded record path changed to the addressed one
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    store = store_for(repo)
    make_records(store, addressed_name(store), 2, "keep-")
    (store.kept / "names" / "orphan").write_text("orphan\n")
    assert impact.main(["retain", "--apply"]) == 0
    assert (store.kept / "names" / "keep-0").is_file()
    assert (store.kept / "names" / "keep-1").is_file()
    assert not (store.kept / "names" / "orphan").exists()


def test_retain_archives_first_and_round_trips(repo, tmp_path, monkeypatch):
    # red-first: exempt preservation pin; only the seeded record path changed to the addressed one
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    store = store_for(repo)
    filename = addressed_name(store)
    make_records(store, filename, impact.KEPT + 2, "list-")
    before = kept_bytes(store)
    assert impact.main(["retain", "--apply"]) == 0
    trimmed = json.loads((store.kept / "records" / filename).read_text())
    assert len(trimmed) == impact.KEPT, "apply dropped the records past the kept count"
    store_for(repo).restore()
    assert kept_bytes(store) == before, "the archive retain took first restores records and names whole"


def test_retain_never_expires_by_age(repo, tmp_path, monkeypatch):
    # red-first: exempt preservation pin; only the seeded record path changed to the addressed one
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    store = store_for(repo)
    filename = addressed_name(store)
    records = make_records(store, filename, impact.KEPT, "list-")
    records[-1]["seconds"] = 9999.0
    records[-1]["started"] = 0
    (store.kept / "records" / filename).write_text(json.dumps(records))
    old = time.time() - 10 * 365 * 86400
    for path in [store.kept / "records" / filename, *(store.kept / "names").iterdir()]:  # scan-ok: this test's own seeded files, aged whole
        os.utime(path, (old, old))
    assert impact.main(["retain", "--apply"]) == 0
    kept = json.loads((store.kept / "records" / filename).read_text())
    assert len(kept) == impact.KEPT, "records inside the kept count never expire by age"
    for index in range(impact.KEPT):
        assert (store.kept / "names" / f"list-{index}").is_file()


def make_orphan(store, filename="deadbeefdeadbeefdead.json", prefix="gone-"):
    """An unaddressed record file and its lock file, returned as (record path, lock path)."""
    make_records(store, filename, 1, prefix)
    path = store.kept / "records" / filename
    lock = path.with_suffix(".lock")
    lock.write_bytes(b"lock-bytes\n")
    return path, lock


def make_log(store, cohort_name, stem, body):
    logs = store.dir / "logs"
    logs.mkdir(parents=True, exist_ok=True)
    path = logs / f"{cohort_name}-{stem}.log"
    path.write_bytes(body)
    return path


def test_retain_dry_run_reports_whole_store_orphans(repo, capsys):
    store = store_for(repo)
    make_records(store, addressed_name(store), 1, "keep-")
    orphan_path, orphan_lock = make_orphan(store)
    orphan_bytes = len(orphan_path.read_bytes()) + len(orphan_lock.read_bytes())
    dead = dead_pid()
    clone, _lock, _handle = make_slot(repo, 3, dead)
    cohort = slot_dir(repo)
    litter = cohort / f".tmp-3-{dead}-123"
    litter.mkdir()
    (litter / "partial").write_bytes(b"partial-clone")
    broken = cohort / "broken-1"
    broken.mkdir()
    (broken / "junk").write_bytes(b"junk-data")
    empty_cohort = store.dir / "slots" / "0123456789ab"
    empty_cohort.mkdir(parents=True)
    (empty_cohort / "7.lock").write_bytes(f"{dead}\n".encode())
    empty_bytes = len((empty_cohort / "7.lock").read_bytes())
    orphan_log = make_log(store, empty_cohort.name, orphan_path.stem, b"orphan log body\n")
    kept_log = make_log(store, empty_cohort.name, Path(addressed_name(store)).stem, b"kept log body\n")
    before = store_bytes(store)
    assert impact.main(["retain"]) == 0
    out = capsys.readouterr().out
    assert f"orphan record {orphan_path.name}: would drop (unaddressed, {orphan_bytes} bytes)" in out, out
    assert f"empty cohort {empty_cohort}: would drop (no numeric clone, {empty_bytes} bytes)" in out, out
    assert f"slot litter {litter}: would drop ({len(b'partial-clone')} bytes)" in out, out
    assert f"broken slot dir {broken}: would drop (no numeric clone, {len(b'junk-data')} bytes)" in out, out
    assert f"broken slot dir {clone}" not in out, "a numeric clone is a slot, never a broken entry"
    assert f"log {orphan_log}: would drop (orphan, {len(b'orphan log body\n')} bytes)" in out, out
    assert str(kept_log) not in out, out
    assert store_bytes(store) == before, "a dry run changes no bytes"


def test_retain_apply_drops_whole_store_orphans_but_keeps_held_cohort(repo, tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    toml = repo / "test-impact.toml"
    toml.write_text(toml.read_text()
                    + '[[unit]]\nname = "suite"\nrun = "true"\n'
                    + '[[unit]]\ninside = "suite"\nname = "inner"\nrun = "true"\n')
    store = store_for(repo)
    make_records(store, addressed_name(store), 1, "keep-")
    inner_path = store.path("inner", "true")
    make_records(store, inner_path.name, 1, "inner-")
    orphan_path, orphan_lock = make_orphan(store)
    dead = dead_pid()
    clone, _lock, _handle = make_slot(repo, 3, dead)
    cohort = slot_dir(repo)
    litter = cohort / f".tmp-3-{dead}-123"
    litter.mkdir()
    (litter / "partial").write_bytes(b"partial-clone")
    broken = cohort / "broken-1"
    broken.mkdir()
    (broken / "junk").write_bytes(b"junk-data")
    empty_cohort = store.dir / "slots" / "0123456789ab"
    empty_cohort.mkdir(parents=True)
    (empty_cohort / "7.lock").write_bytes(f"{dead}\n".encode())
    held_cohort = store.dir / "slots" / "fedcba987654"
    held_cohort.mkdir(parents=True)
    held_clone = held_cohort / "0"
    held_clone.mkdir()
    (held_clone / "clone.txt").write_text("held clone\n")
    held_lock = held_cohort / "0.lock"
    held_lock.write_text(f"{os.getpid()}\n")
    held_handle = held_lock.open("a+")
    fcntl.flock(held_handle, fcntl.LOCK_EX)
    orphan_log = make_log(store, empty_cohort.name, orphan_path.stem, b"orphan log body\n")
    held_log = make_log(store, held_cohort.name, "0" * 20, b"held log body\n")
    kept_log = make_log(store, empty_cohort.name, Path(addressed_name(store)).stem, b"kept log body\n")
    try:
        assert impact.main(["retain", "--apply"]) == 0
    finally:
        held_handle.close()
    assert not orphan_path.exists(), "the orphan record file is dropped"
    assert not orphan_lock.exists(), "the orphan record's lock file is dropped with it"
    assert not (store.kept / "names" / "gone-0").exists(), "a name only the orphan referenced is dropped"
    assert (store.kept / "records" / addressed_name(store)).is_file(), "an addressed record is preserved"
    assert (store.kept / "names" / "keep-0").is_file()
    assert inner_path.is_file(), "a record addressed inside a suite unit is preserved"
    assert (store.kept / "names" / "inner-0").is_file()
    assert not clone.exists(), "the dead slot clone still expires"
    assert not litter.exists(), "the .tmp build litter is dropped"
    assert not broken.exists(), "the broken slot dir is dropped"
    assert not empty_cohort.exists(), "the empty cohort is dropped"
    assert not orphan_log.exists(), "the orphan log is dropped"
    assert kept_log.is_file(), "a log whose record still exists is preserved"
    assert held_clone.is_dir(), "a held slot cohort is preserved whole"
    assert held_cohort.is_dir()
    assert held_log.is_file(), "a log in a held cohort is preserved even though its record is gone"


def test_retain_apply_refuses_while_an_orphan_record_lock_is_held(repo, tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    store = store_for(repo)
    make_records(store, addressed_name(store), 1, "keep-")
    orphan_path, orphan_lock = make_orphan(store)
    handle = orphan_lock.open("a+")
    fcntl.flock(handle, fcntl.LOCK_EX)
    try:
        assert impact.main(["retain", "--apply"]) == 2
    finally:
        handle.close()
    assert orphan_path.is_file(), "a held record lock refuses the archive, so nothing is dropped"
    assert (store.kept / "records" / addressed_name(store)).is_file()


def test_retain_apply_cohort_gaining_a_slot_at_delete_survives(repo, tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    store = store_for(repo)
    make_records(store, addressed_name(store), 1, "keep-")
    dead = dead_pid()
    cohort = store.dir / "slots" / "0123456789ab"
    cohort.mkdir(parents=True)
    (cohort / "7.lock").write_bytes(f"{dead}\n".encode())
    real_rmtree = shutil.rmtree
    gained: dict[str, Any] = {}

    def worker_starting_at_delete(path, *args, **kwargs):
        # A run starting in this cohort after retain's scan: run() mkdirs the
        # cohort, then a worker acquires a slot and begins building its clone.
        if "clone" not in gained and cohort.name in str(path):
            cohort.mkdir(parents=True, exist_ok=True)
            number, handle = impact.acquire_slot(cohort)
            clone = cohort / str(number)
            clone.mkdir(parents=True, exist_ok=True)
            (clone / "clone.txt").write_text("started mid-retain\n")
            gained.update(handle=handle, clone=clone)
        return real_rmtree(path, *args, **kwargs)

    monkeypatch.setattr(shutil, "rmtree", worker_starting_at_delete)
    try:
        assert impact.main(["retain", "--apply"]) == 0
    finally:
        if "handle" in gained:
            gained["handle"].close()
    assert "clone" in gained, "the simulated worker never started during the delete"
    assert gained["clone"].is_dir(), "a cohort that gains a slot between scan and delete survives apply"
    assert (gained["clone"] / "clone.txt").read_text() == "started mid-retain\n"


def test_retain_apply_log_not_unlinked_while_cohort_gains_a_holder(repo, tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    store = store_for(repo)
    make_records(store, addressed_name(store), 1, "keep-")
    orphan_path, _orphan_lock = make_orphan(store)
    dead = dead_pid()
    _clone, _lock, _handle = make_slot(repo, 3, dead)
    cohort = slot_dir(repo)
    log = make_log(store, cohort.name, orphan_path.stem, b"orphan log body\n")
    gained: dict[str, Any] = {}
    real_unlink = Path.unlink

    def worker_starting_at_unlink(path, *args, **kwargs):
        # A worker acquiring a slot in the log's cohort at the unlink moment.
        if path == log and "handle" not in gained and "refused" not in gained:
            cohort.mkdir(parents=True, exist_ok=True)
            try:
                _number, handle = impact.acquire_slot(cohort)
            except RuntimeError:
                gained["refused"] = True  # all slots claimed: a loud failure, no silent loss
            else:
                gained["handle"] = handle
        return real_unlink(path, *args, **kwargs)

    monkeypatch.setattr(Path, "unlink", worker_starting_at_unlink)
    try:
        assert impact.main(["retain", "--apply"]) == 0
    finally:
        if "handle" in gained:
            gained["handle"].close()
    assert "handle" in gained or gained.get("refused"), "the simulated worker never tried to start"
    assert not ("handle" in gained and not log.exists()), \
        "an orphan log was unlinked while its cohort gained a holder mid-apply"
    if "handle" in gained:
        assert log.is_file(), "a log whose cohort gained a holder mid-apply survives"


def test_retain_unreadable_record_blocks_name_dropping(repo, tmp_path, monkeypatch):
    # red-first: exempt preservation pin for the unreadable-blocks-names rule, unchanged by design
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    store = store_for(repo)
    broken_path = store.path("names", "git ls-files >/dev/null")
    broken_path.parent.mkdir(parents=True, exist_ok=True)
    broken_path.write_text("not json\n")
    greet_path = store.path("checks/greet.check", "sh checks/greet.check")
    make_records(store, greet_path.name, impact.KEPT + 1, "keep-")
    (store.kept / "names" / "orphan").write_text("orphan\n")
    assert impact.main(["retain", "--apply"]) == 0
    assert (store.kept / "names" / "orphan").is_file(), "an unreadable record blocks name-list dropping"
    assert broken_path.read_text() == "not json\n", "the unreadable record itself stays untouched"
    assert len(json.loads(greet_path.read_text())) == impact.KEPT, "the readable record still trims"
