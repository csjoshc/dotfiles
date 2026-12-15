"""auto-retain: the self-enforcing retention queue at the catch-up moments and its `--auto` rule."""

# ruff: noqa: F401, F811 - fixtures are imported for pytest to discover, and a test may shadow one

import subprocess
import sys
from pathlib import Path

import pytest
from impact_support import addressed_name, impact, make_records, repo, store_for  # noqa: F401


def test_auto_retain_queues_retention_behind_the_catch_up(repo, monkeypatch):
    # catch-up is the self-enforcing moment: retention is queued in the same serial class, from any
    # checkout, so the store bounds itself without a manual run.
    seen = []

    def fake_start(root):
        seen.append(root)
        return repo / "retain.log"

    monkeypatch.setattr(impact, "start_retain", fake_start)
    monkeypatch.setattr(impact, "primary", lambda root: False)
    monkeypatch.setattr(impact, "stale_units", lambda root: {})
    assert impact.catch_up(repo) == 0
    assert seen == [repo]
    monkeypatch.setattr(impact, "start_retain", lambda root: None)
    assert impact.catch_up(repo) == 0


@pytest.mark.pure
def test_retention_launch_carries_the_host_wide_serial_class(tmp_path, monkeypatch):
    seen = []

    def fake_run(argv, **kwargs):
        seen.append(list(argv))
        return subprocess.CompletedProcess(argv, 0, stdout=f"longrun: started retain log={tmp_path / 'job.log'}\n",
                                           stderr="")

    monkeypatch.setattr(impact.subprocess, "run", fake_run)
    assert impact.start_retain(tmp_path) == tmp_path / "job.log"
    [argv] = seen
    assert argv == [str(impact.LONGRUN), "start", "retain", "--serial", "impact:2", "--", sys.executable, "-B",
                    str(Path(impact.__file__).resolve()), "retain", "--auto"]


def test_auto_retain_applies_only_over_the_limit(repo, tmp_path, monkeypatch):
    """--auto is the self-enforcing path: apply over the configured limit, one line otherwise."""
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    store = store_for(repo)
    make_records(store, addressed_name(store), 1, "keep-")
    (store.kept / "names" / "unused").write_text("old")
    over = impact.Store(repo, {**store.config, "store": {"max_bytes": 1}})
    lines = over.retain(auto=True)
    assert not (store.kept / "names" / "unused").exists(), lines
    assert any(line.startswith("retain: archived") for line in lines), lines
    (store.kept / "names" / "unused2").write_text("old")
    under = impact.Store(repo, {**store.config, "store": {"max_bytes": 10**12}})
    lines = under.retain(auto=True)
    assert (store.kept / "names" / "unused2").exists()
    assert len(lines) == 1 and "within the" in lines[0], lines
