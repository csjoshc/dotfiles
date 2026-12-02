import importlib.util
import json
import os
import subprocess
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
HUNG = 120  # only a bound for a hung child; a loaded host outran the 20 s and 30 s that were here
spec = importlib.util.spec_from_file_location("golden", HERE / "golden.py")
assert spec and spec.loader
golden = importlib.util.module_from_spec(spec)
spec.loader.exec_module(golden)


@pytest.fixture
def git_environment(monkeypatch, tmp_path):
    monkeypatch.setattr(golden, "source", lambda: {
        "root": str(golden.SKILLS.parent), "commit": "a" * 40, "state": "b" * 40,
    })
    for key in list(os.environ):
        if key.startswith("GIT_"):
            monkeypatch.delenv(key)
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("XDG_STATE_HOME", str(home / "state"))
    for name in ("GIT_AUTHOR_NAME", "GIT_COMMITTER_NAME"):
        monkeypatch.setenv(name, "Fixture Test")
    for name in ("GIT_AUTHOR_EMAIL", "GIT_COMMITTER_EMAIL"):
        monkeypatch.setenv(name, "fixture@example.invalid")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(tmp_path / "no-global-config"))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")


def git(path, *args):
    return subprocess.check_output(["git", "-C", str(path), *args], text=True).strip()


@pytest.mark.slow
def test_prepare_produces_two_fresh_isolated_drives_without_overwriting(git_environment, tmp_path):
    root = tmp_path / "trial with spaces"
    manifest = golden.prepare(root)
    assert json.loads((root / "run.json").read_text()) == manifest
    assert manifest["source"]["commit"]
    prompt = (root / "orchestrator.txt").read_text()
    assert str(root) in prompt and "@RUN" not in prompt and "@SKILLS" not in prompt
    assert f"baseline.sh '{root}' once." in prompt
    preflight = prompt.split("PREFLIGHT AND APPROVAL\n", 1)[1].split("\nPREPARATION", 1)[0]
    assert "native subagent tools are available in this session" in preflight
    assert f"Scope approvals to {root}/digest and {root}/recovery." in preflight
    assert "Reuse explicit approval already given for these same commands and paths; do not ask again." in preflight
    assert "Do not run uv, install packages or run the repository regression suites during this trial." in preflight
    blocked = prompt.split("BLOCKED RUNS\n", 1)[1].split("\nFINAL EVIDENCE", 1)[0]
    assert f"Run golden.py check '{root}'" in blocked
    assert "approval wait" in blocked
    assert "Never report unexecuted scenarios as passing." in blocked
    for case, ids in (("digest", {"T1", "T2", "T3", "T4", "T5", "G"}), ("recovery", {"A", "B", "C", "G"})):
        repo = root / case
        feature = repo / f".worktrees/{case}-feature"
        assert git(repo, "branch", "--show-current") == "main"
        assert git(feature, "branch", "--show-current") == f"feat/{case}"
        assert git(feature, "rev-parse", "HEAD") == manifest["cases"][case]["base"]
        assert not git(feature, "status", "--porcelain")
        assert {p.stem for p in (repo / ".agent-local/tickets").glob("*.md")} == ids
        assert all("Stage: NEW" in p.read_text() for p in (repo / ".agent-local/tickets").glob("*.md"))
        assert not (repo / f".agent-local/plan/{case}/reports/baseline.log").exists()
    before = (root / "run.json").read_bytes()
    with pytest.raises((FileExistsError, ValueError)):
        golden.prepare(root)
    assert (root / "run.json").read_bytes() == before
    refusal = golden.refusal(root)
    assert refusal["passed"] and refusal["before"] == refusal["after"]










