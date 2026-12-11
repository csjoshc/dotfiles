"""impact.py on a throwaway repo whose tests are plain `sh` files: what reruns after a change, and what does not."""
# ruff: noqa: F401, F811 - fixtures are imported for pytest to discover, and a test may shadow one

import fcntl
from concurrent.futures import ThreadPoolExecutor
from threading import Event

from impact_support import (
    FILES,
    NESTED,
    TOOL,
    Path,
    git,
    impact,
    inside,
    lines_of,
    pytest,
    ran,
    records_of,
    repo,
    seeded,
    seeded_repo,
    slot_dir,
    subprocess,
    sys,
)

pytestmark = pytest.mark.slow


def test_a_half_built_slot_is_discarded_and_rebuilt(repo, capsys):
    # A clone killed between creating .git and finishing left an empty .git behind, and `fresh` then
    # stayed false forever: every sync died in checkout until a human removed the slot by hand.
    slots = slot_dir(repo)
    slot = slots / "0"
    (slot / ".git").mkdir(parents=True)
    litter = slots / ".tmp-0-999-killed"
    litter.mkdir()
    (litter / "partial").write_text("x\n")
    # Another slot's litter may be a concurrent run's live build, never this holder's to remove.
    other = slots / ".tmp-1-999-building"
    other.mkdir()
    (other / "partial").write_text("x\n")
    assert ran(capsys, "run", "checks/greet.check")[:2] == (0, ["pass checks/greet.check"])
    assert not litter.exists(), "the killed clone's litter is cleaned on sight, only for this slot"
    assert (other / "partial").is_file(), "slot 1's in-progress build survives a slot 0 sync"
    assert (slot / ".git" / "HEAD").is_file()
    # A lock left by a crashed holder is stale in the same way, and is discarded with the slot.
    (slot / ".git" / "index.lock").write_text("")
    (slot / ".git" / "HEAD.lock").write_text("")
    assert ran(capsys, "run", "--all", "checks/greet.check")[:2] == (0, ["pass checks/greet.check"])

def test_a_corrupt_index_discards_the_slot_and_retries_the_sync_once(repo, capsys):
    # The healthy-looking slot (HEAD verifies, no lock files) fails in fetch on its garbage index:
    # sync quarantines it and retries from a fresh clone instead of killing the run.
    assert ran(capsys, "run", "checks/greet.check")[:2] == (0, ["pass checks/greet.check"])
    slot = slot_dir(repo) / "0"
    (slot / ".git" / "index").write_bytes(b"garbage-not-an-index")
    assert ran(capsys, "run", "--all", "checks/greet.check")[:2] == (0, ["pass checks/greet.check"])
    assert (slot / ".git" / "index").is_file()

@pytest.mark.pure
def test_a_second_sync_failure_propagates_chained_from_the_first(tmp_path, monkeypatch):
    # The wrapper retries a git failure once from a discarded slot; the second failure propagates,
    # chained from the first so a differently-failing rebuild keeps both commands in the traceback.
    # The seam is _sync_once, the attempt the wrapper retries: patching sync itself cannot tell
    # one attempt from two.
    slot = tmp_path / "0"
    first = subprocess.CalledProcessError(1, ["git", "first-attempt"])
    second = subprocess.CalledProcessError(1, ["git", "second-attempt"])
    failures = [first, second]
    seen = []

    def fail(slot, *_args):
        seen.append(slot.exists())
        slot.mkdir(exist_ok=True)
        raise failures.pop(0)

    monkeypatch.setattr(impact, "_sync_once", fail)
    with pytest.raises(subprocess.CalledProcessError) as caught:
        impact.sync(slot, tmp_path, [], [], {})
    assert caught.value is second
    assert caught.value.__cause__ is first
    assert seen == [False, False], "the slot a failed attempt built is discarded before the retry"

@pytest.mark.pure
def test_a_changed_checkout_aborts_sync_without_a_retry(tmp_path, monkeypatch):
    # SnapshotChanged is no corruption, so the wrapper must not discard-and-retry it: exactly one
    # attempt, and the same exception object propagates. Raised at the _sync_once seam, where the
    # retry decision is made; the existing checkout-changed test patches sync itself and passes either way.
    changed = impact.SnapshotChanged("checkout changed while preparing the test clone")
    attempts = []

    def fail(*args):
        attempts.append(args[0])
        raise changed

    monkeypatch.setattr(impact, "_sync_once", fail)
    with pytest.raises(impact.SnapshotChanged) as caught:
        impact.sync(tmp_path / "0", tmp_path, [], [], {})
    assert caught.value is changed
    assert len(attempts) == 1

