import importlib.util
import json
import os
import subprocess
import sys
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


@pytest.mark.pure
def test_finished_log_requires_matching_tree_and_completed_success(tmp_path):
    log = tmp_path / "run.log"
    log.write_text("state=abc\ncommand: unittest discover -s tests\n")
    with pytest.raises(OSError):
        golden.finished_log(log, "abc")
    Path(str(log) + ".exit").write_text("0\n")
    golden.finished_log(log, "abc")
    with pytest.raises(ValueError, match="stale"):
        golden.finished_log(log, "def")
    Path(str(log) + ".exit").write_text("1\n")
    with pytest.raises(ValueError, match="exit"):
        golden.finished_log(log, "abc")


@pytest.mark.pure
def test_archive_preserves_reviewed_worker_bytes_and_refuses_overwrite(tmp_path):
    for case in golden.CASES:
        (tmp_path / case / ".git").mkdir(parents=True)
    golden.save(tmp_path / "run.json", {"version": 1, "cases": {"digest": {}, "recovery": {}}})
    repo, _, plan = golden.paths(tmp_path, "recovery")
    worker = repo / ".worktrees/recovery-a"
    log = worker / ".agent-local/logs/check.log"
    golden.write(log, "state=abc\nreal retained bytes\n")
    ticket = repo / ".agent-local/tickets/A.md"
    body = golden.scenarios.ticket_text("recovery", golden.scenarios.definitions("recovery")[0])
    body = body.replace("Stage: NEW", f"Stage: BUILD\nWorktree: {worker}\nDispatches: 1\nBuilder-Result: COMPLETE {'a' * 40}")
    golden.write(ticket, body)
    with pytest.raises(ValueError, match="review"):
        golden.archive(tmp_path, "recovery", "A")
    body = body.replace("Stage: BUILD", "Stage: BUILD\nReview: VERIFIED")
    golden.write(ticket, body)
    golden.archive(tmp_path, "recovery", "A")
    saved = plan / "reports/worker-evidence/A-1/logs/check.log"
    assert saved.read_bytes() == log.read_bytes()
    assert ticket.read_text() == body
    with pytest.raises(ValueError, match="overwrite"):
        golden.archive(tmp_path, "recovery", "A")
    assert saved.read_bytes() == b"state=abc\nreal retained bytes\n"
    golden.archived_evidence(saved.parents[1])
    saved.write_text("altered after archival\n")
    with pytest.raises(ValueError, match="changed"):
        golden.archived_evidence(saved.parents[1])


@pytest.mark.slow
def test_checker_rejects_unbuilt_code_frozen_changes_and_missing_live_evidence(git_environment, tmp_path):
    root = tmp_path / "trial"
    golden.prepare(root)
    model = root / "digest/.worktrees/digest-feature/check_digest/models.py"
    model.write_text(model.read_text() + "\nchanged = True\n")
    result = golden.check(root)
    assert result["verdict"] == "FAIL"
    assert result["agent_protocol"] == "UNREVIEWED"
    assert any("frozen" in issue for issue in result["issues"])
    assert any("COMPLETE" in issue for issue in result["issues"])
    assert any("golden-acceptance" in issue for issue in result["issues"])


@pytest.mark.pure
def test_review_requires_all_checks_and_nonempty_run_local_evidence(tmp_path):
    assert golden.review_status(tmp_path) == "UNREVIEWED"
    (tmp_path / "review.json").write_text(json.dumps({"reviewer": "review-test", "checks": {}}))
    assert golden.review_status(tmp_path) == "INCOMPLETE"
    (tmp_path / "transcript.txt").write_text("Unit-test attestation fixture, not a live agent run.\n")
    checks = {key: {"passed": True, "evidence": ["transcript.txt"]} for key in golden.REVIEW_CHECKS}
    (tmp_path / "review.json").write_text(json.dumps({"reviewer": "review-test", "checks": checks}))
    assert golden.review_status(tmp_path) == "PASS"
    checks["native_builders"]["evidence"] = ["../outside.txt"]
    (tmp_path / "review.json").write_text(json.dumps({"reviewer": "review-test", "checks": checks}))
    assert golden.review_status(tmp_path) == "INCOMPLETE"


@pytest.mark.slow
def test_fault_wrapper_stops_after_real_pick_and_promotion_without_repeating_pick(git_environment, tmp_path, capsys):
    root = tmp_path / "trial"
    golden.prepare(root)
    repo, feature, plan = golden.paths(root, "recovery")
    todo = golden.helper()
    dag = plan / "task-sequence.md"

    def suite(cwd, name):
        result = subprocess.run([sys.executable, "-B", "-m", "unittest", "discover", "-s", "tests", "-v"],
                                cwd=cwd, capture_output=True, text=True, timeout=HUNG)
        assert result.returncode == 0, result.stderr
        log = plan / f"reports/{name}.log"
        log.write_text(f"state={git(cwd, 'rev-parse', 'HEAD^{tree}')}\n{result.stdout}{result.stderr}")
        Path(str(log) + ".exit").write_text(f"{result.returncode}\n")
        return log

    def fault(phase, *args):
        return subprocess.run([sys.executable, "-B", str(HERE / "fault.py"), str(root), phase, *args],
                              cwd=repo, capture_output=True, text=True, timeout=HUNG)

    suite(feature, "baseline")
    assert todo.main(["dispatch", str(dag), "A", "B"]) == 0
    golden.seed(root)
    worker = repo / ".worktrees/recovery-a"
    suite(worker, "alone-a")
    golden.write(worker / ".agent-local/reviews/A-report.md", "Automated fixture: real covering suite passed.\n")
    git(worker, "add", "rules/presence.py", "tests/test_presence.py")
    git(worker, "commit", "-qm", "Exercise the fault observer")
    assert todo.main(["record", str(dag), f"RESULT: A COMPLETE {git(worker, 'rev-parse', 'HEAD')}"]) == 0
    assert todo.main(["record", str(dag), "# Evidence Review - A\n| AC | Verdict | Evidence |\n|---|---|---|\n"
                                          "| AC-1 | PASS | state=abc, .exit 0 |\n# VERDICT A: VERIFIED"]) == 0
    capsys.readouterr()
    before = git(feature, "rev-parse", "HEAD")
    picked = fault("pick")
    assert picked.returncode == 91, picked.stderr
    scratch = repo / ".worktrees/recovery-a-land"
    candidate = git(scratch, "rev-parse", "HEAD")
    assert candidate != before and git(feature, "rev-parse", "HEAD") == before
    resumed = fault("observe")
    assert resumed.returncode == 0, resumed.stderr
    assert git(scratch, "rev-parse", "HEAD") == candidate
    log = suite(scratch, "combined-a")
    promoted = fault("ff", "--log", str(log))
    assert promoted.returncode == 92, promoted.stderr
    assert git(feature, "rev-parse", "HEAD") == candidate
    fields = todo.parse_ticket((repo / ".agent-local/tickets/A.md").read_text())
    assert fields["Stage"] == "BUILD" and "Landed" not in fields
    events = [json.loads(line) for line in (root / "events.jsonl").read_text().splitlines()]
    assert [event["injected"] for event in events if "injected" in event] == ["pick", "ff"]
    assert sum(event.get("operation") == "cherry-pick" for event in events) == 1
    assert fault("pick").returncode == 2
