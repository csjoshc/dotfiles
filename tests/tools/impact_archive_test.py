"""impact.Store archive/restore: a records snapshot that restores only when its external manifest matches."""

# ruff: noqa: F401, F811 - fixtures are imported for pytest to discover, and a test may shadow one

import fcntl
import hashlib
import json
import platform
import shutil

from impact_support import LAUNCHER, impact, probe_double, pytest, repo, seeded, seeded_repo

pytestmark = pytest.mark.slow


def kept(root):
    return root / ".git" / "test-impact"


def manifest_path(dest):
    return dest.parent / (dest.name + ".manifest.json")


def stored_bytes(root):
    base = kept(root)
    found = {}
    for folder in ("records", "names"):
        directory = base / folder
        if directory.is_dir():
            # scan-ok: the kept store this test seeded is enumerated whole to snapshot it before a restore
            found.update({f"{folder}/{path.name}": path.read_bytes()
                           for path in sorted(directory.iterdir()) if path.is_file() and path.suffix != ".lock"})
    return found


def wipe_store(root):
    for folder in ("records", "names"):
        shutil.rmtree(kept(root) / folder, ignore_errors=True)


def archived_files(dest):
    return sorted(path.relative_to(dest).as_posix() for path in dest.rglob("*") if path.is_file())  # scan-ok: the archive this test just made, enumerated whole to prove what it holds


def test_archive_restore_roundtrip_keeps_the_stale_set(seeded, tmp_path):
    before = impact.stale_units(seeded)
    dest = tmp_path / "archive"
    assert impact.main(["archive", str(dest)]) == 0
    archived = archived_files(dest)
    assert {path.name for path in dest.iterdir()} == {"records", "names"}, "no slots or logs directory is archived"  # scan-ok: this test's own archive, checked whole for slots/logs
    assert archived, "a seeded store archives something"
    assert all(path.startswith(("records/", "names/")) for path in archived)
    assert not any(path.endswith(".lock") or "slots" in path or "logs" in path for path in archived)
    expected = sorted(path.name for path in (kept(seeded) / "records").glob("*.json"))
    assert [path for path in archived if path.startswith("records/")] == [f"records/{name}" for name in expected]
    wipe_store(seeded)
    assert impact.stale_units(seeded) != before, "a wiped store no longer holds a passing record"
    assert impact.main(["restore", str(dest)]) == 0
    assert impact.stale_units(seeded) == before


def test_restore_refuses_a_cross_host_archive(seeded, tmp_path, capsys):
    dest = tmp_path / "archive"
    assert impact.main(["archive", str(dest)]) == 0
    manifest = json.loads(manifest_path(dest).read_text())
    manifest["host"] = "someone-else|Linux|arm64"
    assert manifest["host"] != impact._host_key()
    manifest_path(dest).write_text(json.dumps(manifest))
    wipe_store(seeded)
    assert impact.main(["restore", str(dest)]) == 2
    captured = capsys.readouterr()
    assert "test-impact: restore:" in captured.err and "host" in captured.err
    assert not list((kept(seeded) / "records").glob("*.json")), "a refused restore writes nothing"
    assert not (kept(seeded) / "names").exists() or not list((kept(seeded) / "names").iterdir())


def test_a_corrupt_archive_refuses_and_leaves_the_destination_untouched(seeded, tmp_path, capsys):
    dest = tmp_path / "archive"
    assert impact.main(["archive", str(dest)]) == 0
    record = next(iter(sorted((dest / "records").glob("*.json"))))  # scan-ok: this test's own archive records
    flipped = bytearray(record.read_bytes())
    flipped[0] ^= 0xFF
    record.write_bytes(bytes(flipped))
    before = stored_bytes(seeded)
    assert impact.main(["restore", str(dest)]) == 2
    captured = capsys.readouterr()
    assert "test-impact: restore:" in captured.err and "digest" in captured.err
    assert stored_bytes(seeded) == before, "the destination records are byte-identical to before"
    # scan-ok: the kept store's parent is checked whole for a staging directory this restore may have left
    assert not list(kept(seeded).parent.glob(f"{kept(seeded).name}.restore-tmp-*")), "staging is cleaned up"