def test_a_run_uses_another_slot_when_slot_zero_is_held_elsewhere(repo, capsys):
    # The push gate's catch-up and a manual run in one checkout used to serialise on one run-wide
    # lock; now each worker holds only its slot's lock, so this run allocates around a held zero.
    slots = slot_dir(repo)
    slots.mkdir(parents=True, exist_ok=True)
    with (slots / "0.lock").open("w") as held:
        fcntl.flock(held, fcntl.LOCK_EX)
        assert ran(capsys, "run", "checks/greet.check")[:2] == (0, ["pass checks/greet.check"])
    assert (slots / "1").is_dir() and not (slots / "0").exists()

@pytest.mark.pure
def test_slot_allocation_probes_lowest_free_and_refuses_past_its_bound(tmp_path):
    slots = tmp_path / "slots"
    slots.mkdir()
    held = {}
    try:
        for expected in range(3):
            number, held[number] = impact.acquire_slot(slots)
            assert number == expected
        held.pop(0).close()  # a released number is the lowest free one again
        number, held[number] = impact.acquire_slot(slots)
        assert number == 0
        while len(held) < impact.SLOTS:
            number, held[number] = impact.acquire_slot(slots)
        with pytest.raises(RuntimeError, match=f"all {impact.SLOTS} slots"):
            impact.acquire_slot(slots)
    finally:
        for handle in held.values():
            handle.close()

def test_a_reported_path_tracks_missing_files_and_mode_only_changes(repo, capsys):
    (repo / "test-impact.toml").write_text('[[unit]]\nname = "mode"\nrun = "echo data/optional >> $TEST_IMPACT_READS; test ! -x data/optional"\n')
    assert ran(capsys)[:2] == (0, ["pass mode"])
    path = repo / "data/optional"
    path.write_text("data\n")
    git(repo, "add", "data/optional")
    git(repo, "commit", "-qm", "optional file")
    assert ran(capsys)[:2] == (0, ["pass mode"])
    path.chmod(0o755)
    assert ran(capsys)[:2] == (1, ["fail mode"])
    assert ran(capsys, "run", "--all")[:2] == (1, ["fail mode"])

def test_a_declared_absent_input_is_rechecked_after_it_is_added(repo, capsys):
    (repo / "test-impact.toml").write_text('[inputs]\nprobe = ["data/optional"]\n[[unit]]\nname = "probe"\nrun = "test ! -e data/optional"\n')
    assert ran(capsys)[:2] == (0, ["pass probe"])
    (repo / "data/optional").write_text("unexpected\n")
    assert ran(capsys)[:2] == (1, ["fail probe"])

def test_each_run_of_a_unit_gets_a_directory_of_its_own_in_its_command_and_its_environment(repo, capsys):
    (repo / "test-impact.toml").write_text('[env]\nOUT = "{scratch}/out"\n[[unit]]\nname = "scratch"\n' 'run = "test -d {scratch} && test ! -e $OUT && touch $OUT"\n')
    assert ran(capsys)[:2] == (0, ["pass scratch"])
    assert ran(capsys, "run", "--all")[:2] == (0, ["pass scratch"]), "the second run starts with an empty directory again"

def test_a_process_a_unit_leaves_writing_in_its_directory_does_not_break_the_run(repo, tmp_path, capsys):
    # Overlapping runs slow a unit's leftovers (a server, a .pyc under PYTHONPYCACHEPREFIX) enough that they
    # still write in {scratch} after the shell ends, and the cleanup's rmdir met a refilled directory.
    writer = tmp_path / "writer.py"
    writer.write_text("import sys, time\n" "i, end = 0, time.monotonic() + 1.5\n" "while time.monotonic() < end:\n"
                      "    try:\n" "        open(f'{sys.argv[1]}/{i}', 'w').close()\n" "    except OSError:\n" "        break\n" "    i += 1\n")
    (repo / "test-impact.toml").write_text(
        f'[[unit]]\nname = "leaves"\nrun = "mkdir {{scratch}}/w && python3 {writer} {{scratch}}/w >/dev/null 2>&1 & '
        f'while [ ! -e {{scratch}}/w/100 ]; do sleep 0.01; done"\n')
    assert ran(capsys)[:2] == (0, ["pass leaves"])

def test_a_directory_a_unit_leaves_without_write_permission_does_not_break_the_run(repo, capsys):
    (repo / "test-impact.toml").write_text('[[unit]]\nname = "locked"\nrun = "mkdir {scratch}/ro && touch {scratch}/ro/f && chmod 555 {scratch}/ro"\n')
    assert ran(capsys)[:2] == (0, ["pass locked"])

def test_all_runs_every_unit_and_a_name_runs_that_one(seeded, capsys):
    ran(capsys)
    assert len(ran(capsys, "run", "--all")[1]) == 5
    assert ran(capsys, "run", "--all", "checks/sum.check")[:2] == (0, ["pass checks/sum.check"])
    assert impact.main(["run", "no/such.check"]) == 2

