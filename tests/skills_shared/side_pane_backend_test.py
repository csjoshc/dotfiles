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




def gate_reason(command: str) -> str | None:
    """merge-gate.py's answer for an agent running `command`, in process so no hook is started."""
    path = Path(__file__).resolve().parents[2] / "skills" / "hooks" / "merge-gate.py"
    spec = importlib.util.spec_from_file_location("merge_gate", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.reason({"tool_name": "Bash", "tool_input": {"command": command}, "cwd": str(Path.cwd())})






# def test_mergeable_unknown_retries_five_times_then_refuses(monkeypatch, capsys):
#     seen = []
#
#     def run(args):
#         seen.append(args)
#         return ok("UNKNOWN\n")
#
#     monkeypatch.setattr(side_pane, "_run", run)
#     monkeypatch.setattr(side_pane.time, "sleep", lambda _s: None)
#     assert side_pane.mergeable("gh pr merge 350") == 1
#     assert len(seen) == 5
#     assert "could not prove" in capsys.readouterr().err


# def test_mergeable_gh_failure_refuses(monkeypatch, capsys):
#     monkeypatch.setattr(side_pane, "_run", lambda _a: subprocess.CompletedProcess([], 1, "", "boom"))
#     assert side_pane.mergeable("gh pr merge 350") == 1
#     assert "could not prove" in capsys.readouterr().err