def test_archive_refuses_while_a_holder_runs(seeded, tmp_path, capsys):
    assert impact.main(["archive", str(tmp_path / "archive")]) == 0
    record = next(iter(sorted((kept(seeded) / "records").glob("*.json"))))
    lock = record.with_suffix(".lock")
    with lock.open("a+") as holder:
        fcntl.flock(holder, fcntl.LOCK_EX)
        dest = tmp_path / "second"
        assert impact.main(["archive", str(dest)]) == 2
        captured = capsys.readouterr()
        assert "test-impact: archive:" in captured.err and "lock" in captured.err and lock.name in captured.err
        assert not dest.exists(), "a refused archive creates no destination"
        assert impact.main(["restore", str(tmp_path / "archive")]) == 2
        captured = capsys.readouterr()
        assert "test-impact: restore:" in captured.err and "lock" in captured.err and lock.name in captured.err


def test_restore_refuses_when_the_stamp_config_changed(repo, tmp_path, capsys):
    config = '[stamp]\nfiles = ["data/one.txt"]\nunit = "names"\n[[unit]]\nname = "names"\nrun = "true"\n'
    (repo / "test-impact.toml").write_text(config)
    dest = tmp_path / "archive"
    assert impact.main(["archive", str(dest)]) == 0
    (repo / "test-impact.toml").write_text(config.replace("data/one.txt", "data/two.txt"))
    assert impact.main(["restore", str(dest)]) == 2
    captured = capsys.readouterr()
    assert "test-impact: restore:" in captured.err and "stamp_inputs" in captured.err


def test_the_manifest_is_external_and_carries_the_key_fields(seeded, tmp_path):
    dest = tmp_path / "archive"
    assert impact.main(["archive", str(dest)]) == 0
    assert manifest_path(dest).is_file(), "the manifest is a sibling of the archive directory"
    archived = archived_files(dest)
    assert not any("manifest" in path for path in archived), "no manifest lives inside the archive"
    manifest = json.loads(manifest_path(dest).read_text())
    assert set(manifest) == {"version", "host", "interpreter", "image", "stamp_inputs", "trace", "files"}
    assert manifest["version"] == 1
    assert manifest["host"] == impact._host_key() == f"{platform.node()}|{platform.system()}|{platform.machine()}"
    assert manifest["interpreter"] == f"{platform.python_version()}|{platform.python_implementation()}"
    assert manifest["image"] is None, "no [preflight] docker_image is configured in this repo"
    store = impact.Store(seeded, impact.tomllib.loads((seeded / "test-impact.toml").read_text()))
    assert manifest["trace"] == store.traced
    assert len(manifest["stamp_inputs"]) == 32 and all(char in "0123456789abcdef" for char in manifest["stamp_inputs"])
    assert set(manifest["files"]) == set(archived)
    for relative, digest in manifest["files"].items():
        assert hashlib.sha256((dest / relative).read_bytes()).hexdigest() == digest


def test_restore_refuses_a_missing_manifest(repo, tmp_path, capsys):
    dest = tmp_path / "archive"
    assert impact.main(["archive", str(dest)]) == 0
    manifest_path(dest).unlink()
    assert impact.main(["restore", str(dest)]) == 2
    captured = capsys.readouterr()
    assert "test-impact: restore:" in captured.err and "manifest" in captured.err