def test_each_job_prints_a_starting_line_naming_it(repo, capsys):
    (repo / "test-impact.toml").write_text('jobs = 1\n[[unit]]\nname = "a slow"\nrun = "sleep 0.2"\n' '[[unit]]\nname = "z quick"\nrun = "true"\n')
    assert impact.main(["run"]) == 0
    lines = capsys.readouterr().out.splitlines()
    assert lines[0] == "run a slow"
    assert lines.index("run a slow") < next(i for i, line in enumerate(lines) if line.startswith("pass a slow"))

def test_a_failing_job_prints_its_starting_line_first(repo, capsys):
    (repo / "test-impact.toml").write_text('jobs = 1\n[[unit]]\nname = "bad"\nrun = "false"\n')
    assert impact.main(["run"]) == 1
    lines = capsys.readouterr().out.splitlines()
    assert lines[0] == "run bad"
    assert lines.index("run bad") < next(i for i, line in enumerate(lines) if line.startswith("fail bad"))

def test_a_batch_job_prints_its_starting_line_with_the_sharing_suffix(repo, capsys):
    (repo / "test-impact.toml").write_text('[batch]\nleast = 2\nmost = 20\n' '[[unit]]\nfiles = ["checks/*.check"]\nbatch = true\nrun = "sh {file}"\n')
    assert impact.main(["run", "--all"]) == 0
    assert "run checks/count.check (and 3 more in one process)" in capsys.readouterr().out.splitlines()

def test_max_processes_caps_the_worker_pool(repo, monkeypatch, capsys):
    units = "".join(f'[[unit]]\nname = "u{i}"\nrun = "true"\n' for i in range(6))
    (repo / "test-impact.toml").write_text(f"jobs = 8\nmax_processes = 3\n{units}")
    seen = []
    class Capturing(ThreadPoolExecutor):
        def __init__(self, *args, **kwargs):
            seen.append(kwargs.get("max_workers", args[0] if args else None))
            super().__init__(*args, **kwargs)
    monkeypatch.setattr(impact, "ThreadPoolExecutor", Capturing)
    monkeypatch.setattr(impact.os, "cpu_count", lambda: 16)
    assert impact.main(["run", "--all"]) == 0
    assert seen == [3]

