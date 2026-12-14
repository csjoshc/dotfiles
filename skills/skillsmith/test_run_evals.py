"""run_evals.py: a failed or empty model run never passes, however plausible the parsed output looks."""

import importlib.util
import json
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parent / "scripts" / "run_evals.py"
spec = importlib.util.spec_from_file_location("run_evals", SCRIPT)
assert spec is not None and spec.loader is not None
run_evals = importlib.util.module_from_spec(spec)
spec.loader.exec_module(run_evals)


def stream(*events):
    return "".join(json.dumps(event) + "\n" for event in events)


RESULT = {"type": "result", "result": "done"}
INVOKED = {"type": "assistant", "message": {"content": [
    {"type": "tool_use", "name": "Skill", "input": {"skill": "stop-slop"}}]}}


def fake_run(monkeypatch, tmp_path, stdout, returncode=0, stderr=""):
    monkeypatch.setattr(run_evals, "init_git", lambda run_dir: None)
    done = subprocess.CompletedProcess(args=["claude"], returncode=returncode, stdout=stdout, stderr=stderr)
    monkeypatch.setattr(run_evals, "claude", lambda *args, **given: done)
    runs = tmp_path / "runs"
    runs.mkdir()
    return run_evals.run_case(
        "stop-slop", {"id": "case", "type": "trigger", "prompt": "p", "should_trigger": False},
        False, Path("unused-evals"), runs, None, None)


@pytest.mark.pure
def test_a_nonzero_model_exit_fails_even_when_triggered_correctly(monkeypatch, tmp_path):
    result = fake_run(monkeypatch, tmp_path, stream(INVOKED, RESULT), returncode=3, stderr="boom")
    assert result["pass"] is False
    assert "exit=3" in result["detail"]


@pytest.mark.pure
def test_an_empty_or_malformed_run_fails_even_when_not_triggered(monkeypatch, tmp_path):
    result = fake_run(monkeypatch, tmp_path, "not json\n")
    assert result["pass"] is False
    assert "no result" in result["detail"]


@pytest.mark.pure
def test_a_completed_run_with_no_invocation_passes_a_negative_case(monkeypatch, tmp_path):
    result = fake_run(monkeypatch, tmp_path, stream(RESULT))
    assert result == {"pass": True, "detail": "invoked=False"}


def behavior_run(monkeypatch, tmp_path, output, check_cmd):
    """A behavior case whose judge passes; only the deterministic check on output.txt decides."""
    monkeypatch.setattr(run_evals, "init_git", lambda run_dir: None)
    done = subprocess.CompletedProcess(
        args=["claude"], returncode=0,
        stdout=stream({"type": "result", "result": output}), stderr="")
    monkeypatch.setattr(run_evals, "claude", lambda *args, **given: done)
    monkeypatch.setattr(run_evals, "judge", lambda *args: (True, [{"n": 1, "pass": True}]))
    runs = tmp_path / "runs"
    runs.mkdir(parents=True, exist_ok=True)
    case = {"id": "teach-back", "type": "behavior", "prompt": "p",
            "expected_behavior": ["asks one prediction question and waits"],
            "check": {"cmd": check_cmd, "expect_exit": 0}}
    return run_evals.run_case("cleanup", case, True, Path("unused-evals"), runs, None, None)


def shipped_teach_back_cmd():
    """The cleanup case's own check command, so the test grades what a live eval run grades."""
    spec = json.loads((Path(__file__).resolve().parent.parent / "cleanup" / "evals" / "evals.json").read_text())
    (case,) = [c for c in spec["cases"] if c["id"] == "coherence-teach-back-first-response"]
    assert "first_response_only" not in case
    return case["check"]["cmd"]


def test_the_shipped_teach_back_check_fails_a_revealing_first_response(monkeypatch, tmp_path):
    # Not pure: run_case executes the case's check command against output.txt, as a live eval run does.
    # The revealing sample keeps exactly one "?" so only the reveal wording can fail it.
    cmd = shipped_teach_back_cmd()
    asked = behavior_run(monkeypatch, tmp_path / "asked", "What would you predict happens next?", cmd)
    revealed = behavior_run(monkeypatch, tmp_path / "revealed",
                            "What would you predict happens?\nHere is the mechanism: the full report follows.",
                            cmd)
    assert asked["pass"] is True, asked
    assert revealed["pass"] is False and "check=FAIL" in revealed["detail"]


@pytest.mark.pure
def test_a_completed_run_with_an_invocation_passes_a_positive_case(monkeypatch, tmp_path):
    monkeypatch.setattr(run_evals, "init_git", lambda run_dir: None)
    done = subprocess.CompletedProcess(args=["claude"], returncode=0, stdout=stream(INVOKED, RESULT), stderr="")
    monkeypatch.setattr(run_evals, "claude", lambda *args, **given: done)
    runs = tmp_path / "runs"
    runs.mkdir()
    result = run_evals.run_case(
        "stop-slop", {"id": "case", "type": "trigger", "prompt": "p", "should_trigger": True},
        False, Path("unused-evals"), runs, None, None)
    assert result == {"pass": True, "detail": "invoked=True"}
