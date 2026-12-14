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