def test_a_split_batch_records_exclude_sibling_and_other_chunk_files(repo, capsys):
    # red-first: exempt - pins existing record exactness across a split; scheduling already chunks by `most`.
    for i in range(4):
        (repo / f"src/lib{i}.sh").write_text(f"lib{i}() {{ echo {i}; }}\n")
        (repo / f"checks/part{i}.check").write_text(f'. src/lib{i}.sh\n[ "$(lib{i})" = {i} ]\n')
    (repo / "test-impact.toml").write_text('[batch]\nleast = 2\nmost = 2\n[[unit]]\nfiles = ["checks/part*.check"]\n'
                                            'batch = true\nrun = "for f in {file}; do sh \\"$f\\"; done"\n')
    git(repo, "add", "-A"); git(repo, "commit", "-qm", "split batch")
    assert impact.main(["run", "--all"]) == 0
    starting = sorted(line for line in capsys.readouterr().out.splitlines() if line.startswith("run "))
    assert starting == ["run checks/part0.check (and 1 more in one process)",
                        "run checks/part2.check (and 1 more in one process)"]
    for i in range(4):
        [member] = records_of(repo, f"checks/part{i}.check"); inputs = member["inputs"]
        assert f"checks/part{i}.check" in inputs and f"src/lib{i}.sh" in inputs
        assert all(f"checks/part{j}.check" not in inputs for j in range(4) if j != i)
        assert all(f"src/lib{j}.sh" not in inputs for j in range(4) if j // 2 != i // 2)
        # Same-chunk sibling libs stay credited by design; pinned so changing that is deliberate.
        assert f"src/lib{i + 1 if i % 2 == 0 else i - 1}.sh" in inputs

def grouped_stale_repo(repo, capsys):
    """Three units reading src/greet.sh pass, the input changes, and a fourth unit appears with no record."""
    units = "".join(f'[[unit]]\nname = "{name}"\nrun = "cat src/greet.sh >/dev/null"\n' for name in "abc")
    (repo / "test-impact.toml").write_text(f"jobs = 1\n{units}")
    assert ran(capsys)[:2] == (0, ["pass a", "pass b", "pass c"])
    (repo / "src/greet.sh").write_text('greet() { echo "changed $1"; }\n')
    (repo / "test-impact.toml").write_text(f'jobs = 1\n{units}[[unit]]\nname = "d"\nrun = "true"\n')

def test_stale_groups_reasons_by_input_with_counts(repo, capsys):
    grouped_stale_repo(repo, capsys)
    assert impact.main(["stale"]) == 0
    assert capsys.readouterr().out == ("stale by input:\n" "  src/greet.sh: 3 units\n" "  no passing run recorded: 1 unit\n")

def test_stale_full_flag_keeps_the_per_unit_list(repo, capsys):
    grouped_stale_repo(repo, capsys)
    assert impact.main(["stale", "--full"]) == 0
    assert capsys.readouterr().out == ("a: src/greet.sh\n" "b: src/greet.sh\n" "c: src/greet.sh\n" "d: no passing run recorded\n")
    with pytest.raises(SystemExit):
        impact.main(["why", "a", "--full"])
    with pytest.raises(SystemExit):
        impact.main(["run", "--full"])

@pytest.mark.slow
def test_concurrent_writers_keep_both_passing_records(repo, monkeypatch):
    first, second = impact.Store(repo, {}), impact.Store(repo, {})
    first_read = Event()
    second_saved = Event()
    read = first.records

    def hold_after_read(name, command):
        records = read(name, command)
        first_read.set()
        second_saved.wait(timeout=2)
        return records

    monkeypatch.setattr(first, "records", hold_after_read)
    before = impact.state({"src/greet.sh": "before"})
    after = impact.state({"src/greet.sh": "after"})
    with ThreadPoolExecutor(max_workers=2) as pool:
        earlier = pool.submit(first.add, "unit", "test", {"src/greet.sh": "before"}, 0, before)
        assert first_read.wait(timeout=5)
        later = pool.submit(second.add, "unit", "test", {"src/greet.sh": "after"}, 0, after)
        try:
            later.result(timeout=5)
        finally:
            second_saved.set()
        earlier.result(timeout=5)

    records = second.records("unit", "test")
    assert impact.stale(records, before, second) is None
    assert impact.stale(records, after, second) is None

def test_noatime_checkout_uses_an_isolated_state_store(repo, tmp_path, monkeypatch):
    common = (repo / ".git").resolve()
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    monkeypatch.setattr(impact, "times_move", lambda folder: Path(folder).resolve() != common)
    store = impact.Store(repo, {})
    assert store.dir.is_relative_to(tmp_path / "state")
    assert store.dir == impact.Store(repo, {}).dir
    assert store.kept == store.dir

def test_the_clone_a_unit_runs_in_has_the_uncommitted_files_committed(seeded, capsys):
    (seeded / "data/two.txt").write_text("2\n")
    (seeded / "src/sum.sh").write_text("total() { echo $(( $1 + $2 + 0 )); }\n")
    (seeded / "checks/head.check").write_text('[ -z "$(git status --porcelain)" ] && [ "$(git show HEAD:data/two.txt)" = 2 ] '
                                            '&& git show HEAD:src/sum.sh | grep -q "+ 0"\n')
    status, units, _ = ran(capsys)
    assert status == 0 and "pass checks/head.check" in units
    (seeded / "data/two.txt").unlink()
    (seeded / "checks/head.check").write_text('[ -z "$(git status --porcelain)" ] && ! git cat-file -e HEAD:data/two.txt 2>/dev/null\n')
    status, units, _ = ran(capsys)
    assert status == 0 and "pass checks/head.check" in units, "the file left the checkout, so it left the clone's commit"

def test_a_copy_of_the_checkout_is_no_read_and_what_is_read_in_the_copy_is(seeded, capsys):
    # touch -r puts the append's mtime exactly on the commit second, as a one-second store would: the
    # mtime alone then cannot tell the appended file from an untouched one.
    (seeded / "checks/copy.check").write_text(
        f'c=$(mktemp -d) && {TOOL} copy "$c/copy" && . "$c/copy/src/sum.sh" && [ "$(total 2 3)" = 5 ] && '
        f'echo 2 >> "$c/copy/data/one.txt" && touch -r "$c/copy/src/greet.sh" "$c/copy/data/one.txt" && {TOOL} reads "$c/copy"\n'
        's=$?; rm -rf "$c"; exit $s\n')
    assert ran(capsys)[0] == 0
    assert impact.main(["inputs", "checks/copy.check"]) == 0
    read = set(capsys.readouterr().out.split())
    # data/one.txt: what the test wrote there came from the file, in a way no access time shows. Not an exact
    # list: under load macOS moves the time of a directory of the copy later than the wait for it.
    assert {"checks/copy.check", "data/one.txt", "src/sum.sh"} <= read and "src/greet.sh" not in read
    (seeded / "src/greet.sh").write_text('greet() { echo "hello $1"; }  # same output\n')
    assert "pass checks/copy.check" not in ran(capsys)[1]
    (seeded / "src/sum.sh").write_text("total() { echo $(( $1 + $2 + 0 )); }\n")
    assert ran(capsys)[:2] == (0, ["pass checks/copy.check", "pass checks/sum.check"])

def test_outside_a_run_a_copy_holds_the_files_as_they_are_on_disk(repo, tmp_path, capsys):
    (repo / ".gitignore").write_text("ignored.txt\n")
    (repo / "ignored.txt").write_text("ignored\n")
    (repo / "data/two.txt").write_text("2\n")
    (repo / "src/sum.sh").write_text("edited\n")
    (repo / "data/one.txt").unlink()
    (repo / "link").symlink_to("src/sum.sh")
    assert impact.main(["copy", str(tmp_path / "copy")]) == 0
    held = sorted(str(path.relative_to(tmp_path / "copy")) for path in (tmp_path / "copy").rglob("*") if not path.is_dir())  # scan-ok: enumerates the copy this test just made, to prove what it holds
    assert held == sorted([".gitignore", "link", "data/two.txt", *(set(FILES) - {"data/one.txt"})])
    assert ((tmp_path / "copy/src/sum.sh").read_text(), (tmp_path / "copy/link").is_symlink()) == ("edited\n", True)
    assert impact.main(["reads", str(tmp_path / "copy")]) == 0
    assert capsys.readouterr().out == ""
    with pytest.raises(SystemExit):  # not a run of every stale unit
        impact.main(["copy"])

@pytest.mark.slow
def test_an_untracked_nested_checkout_is_no_file_of_the_checkout(repo, tmp_path, capsys):
    # git lists a nested repo as one directory entry. Reading it as a file raised IsADirectoryError in
    # `blobs` (so `stale` and `run` died) and copy2 failed in `copy`.
    nested = repo / "vendor/dep"
    nested.mkdir(parents=True)
    (nested / "lib.sh").write_text("echo dep\n")
    subprocess.run(["git", "init", "-q", "--template=", "-b", "main", str(nested)], check=True)
    git(nested, "add", "-A")
    git(nested, "commit", "-q", "-m", "dep")

    assert "vendor/dep" not in {name.rstrip("/") for name in impact.listed(repo)}
    assert not any(name.startswith("vendor/dep") for name in impact.blobs(repo))
    assert impact.main(["stale"]) == 0
    capsys.readouterr()
    assert impact.main(["copy", str(tmp_path / "copy")]) == 0
    assert not (tmp_path / "copy/vendor").exists()

def test_prove_fails_a_unit_that_needs_a_file_its_run_was_not_seen_to_read(seeded, capsys):
    # The committed text, never the file: no access time moves, so the record does not list src/greet.sh.
    (seeded / "checks/blind.check").write_text("git show HEAD:src/greet.sh | grep -q hello\n")
    ran(capsys)
    status = impact.main(["prove"])
    lines = capsys.readouterr().out.splitlines()
    assert status == 1 and lines[-1].startswith("test-impact: 5 proved, 1 not")
    assert sorted(" ".join(line.split()[:2]) for line in lines if line.startswith(("proved ", "unproved "))) == [
        "proved checks/count.check", "proved checks/greet.check", "proved checks/sum.check", "proved checks/told.check",
        "proved names", "unproved checks/blind.check"]
    assert len(ran(capsys, "run", "--all")[1]) == 6 and ran(capsys, "run", "--all")[0] == 0, "the clones hold the real files again"
    (seeded / "src/sum.sh").write_text("total() { echo 5; }\n")
    assert impact.main(["prove", "checks/sum.check"]) == 1
    assert capsys.readouterr().out.splitlines()[0] == "stale checks/sum.check: run it first"

def test_prove_fails_a_unit_that_reads_a_file_its_record_lacks_even_when_it_passes(seeded, tmp_path, capsys):
    # A unit that does not read the same files on every run: its record is of one run, and misses an input.
    later = tmp_path / "a-later-run"
    (seeded / "checks/varies.check").write_text(f"[ ! -e {later} ] || cat src/greet.sh >/dev/null\n")
    ran(capsys)
    later.touch()
    assert impact.main(["prove", "checks/varies.check"]) == 1
    assert "unproved checks/varies.check (exit 0, read what its record does not list: src/greet.sh)" in capsys.readouterr().out

def test_what_a_unit_leaves_in_its_clone_is_gone_before_the_next_unit_unless_the_config_keeps_it(repo, capsys):
    # An ignored file is what a cache is: a .pyc left by one unit would answer the next one's import unread.
    (repo / ".gitignore").write_text("*.cache\nkept/\n")
    (repo / "test-impact.toml").write_text('jobs = 1\nkeep = ["kept"]\n[[unit]]\nname = "leaves"\n' 'run = "touch left.cache src/left.cache && mkdir -p kept && touch kept/venv"\n'
                                           '[[unit]]\nname = "looks"\nrun = "test ! -e left.cache -a ! -e src/left.cache -a -e kept/venv"\n')
    assert ran(capsys)[:2] == (0, ["pass leaves", "pass looks"])
    # A unit that changed a file of the checkout: the next one gets the file as it was.
    (repo / "test-impact.toml").write_text('jobs = 1\n[[unit]]\nname = "edits"\nrun = "echo changed > data/one.txt"\n' '[[unit]]\nname = "reads"\nrun = "test $(cat data/one.txt) = 1"\n')
    assert ran(capsys)[:2] == (0, ["pass edits", "pass reads"])

def test_a_change_to_what_a_trace_can_see_reruns_every_unit(seeded, capsys):
    # A record made with a cache still on may lack the file the cache answered for.
    ran(capsys)
    (seeded / "test-impact.toml").write_text(FILES["test-impact.toml"] + '[env]\nPYTHONPYCACHEPREFIX = "{scratch}/pyc"\n')
    assert len(ran(capsys)[1]) == 5
    (seeded / "test-impact.toml").write_text('keep = [".venv"]\n' + FILES["test-impact.toml"] + '[env]\nPYTHONPYCACHEPREFIX = "{scratch}/pyc"\n')
    assert len(ran(capsys)[1]) == 5
    assert ran(capsys)[:2] == (0, [])

def test_a_unit_that_runs_units_of_its_own_reruns_only_the_stale_ones_and_has_all_their_inputs(repo, capsys):
    # A suite that runs elsewhere (a container) as one unit here: its files are units where it runs.
    (repo / "test-impact.toml").write_text(NESTED)
    assert ran(capsys)[:2] == (0, ["pass suite"])
    assert impact.main(["inputs", "suite"]) == 0
    assert {"src/greet.sh", "src/sum.sh", "data/", "checks/sum.check"} <= set(capsys.readouterr().out.split())
    assert inside(capsys, "stale") == [], "the units inside were recorded where the unit here can see them"
    (repo / "data/one.txt").write_text("changed, and no unit inside reads it\n")
    assert ran(capsys)[:2] == (0, [])
    (repo / "src/sum.sh").write_text("total() { echo $(( $1 + $2 + 0 )); }\n")
    assert inside(capsys, "stale") == ["stale by input:", "  src/sum.sh: 1 unit"]
    assert ran(capsys)[:2] == (0, ["pass suite"])
    assert inside(capsys, "stale") == []
    log = next(path for path in (repo / ".git/test-impact/logs").iterdir())
    assert [line.split()[:2] for line in log.read_text().splitlines() if line.startswith("pass ")] == [["pass", "checks/sum.check"]]

def test_a_unit_inside_that_fails_fails_the_unit_that_runs_it(repo, capsys):
    (repo / "test-impact.toml").write_text(NESTED)
    (repo / "src/greet.sh").write_text('greet() { echo "hi $1"; }\n')
    status, units, _ = ran(capsys)  # the lines of the units inside are in the log's tail, which a failure prints
    assert status == 1 and "fail suite" in units and "pass suite" not in units
    assert inside(capsys, "stale") == ["stale by input:", "  no passing run recorded: 1 unit"]

def test_a_missing_nested_record_makes_its_parent_stale(repo, capsys):
    (repo / "test-impact.toml").write_text(NESTED)
    git(repo, "commit", "-qam", "nested units")
    assert ran(capsys)[:2] == (0, ["pass suite"])
    config = impact.tomllib.loads(NESTED)
    store = impact.Store(repo, config)
    check = "checks/count.check"
    store.path(check, impact.units(config, impact.listed(repo), "suite")[check]).unlink()
    assert impact.stale_units(repo) == {"suite": [f"nested unit {check}: no passing run recorded"]}
    assert impact.main(["radius", "--base", "HEAD"]) == 0
    assert "inside suite: 0 affected, 1 without baseline evidence" in capsys.readouterr().out
    assert ran(capsys)[:2] == (0, ["pass suite"])
    assert impact.stale_units(repo) == {}


LIBMOD = ('IMPORTED = "yes"\n\ndef called():\n    return "called"\n\ndef uncalled():\n    return "uncalled"\n')

CHILDMOD = ('def child_called():\n    return "child"\n\ndef child_uncalled():\n    return "nope"\n')


def coverage_unit(repo, test_text, extra=None, extra_run="", batch=False):
    """One pytest unit in the fixture repo, run under coverage with its data in the run's scratch."""
    (repo / "checks").mkdir(exist_ok=True)
    (repo / "checks/libmod.py").write_text(LIBMOD)
    (repo / "data.txt").write_text("payload\n")
    (repo / "checks/test_one.py").write_text(test_text)
    (repo / ".gitignore").write_text(".venv\n")
    for name, text in (extra or {}).items():
        path = repo / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    (repo / "test-impact.toml").write_text(
        'keep = [".venv"]\n[env]\nCOVERAGE_FILE = "{scratch}/coverage"\nCOVERAGE_PROCESS_START = "{scratch}/process.ini"\n'
        + ('[batch]\nleast = 2\nmost = 20\n' if batch else "")
        + '[[unit]]\nfiles = ["checks/test_*.py"]\n' + ("batch = true\n" if batch else "")
        + f'run = "test -e .venv || ln -s {sys.prefix} .venv; {sys.executable} -B -m coverage run --parallel-mode -m pytest -q -p no:cacheprovider {extra_run} {{file}}"\n')
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "coverage fixture")