def test_archive_and_restore_refuse_inside_a_unit(repo, tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("TEST_IMPACT_ROOT", str(repo))
    monkeypatch.setenv("TEST_IMPACT_READS", str(tmp_path / "reads"))
    dest = tmp_path / "archive"
    assert impact.main(["archive", str(dest)]) == 2
    captured = capsys.readouterr()
    assert "test-impact: archive:" in captured.err and "inside a unit" in captured.err
    assert impact.main(["restore", str(dest)]) == 2
    captured = capsys.readouterr()
    assert "test-impact: restore:" in captured.err and "inside a unit" in captured.err


def test_the_default_archive_destination_roundtrips(repo, tmp_path, monkeypatch):
    state = tmp_path / "state"
    monkeypatch.setenv("XDG_STATE_HOME", str(state))
    config = impact.tomllib.loads((repo / "test-impact.toml").read_text())
    store = impact.Store(repo, config)
    (store.kept / "records" / "cafe.json").write_text('{"inputs": {}}')
    (store.kept / "names").mkdir(exist_ok=True)
    (store.kept / "names" / "cafe").write_text("src/greet.sh")
    dest = store.archive()
    assert dest.parent == state / "test-impact" / "archives"
    assert len(dest.name) == 16 and all(char in "0123456789abcdef" for char in dest.name)
    (store.kept / "records" / "cafe.json").unlink()
    (store.kept / "names" / "cafe").unlink()
    store.restore()
    assert (store.kept / "records" / "cafe.json").read_text() == '{"inputs": {}}'
    assert (store.kept / "names" / "cafe").read_text() == "src/greet.sh"


def test_archive_refuses_its_own_store_as_destination(repo, capsys):
    config = impact.tomllib.loads((repo / "test-impact.toml").read_text())
    store = impact.Store(repo, config)
    (store.kept / "records" / "cafe.json").write_text('{"inputs": {}}')
    assert impact.main(["archive", str(store.kept)]) == 2
    captured = capsys.readouterr()
    assert "test-impact: archive:" in captured.err and "kept store" in captured.err
    assert (store.kept / "records" / "cafe.json").read_text() == '{"inputs": {}}'


def test_restore_refuses_when_the_image_changed(repo, tmp_path, monkeypatch, capsys):
    config = impact.tomllib.loads(LAUNCHER)
    probe_double(monkeypatch, {"docker image": (0, '[{"Id": "sha256:one"}]')})
    store = impact.Store(repo, config)
    (store.kept / "records" / "cafe.json").write_text('{"inputs": {}}')
    dest = tmp_path / "archive"
    store.archive(dest)
    assert json.loads(manifest_path(dest).read_text())["image"] == "sha256:one"
    probe_double(monkeypatch, {"docker image": (0, '[{"Id": "sha256:two"}]')})
    assert impact.main(["restore", str(dest)]) == 2
    captured = capsys.readouterr()
    assert "test-impact: restore:" in captured.err and "image" in captured.err


def test_restore_refuses_when_a_writer_adds_a_record_mid_restore(seeded, tmp_path, monkeypatch, capsys):
    dest = tmp_path / "archive"
    assert impact.main(["archive", str(dest)]) == 0
    store = impact.Store(seeded, impact.tomllib.loads((seeded / "test-impact.toml").read_text()))
    original = impact.Store._stage_archive

    def staging_then_write(self, source, staging, files):
        original(self, source, staging, files)
        (self.kept / "records" / "newunit.json").write_text("{}")

    monkeypatch.setattr(impact.Store, "_stage_archive", staging_then_write)
    assert impact.main(["restore", str(dest)]) == 2
    captured = capsys.readouterr()
    assert "changed during restore staging" in captured.err
    assert (store.kept / "records" / "newunit.json").is_file(), "the mid-restore writer's record survives"


def test_default_archive_destinations_differ_across_stores(seeded, seeded_repo, tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    config = impact.tomllib.loads((seeded / "test-impact.toml").read_text())
    first = impact.Store(seeded, config).archive()
    second = impact.Store(seeded_repo, config).archive()
    assert first != second and first.is_dir() and second.is_dir()


def test_archive_refuses_a_destination_with_stray_entries(seeded, tmp_path, capsys):
    dest = tmp_path / "archive"
    dest.mkdir()
    (dest / "keepme.txt").write_text("mine")
    assert impact.main(["archive", str(dest)]) == 2
    captured = capsys.readouterr()
    assert "outside records/ and names/" in captured.err and "keepme.txt" in captured.err
    assert (dest / "keepme.txt").read_text() == "mine"


def test_bad_archive_path_rejects_backslashes():
    assert impact._bad_archive_path("records/a\\b")
    assert impact._bad_archive_path("records/sub\\..\\evil")
    assert not impact._bad_archive_path("records/ok.json")


def test_restore_refuses_when_stamp_unit_or_image_name_changed(repo, tmp_path, monkeypatch, capsys):
    # Same image Id either way: refusal must come from the stamp_inputs fingerprint, not the image key.
    probe_double(monkeypatch, {"docker image": (0, '[{"Id": "sha256:one"}]')})
    config = ('[stamp]\nfiles = ["data/one.txt"]\nunit = "names"\n'
              '[preflight]\ndocker_image = "dotfiles-test"\n'
              '[[unit]]\nname = "names"\nrun = "true"\n')
    (repo / "test-impact.toml").write_text(config)
    dest = tmp_path / "archive"
    assert impact.main(["archive", str(dest)]) == 0
    (repo / "test-impact.toml").write_text(config.replace('unit = "names"', 'unit = "other"'))
    assert impact.main(["restore", str(dest)]) == 2
    assert "stamp_inputs" in capsys.readouterr().err
    (repo / "test-impact.toml").write_text(config.replace('"dotfiles-test"', '"other-image"'))
    assert impact.main(["restore", str(dest)]) == 2
    assert "stamp_inputs" in capsys.readouterr().err


def test_archive_skips_names_scratch_files(seeded, tmp_path):
    store = impact.Store(seeded, impact.tomllib.loads((seeded / "test-impact.toml").read_text()))
    (store.kept / "names" / "cafe.123.456.tmp").write_text("partial")
    dest = tmp_path / "archive"
    store.archive(dest)
    assert not any(path.endswith(".tmp") for path in archived_files(dest))
