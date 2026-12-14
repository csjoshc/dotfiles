"""utils/tools/agent_local_prune.py lists old logs and scratch, spares durable paths, and refuses links.

Every test builds its own temp directory; none touches a real .agent-local.
"""
import importlib.util
import os
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location("agent_local_prune", ROOT / "utils/tools/agent_local_prune.py")
assert _spec and _spec.loader
prune = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = prune
_spec.loader.exec_module(prune)

OLD = time.time() - 40 * prune.DAY
NEW = time.time() - 1 * prune.DAY


def make(base: Path, name: str, age: float, directory: bool = False) -> Path:
    path = base / name
    if directory:
        path.mkdir(parents=True)
        (path / "inner.txt").write_text("x")
        os.utime(path / "inner.txt", (age, age))
    else:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("x")
    os.utime(path, (age, age))
    return path


def listed(target: Path, days: int = 14) -> set[str]:
    return {str(e.path.relative_to(target)) for e in prune.plan(target, days)["remove"]}


def build(tmp_path: Path) -> Path:
    target = tmp_path / ".agent-local"
    target.mkdir()
    for name in ("a.log", "a.log.exit", "a.log.pid", "pr12.md", "x-squash-body.md"):
        make(target, name, OLD)
    for name in ("herdr-probe-1", "c3-omp-2", "herdr-audit", "pr-bodies"):
        make(target, name, OLD, directory=True)
    make(target, "tmp/old-entry", OLD)
    make(target, "snapshots/old-snap", OLD, directory=True)
    make(target, "recovery/old-rec", OLD)
    make(target, "tmp/new-entry", NEW)
    make(target, "new.log", NEW)
    for name in ("handoff", "plan", "tickets", "notes"):
        make(target, name, OLD, directory=True)
    make(target, "memory.md", OLD)
    make(target, "stray.txt", OLD)
    make(target, "herdr-notes.txt", OLD)  # an experiment name on a file is not a folder
    return target


def test_dry_run_lists_old_logs_and_scratch_only(tmp_path, capsys):
    target = build(tmp_path)
    before = sorted(p.name for p in target.rglob("*"))
    assert prune.main([str(target)]) == 0
    assert sorted(p.name for p in target.rglob("*")) == before
    assert listed(target) == {
        "a.log", "a.log.exit", "a.log.pid", "pr12.md", "x-squash-body.md",
        "herdr-probe-1", "c3-omp-2", "herdr-audit", "pr-bodies",
        "tmp/old-entry", "snapshots/old-snap", "recovery/old-rec",
    }
    out = capsys.readouterr().out
    assert "summary: log=3 scratch=9 recent=2 unclassified=2" in out
    assert "unclassified stray.txt" in out and "unclassified herdr-notes.txt" in out


@pytest.mark.slow
def test_durable_names_match_git_tidy_and_are_never_listed(tmp_path):
    names = {"handoff", "memory.md", "notes", "plan", "tickets"}
    assert prune.DURABLE == names
    target = build(tmp_path)
    everything = {str(e.path.relative_to(target)) for group in prune.plan(target, 0).values() for e in group}
    assert not names & {p.split("/")[0] for p in everything}


@pytest.mark.slow
def test_apply_removes_only_listed_entries(tmp_path, capsys):
    target = build(tmp_path)
    expected = listed(target)
    assert prune.main([str(target), "--apply"]) == 0
    for rel in expected:
        assert not (target / rel).exists()
    for rel in ("new.log", "tmp/new-entry", "tmp", "stray.txt", "memory.md", "plan/inner.txt", "notes/inner.txt"):
        assert (target / rel).exists(), rel
    assert "removed a.log" in capsys.readouterr().out


@pytest.mark.slow
def test_days_changes_the_cutoff(tmp_path):
    target = build(tmp_path)
    assert "new.log" not in listed(target, 14)
    assert "new.log" in listed(target, 0)


@pytest.mark.slow
def test_symlink_is_refused_and_outside_stays_intact(tmp_path, capsys):
    target = build(tmp_path)
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "keep.txt").write_text("keep")
    os.utime(outside, (OLD, OLD))
    (target / "herdr-link").symlink_to(outside, target_is_directory=True)
    os.utime(target / "herdr-link", (OLD, OLD), follow_symlinks=False)
    (target / "tmp" / "link").symlink_to(outside, target_is_directory=True)
    os.utime(target / "tmp" / "link", (OLD, OLD), follow_symlinks=False)
    assert {"herdr-link", "tmp/link"} <= listed(target)
    assert prune.main([str(target), "--apply"]) == 1
    out = capsys.readouterr().out
    assert "refused herdr-link: symlink" in out and "refused tmp/link: symlink" in out
    assert (outside / "keep.txt").read_text() == "keep"
    assert (target / "herdr-link").is_symlink()
    assert not (target / "a.log").exists()  # the safe entries still went


@pytest.mark.slow
def test_linked_scratch_parent_is_refused(tmp_path, capsys):
    target = tmp_path / ".agent-local"
    target.mkdir()
    outside = tmp_path / "outside"
    make(outside, "old", OLD)
    (target / "tmp").symlink_to(outside, target_is_directory=True)
    os.utime(target / "tmp", (OLD, OLD), follow_symlinks=False)
    assert prune.main([str(target), "--apply"]) == 1
    assert (outside / "old").exists()
    assert "refused tmp: symlink" in capsys.readouterr().out


@pytest.mark.slow
def test_act_refuses_a_path_outside_the_target(tmp_path, capsys):
    target = tmp_path / ".agent-local"
    target.mkdir()
    stray = make(tmp_path, "stray.log", OLD)
    assert prune.act(target, [prune.Entry(stray, "log", 40)], 14) == 1
    assert stray.exists()
    assert "outside the target directory" in capsys.readouterr().out


@pytest.mark.slow
def test_act_skips_an_entry_touched_after_the_dry_run(tmp_path, capsys):
    target = tmp_path / ".agent-local"
    target.mkdir()
    path = make(target, "a.log", OLD)
    entry = prune.plan(target, 14)["remove"][0]
    os.utime(path, None)
    assert prune.act(target, [entry], 14) == 1
    assert path.exists()
    assert "changed since the dry run" in capsys.readouterr().out


@pytest.mark.slow
def test_an_unreadable_scratch_dir_is_refused_and_the_run_continues(tmp_path, capsys):
    target = build(tmp_path)
    locked = target / "herdr-locked"
    (locked / "inner").mkdir(parents=True)
    (locked / "inner" / "f").write_text("x")
    for path in (locked / "inner" / "f", locked / "inner", locked):
        os.utime(path, (OLD, OLD))
    locked.chmod(0o500)
    (locked / "inner").chmod(0o000)
    try:
        assert prune.main([str(target), "--apply"]) == 1
        assert "refused herdr-locked" in capsys.readouterr().out
        assert not (target / "a.log").exists()  # entries after the locked one still ran
    finally:
        (locked / "inner").chmod(0o700)
        locked.chmod(0o700)