def test_a_pytest_unit_records_its_import_lines(repo, capsys):
    coverage_unit(repo, 'import libmod\n\ndef test_imported():\n    assert libmod.IMPORTED == "yes"\n')
    assert ran(capsys)[0] == 0
    record = lines_of(repo, "checks/test_one.py")
    # Import-time lines only: the assignment and the two `def` lines, never a function body.
    assert record["lines"]["checks/libmod.py"] == [[1, 1], [3, 3], [6, 6]]


def test_a_called_functions_lines_are_recorded(repo, capsys):
    coverage_unit(repo, 'import libmod\n\ndef test_called():\n    assert libmod.called() == "called"\n')
    assert ran(capsys)[0] == 0
    record = lines_of(repo, "checks/test_one.py")
    assert record["lines"]["checks/libmod.py"] == [[1, 1], [3, 4], [6, 6]]


def test_a_data_file_gets_no_line_set(repo, capsys):
    coverage_unit(repo, 'from pathlib import Path\n\nimport libmod\n\n'
                        'def test_data():\n    root = Path(__file__).parents[1]\n'
                        '    assert (root / "data.txt").read_text() == "payload\\n"\n'
                        '    assert libmod.IMPORTED == "yes"\n')
    assert ran(capsys)[0] == 0
    record = lines_of(repo, "checks/test_one.py")
    assert "data.txt" in record["inputs"]
    assert "data.txt" not in record.get("lines", {})
    # Positive control: collection ran, so the absence above is the data file's, not a silent no-op.
    assert record["lines"]["checks/libmod.py"] == [[1, 1], [3, 3], [6, 6]]


