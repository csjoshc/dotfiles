"""side_pane.py coverage the shell-level suite does not reach through side-pane.sh:
the selector parser's arg shapes (the end-to-end fake only stages one command), the
managed-merge translation and the gh-failure refusal (its fake gh always exits 0). Pure: _run is patched."""

import importlib.util
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "skills" / "shared" / "scripts"))
import side_pane  # noqa: E402

pytestmark = pytest.mark.pure


def ok(stdout=""):
    return subprocess.CompletedProcess([], 0, stdout, "")


def test_stage_translates_merge_to_managed_command():
    command = side_pane.managed_command("gh pr merge 350 --repo csjoshc/dotfiles --merge")
    assert command == f"python3 {side_pane.MANAGED} merge 350 --repo csjoshc/dotfiles"
    assert "gh pr merge" not in command


def test_stage_refuses_a_merge_that_would_land_another_commit():
    with pytest.raises(ValueError, match="--squash"):
        side_pane.managed_command("gh pr merge 350 --squash --delete-branch")


def gate_reason(command: str) -> str | None:
    """merge-gate.py's answer for an agent running `command`, in process so no hook is started."""
    path = Path(__file__).resolve().parents[2] / "skills" / "hooks" / "merge-gate.py"
    spec = importlib.util.spec_from_file_location("merge_gate", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.reason({"tool_name": "Bash", "tool_input": {"command": command}, "cwd": str(Path.cwd())})


def test_managed_merge_keeps_agent_merge_gate():
    assert gate_reason("python3 /x/skills/shared/scripts/managed_merge.py merge 350 --repo o/r") == "managed merge"
    # The user's staged line is the whole command, and staging it is all an agent may do.
    staged = "~/dotfiles/skills/shared/scripts/side-pane.sh stage 'python3 /x/managed_merge.py merge 350'"
    assert gate_reason(staged) is None


def test_selector_picks_first_bare_word_and_repo_pair():
    assert side_pane.selector("gh pr merge 350 --repo csjoshc/dotfiles --merge") == [
        "350", "--repo", "csjoshc/dotfiles"]
    assert side_pane.selector("gh pr merge -R csjoshc/dotfiles") == ["-R", "csjoshc/dotfiles"]
    assert side_pane.selector("gh pr merge --squash --delete-branch") == []


@pytest.mark.slow
def test_mergeable_unknown_retries_five_times_then_refuses(monkeypatch, capsys):
    seen = []

    def run(args):
        seen.append(args)
        return ok("UNKNOWN\n")

    monkeypatch.setattr(side_pane, "_run", run)
    monkeypatch.setattr(side_pane.time, "sleep", lambda _s: None)
    assert side_pane.mergeable("gh pr merge 350") == 1
    assert len(seen) == 5
    assert "could not prove" in capsys.readouterr().err


@pytest.mark.slow
def test_mergeable_gh_failure_refuses(monkeypatch, capsys):
    monkeypatch.setattr(side_pane, "_run", lambda _a: subprocess.CompletedProcess([], 1, "", "boom"))
    assert side_pane.mergeable("gh pr merge 350") == 1
    assert "could not prove" in capsys.readouterr().err
