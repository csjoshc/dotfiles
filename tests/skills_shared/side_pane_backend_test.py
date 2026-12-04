"""side_pane.py coverage the shell-level suite does not reach through side-pane.sh:
the selector parser's arg shapes (the end-to-end fake only stages one command), the
managed-merge translation and the gh-failure refusal (its fake gh always exits 0). Pure: _run is patched."""

import importlib.util
import json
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


REX_SESSION = "session:01a1cd2a-0000-7000-8000-000000000001"
REX_ORIGIN = "block:01a1cd2a-0000-7000-8000-000000000002"
REX_NEW = "block:01a1cd2a-d6ae-792f-8ea2-a7b1d15b1467"


def split_reply(block_ids=(REX_NEW,)):
    return ok(json.dumps({"anchor_id": REX_ORIGIN, "block_ids": list(block_ids), "revision": 2}))


def rex_calls(monkeypatch, tmp_path, answer):
    """What side_pane.rex() hands _run, with the env and cwd a Rex pane gives it and `answer` replying."""
    monkeypatch.setenv("REX_SESSION", REX_SESSION)
    monkeypatch.setenv("REX_BLOCK", REX_ORIGIN)
    monkeypatch.delenv("SHELL", raising=False)
    monkeypatch.setattr(side_pane.time, "sleep", lambda _s: None)
    monkeypatch.chdir(tmp_path)
    calls: list[list[str]] = []

    def run(args):
        calls.append(args)
        return answer(args)

    monkeypatch.setattr(side_pane, "_run", run)
    return calls


def test_rex_run_splits_beside_the_callers_block(monkeypatch, tmp_path, capsys):
    calls = rex_calls(monkeypatch, tmp_path, lambda _a: split_reply())
    assert side_pane.rex("run", "echo hi") == 0
    assert calls == [["rex", "split", "-s", REX_SESSION, "-b", REX_ORIGIN, "--split=right", "--ratio", "50",
                      "--focus=false", "--cwd", str(tmp_path), "--json", "--", "/bin/sh", "-lc",
                      "echo hi; exec /bin/sh"]]
    assert capsys.readouterr().out == f"side-pane: Rex pane {REX_NEW} (run)\n"


def test_rex_stage_waits_for_the_prompt_then_sends_one_argument(monkeypatch, tmp_path, capsys):
    login = "Last login: Wed Nov 11 17:44:05 on ttys012\n"
    replies = {"capture": [login, "$ \n"]}

    def answer(args):
        if args[1] == "split":
            return split_reply()
        return ok(replies["capture"].pop(0)) if args[1] == "capture" else ok()

    calls = rex_calls(monkeypatch, tmp_path, answer)
    assert side_pane.rex("stage", "-n x && echo 'a  b'") == 0
    split, *polls, send = calls
    assert split[-3:] == ["--cwd", str(tmp_path), "--json"]
    # Two polls: the login line alone did not count as a prompt.
    assert polls == [["rex", "capture", "-s", REX_SESSION, "-b", REX_NEW, "--trim"]] * 2
    assert send == ["rex", "send", "-s", REX_SESSION, "-b", REX_NEW, "--", "-n x && echo 'a  b'"]
    assert capsys.readouterr().out == f"side-pane: Rex pane {REX_NEW} (stage)\n"


def test_rex_leaves_out_a_session_the_shell_did_not_keep(monkeypatch, tmp_path, capsys):
    # A harness shell can keep REX_BLOCK and lose REX_SESSION; rex finds it from the block.
    calls = rex_calls(monkeypatch, tmp_path, lambda _a: split_reply())
    monkeypatch.delenv("REX_SESSION")
    assert side_pane.rex("run", "echo hi") == 0
    assert calls[0][:3] == ["rex", "block", "inspect"]
    assert calls[1][:4] == ["rex", "split", "-b", REX_ORIGIN]
    assert capsys.readouterr().out == f"side-pane: Rex pane {REX_NEW} (run)\n"


def test_a_dead_block_is_not_used_as_the_anchor(monkeypatch, tmp_path):
    calls = rex_calls(monkeypatch, tmp_path, lambda _a: split_reply())
    monkeypatch.delenv("REX_SESSION")

    def answer(args):
        if args[1] == "block":
            return subprocess.CompletedProcess(args, 3, "", "block target not found\n")
        return split_reply()

    monkeypatch.setattr(side_pane, "_run", lambda args: calls.append(args) or answer(args))
    assert side_pane.rex("run", "echo hi") == 0
    assert calls[0][:3] == ["rex", "block", "inspect"]
    assert "-b" not in calls[1]


def test_rex_stage_without_a_session_polls_and_sends_by_block(monkeypatch, tmp_path):
    def answer(args):
        return split_reply() if args[1] == "split" else ok("$ \n" if args[1] == "capture" else "")

    calls = rex_calls(monkeypatch, tmp_path, answer)
    monkeypatch.delenv("REX_SESSION")
    assert side_pane.rex("stage", "echo hi") == 0
    assert calls[2] == ["rex", "capture", "-b", REX_NEW, "--trim"]
    assert calls[-1] == ["rex", "send", "-b", REX_NEW, "--", "echo hi"]


def test_rex_splits_the_focused_block_when_no_target_is_known(monkeypatch, tmp_path):
    # TERM_PROGRAM=rex with neither variable: rex's own focus decides, as it does for a bare `rex split`.
    calls = rex_calls(monkeypatch, tmp_path, lambda _a: split_reply())
    monkeypatch.delenv("REX_SESSION")
    monkeypatch.delenv("REX_BLOCK")
    assert side_pane.rex("run", "echo hi") == 0
    assert calls[0][:2] == ["rex", "split"]
    assert "-b" not in calls[0] and "-s" not in calls[0]


def test_a_failed_rex_split_prints_the_command(monkeypatch, tmp_path, capsys):
    calls = rex_calls(monkeypatch, tmp_path,
                      lambda args: subprocess.CompletedProcess(args, 3, "", "Error: block target not found\n"))
    assert side_pane.rex("stage", "echo hi") == 1
    out = capsys.readouterr()
    assert out.out == ""
    assert "block target not found" in out.err
    assert "rex split failed; run this yourself:\n  echo hi\n" in out.err
    assert calls == [["rex", "split", "-s", REX_SESSION, "-b", REX_ORIGIN, "--split=right", "--ratio", "50",
                      "--focus=false", "--cwd", str(tmp_path), "--json"]]


def test_the_anchor_block_is_never_taken_for_the_new_pane(monkeypatch, tmp_path, capsys):
    calls = rex_calls(monkeypatch, tmp_path, lambda _a: split_reply(block_ids=()))
    assert side_pane.rex("stage", "echo hi") == 1
    assert capsys.readouterr().err == "side-pane: rex split printed no block id; a pane may have opened\n"
    assert [call[1] for call in calls] == ["split"]