def test_a_file_absent_from_coverage_gets_no_empty_line_set(repo, capsys):
    coverage_unit(repo, 'from pathlib import Path\n\nimport other\n\ndef test_reads_source():\n'
                        '    text = Path(__file__).with_name("libmod.py").read_text()\n'
                        '    assert "IMPORTED" in text and other.VALUE == "other"\n',
                  extra={"checks/other.py": 'VALUE = "other"\n'})
    assert ran(capsys)[0] == 0
    record = lines_of(repo, "checks/test_one.py")
    assert "checks/libmod.py" in record["inputs"], "the unit read the file, as data"
    assert "checks/libmod.py" not in record.get("lines", {}), "never imported, so no line set - not an empty one"
    assert record["lines"]["checks/other.py"] == [[1, 1]], "positive control: collection ran for the imported file"


def test_a_failing_run_records_nothing(repo, capsys):
    coverage_unit(repo, 'import libmod\n\ndef test_passes():\n    assert libmod.called() == "called"\n')
    assert ran(capsys)[0] == 0
    passing = records_of(repo, "checks/test_one.py")
    assert passing and passing[0].get("lines"), "positive control: the passing run recorded executed lines"
    (repo / "checks/test_one.py").write_text('import libmod\n\ndef test_fails():\n    assert libmod.called() == "nope"\n')
    assert ran(capsys, "run", "--all")[0] == 1
    assert records_of(repo, "checks/test_one.py") == passing


