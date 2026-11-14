"""The side_pane.py backends: mergeable arg parsing/retry and the rex split/send path.
Pure: subprocess.run is patched, nothing starts."""

import os
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "skills" / "shared" / "scripts"))
import side_pane  # noqa: E402

pytestmark = pytest.mark.pure


def ok(stdout="", args=None):
    return subprocess.CompletedProcess(args or [], 0, stdout, "")


def fail(stderr="", code=3):
    return subprocess.CompletedProcess([], code, "", stderr)


def test_selector_picks_first_bare_word_and_repo_pair():
    assert side_pane.selector("gh pr merge 350 --repo csjoshc/dotfiles --merge") == [
        "350", "--repo", "csjoshc/dotfiles"]
    assert side_pane.selector("gh pr merge -R csjoshc/dotfiles") == ["-R", "csjoshc/dotfiles"]
    assert side_pane.selector("gh pr merge --squash --delete-branch") == []


def test_mergeable_passes_on_mergeable(monkeypatch):
    monkeypatch.setattr(side_pane, "_run", lambda _a: ok("MERGEABLE\n"))
    assert side_pane.mergeable("gh pr merge 350") == 0


def test_mergeable_conflicting_fails(monkeypatch, capsys):
    monkeypatch.setattr(side_pane, "_run", lambda _a: ok("CONFLICTING\n"))
    assert side_pane.mergeable("gh pr merge 350") == 1
    assert "merge conflicts" in capsys.readouterr().err


def test_mergeable_unknown_retries_then_refuses(monkeypatch, capsys):
    seen = []

    def run(args):
        seen.append(args)
        return ok("UNKNOWN\n")

    monkeypatch.setattr(side_pane, "_run", run)
    monkeypatch.setattr(side_pane.time, "sleep", lambda _s: None)
    assert side_pane.mergeable("gh pr merge 350") == 1
    assert len(seen) == 5
    assert "could not prove" in capsys.readouterr().err


def test_mergeable_gh_failure_refuses(monkeypatch, capsys):
    monkeypatch.setattr(side_pane, "_run", lambda _a: fail("boom", 1))
    assert side_pane.mergeable("gh pr merge 350") == 1
    assert "could not prove" in capsys.readouterr().err


REPLY = '{"anchor_id": "block:aaa", "block_ids": ["block:bbb"], "revision": 2}'


def test_rex_run_splits_and_names_the_pane(monkeypatch, capsys):
    monkeypatch.setenv("REX_SESSION", "sess1")
    monkeypatch.setenv("REX_BLOCK", "block:aaa")
    seen = []

    def run(args):
        seen.append(args)
        return ok(REPLY)

    monkeypatch.setattr(side_pane, "_run", run)
    monkeypatch.setenv("SHELL", "/bin/sh")
    assert side_pane.rex("run", "echo hi") == 0
    assert seen == [[
        "rex", "split", "-s", "sess1", "-b", "block:aaa", "--split=right", "--ratio", "50",
        "--focus=false", "--cwd", os.getcwd(), "--json",
        "--", "/bin/sh", "-lc", "echo hi; exec /bin/sh"]]
    assert "side-pane: Rex pane block:bbb (run)" in capsys.readouterr().out


def test_rex_no_block_id_fails(monkeypatch, capsys):
    monkeypatch.setenv("REX_SESSION", "s")
    monkeypatch.setenv("REX_BLOCK", "block:aaa")
    monkeypatch.setattr(side_pane, "_run", lambda _a: ok('{"block_ids": []}'))
    assert side_pane.rex("stage", "echo hi") == 1
    assert "no block id" in capsys.readouterr().err


def test_rex_stage_polls_then_sends(monkeypatch):
    monkeypatch.setenv("REX_SESSION", "sess1")
    monkeypatch.setenv("REX_BLOCK", "block:aaa")
    seen = []
    captures = iter(["Last login: Wed on ttys1\n", "Last login: Wed on ttys1\n$ \n"])

    def run(args):
        seen.append(args)
        if args[1] == "capture":
            return ok(next(captures))
        return ok(REPLY)

    monkeypatch.setattr(side_pane, "_run", run)
    monkeypatch.setattr(side_pane.time, "sleep", lambda _s: None)
    assert side_pane.rex("stage", "gh pr merge 350") == 0
    assert seen[0][1] == "split"
    assert seen[1:3] == [["rex", "capture", "-s", "sess1", "-b", "block:bbb", "--trim"]] * 2
    assert seen[3] == ["rex", "send", "-s", "sess1", "-b", "block:bbb", "--", "gh pr merge 350"]


def test_rex_split_failure_relays_stderr(monkeypatch, capsys):
    monkeypatch.setenv("REX_SESSION", "s")
    monkeypatch.setenv("REX_BLOCK", "block:aaa")
    monkeypatch.setattr(side_pane, "_run", lambda _a: fail("Error: block target not found\n"))
    assert side_pane.rex("run", "echo hi") == 1
    err = capsys.readouterr().err
    assert "block target not found" in err
    assert "run this yourself" in err
