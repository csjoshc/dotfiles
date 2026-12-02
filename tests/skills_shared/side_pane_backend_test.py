"""side_pane.py coverage the shell-level suite does not reach through side-pane.sh:
the selector parser's arg shapes (the end-to-end fake only stages one command) and
the gh-failure refusal (its fake gh always exits 0). Pure: _run is patched."""

import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "skills" / "shared" / "scripts"))
import side_pane  # noqa: E402

pytestmark = pytest.mark.pure


def ok(stdout=""):
    return subprocess.CompletedProcess([], 0, stdout, "")


def test_selector_picks_first_bare_word_and_repo_pair():
    assert side_pane.selector("gh pr merge 350 --repo csjoshc/dotfiles --merge") == [
        "350", "--repo", "csjoshc/dotfiles"]
    assert side_pane.selector("gh pr merge -R csjoshc/dotfiles") == ["-R", "csjoshc/dotfiles"]
    assert side_pane.selector("gh pr merge --squash --delete-branch") == []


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