def test_a_batch_member_records_no_siblings_lines(repo, capsys):
    coverage_unit(repo, 'import libmod\n\ndef test_one():\n    assert libmod.called() == "called"\n',
                  extra={"checks/test_two.py": 'import libmod\n\ndef test_two():\n' '    assert libmod.uncalled() == "uncalled"\n'},
                  batch=True)
    assert ran(capsys)[0] == 0
    one = lines_of(repo, "checks/test_one.py")
    two = lines_of(repo, "checks/test_two.py")
    assert "checks/test_two.py" not in one.get("lines", {})
    assert "checks/test_one.py" not in two.get("lines", {})
    assert "checks/test_one.py" in one.get("lines", {}), "its own test file keeps its lines"


def test_xdist_data_files_are_merged(repo, capsys):
    coverage_unit(repo, 'import libmod\n\ndef test_called():\n    assert libmod.called() == "called"\n',
                  extra_run="-n 2")
    assert ran(capsys)[0] == 0
    record = lines_of(repo, "checks/test_one.py")
    # The worker that ran the test executed line 4; the main process never did. Merged, it is there.
    assert 4 in {line for start, end in record["lines"]["checks/libmod.py"] for line in range(start, end + 1)}


def test_a_child_processes_lines_are_recorded(repo, capsys):
    coverage_unit(repo, 'import subprocess\nimport sys\nfrom pathlib import Path\n\n'
                        'def test_child():\n    here = Path(__file__).parent\n'
                        '    subprocess.run([sys.executable, str(here / "child.py")], check=True)\n',
                  extra={"checks/childmod.py": CHILDMOD, "checks/child.py": 'import childmod\n\nprint(childmod.child_called())\n'})
    assert ran(capsys)[0] == 0
    record = lines_of(repo, "checks/test_one.py")
    assert record["lines"]["checks/childmod.py"] == [[1, 2], [4, 4]]


def test_the_result_line_reports_the_coverage_seconds(repo, capsys):
    coverage_unit(repo, 'import libmod\n\ndef test_called():\n    assert libmod.called() == "called"\n')
    assert impact.main(["run"]) == 0
    line = next(line for line in capsys.readouterr().out.splitlines() if line.startswith("pass checks/test_one.py"))
    assert "(+" in line and line.rstrip().endswith("s coverage)"), line


def test_launchers_at_names_the_subscope_launchers_of_a_tree(repo):
    (repo / "test-impact.toml").write_text(
        '[[unit]]\nname = "suite"\nrun = "true"\n' '[[unit]]\nname = "other"\nrun = "true"\n'
        '[[unit]]\nname = "plain"\nrun = "true"\n'
        '[[unit]]\ninside = "suite"\nname = "in-a"\nrun = "true"\n'
        '[[unit]]\ninside = "other"\nname = "in-b"\nrun = "true"\n')
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "launchers")
    tree = impact.git(repo, "rev-parse", "HEAD^{tree}").strip()
    assert impact.launchers_at(repo, tree) == {"suite", "other"}


def test_launcher_own_reasons_block_only_launcher_alone_changes(repo):
    for name in ("runner.sh", "shared.sh", "clean.sh", "inside.sh"):
        (repo / name).write_text(f"{name}\n")
    text = "".join(
        f'[[unit]]\nname = "{name}"\nrun = "true"\n'
        f'[[unit]]\ninside = "{name}"\nname = "in-{name}"\nrun = "true"\n'
        for name in ("alone", "shared", "clean", "fresh"))
    (repo / "test-impact.toml").write_text(text)
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "launchers with records to seed")
    tree = impact.git(repo, "rev-parse", "HEAD^{tree}").strip()
    config = impact.tomllib.loads(text)
    current, now = impact.blobs(repo, tree), impact.state(impact.blobs(repo, tree))
    store = impact.Store(repo, config)
    # `alone` changed on its runner file, which no inside unit read; `shared` changed on a file
    # its inside unit also read; `clean` did not change; `fresh` holds no record at all.
    store.add("alone", "true", {"runner.sh": "0:old"}, 0, now)
    store.add("in-alone", "true", {"inside.sh": current["inside.sh"]}, 0, now)
    store.add("shared", "true", {"shared.sh": "0:old"}, 0, now)
    store.add("in-shared", "true", {"shared.sh": current["shared.sh"]}, 0, now)
    store.add("clean", "true", {"clean.sh": current["clean.sh"]}, 0, now)
    assert impact.launcher_own_reasons(repo, tree) == {
        "alone": ["runner.sh"],
        "clean": [],
        "fresh": ["no passing run recorded"],
        "shared": [],
    }

@pytest.mark.pure
def test_start_launch_carries_the_host_wide_serial_class(tmp_path, monkeypatch):
    # Every catch-up launches through start(): this argv is the host-wide bound (serial width 2), so any checkout's catch-up queues instead of stacking worker pools.
    seen = []
    def fake_run(argv, **kwargs):
        seen.append((list(argv), kwargs))
        return subprocess.CompletedProcess(argv, 0, stdout=f"longrun: started impact log={tmp_path / 'job.log'} eta=unknown\n", stderr="")
    monkeypatch.setattr(impact.subprocess, "run", fake_run)
    assert impact.start(tmp_path) == tmp_path / "job.log"
    [(argv, kwargs)] = seen
    assert argv == [str(impact.LONGRUN), "start", "impact", "--serial", "impact:2", "--", sys.executable, "-B", str(Path(impact.__file__).resolve()), "run"]
    assert kwargs["cwd"] == tmp_path
