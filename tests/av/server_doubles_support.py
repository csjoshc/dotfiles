"""The doubles for server and route tests: a board's page file (board_page), a tracker's Bd for a step, and Gh's
pull tracking. The request helpers are in server_support.py.

The listeners that answer are the `servers` fixture's, in conftest.py. act, board, passkey, pulls and runs are
imported where they are used.
"""

import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent / "fixtures" / "webauthn"))
import make_fixtures
from fake_bd import answer_reads, answer_writes


def board_page(project: Path) -> Path:
    """The file a project's board is written to, holding a page: `av board` writes it there."""
    from avlib.board import paths

    path = paths.page_path(project)
    path.parent.mkdir(parents=True)
    path.write_text("<html><body><p>The board.</p></body></html>")
    return path


class Bd:
    """A project's tracker for a step: one bead, `p-1`, and every call the runner got."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.calls: list[tuple[Path, list[str]]] = []
        self.answer = (0, "claimed p-1\n")
        # contract: av/avlib/tracker.py, read(project, *args) -> str | None: bd's output, here of `bd export`.
        # It answers nothing else, so the refresh a step makes finds no tracker and leaves the test's page.
        exported = json.dumps({"_type": "issue", "id": "p-1"}) + "\n"
        answer_reads(monkeypatch, lambda project, *args: exported if args == ("export",) else None)
        # contract: av/avlib/tracker.py, run(project, argv) -> (exit status, what bd printed).
        answer_writes(monkeypatch, self.run)

    def run(self, project: Path, argv: list[str]) -> tuple[int, str]:
        self.calls.append((project, argv))
        return self.answer


STEP = {"verb": "reclaim", "bead": "p-1"}


HEAD = "5f2c1e0d9b8a7c6d5e4f3a2b1c0d9e8f7a6b5c4d"


class Gh:
    """A project whose tracker holds `p-1`, tracking pull 7, with gh and git as act reaches them: `reads` is
    the numbers gh was asked to show, `calls` every call the runner got. Every check of a merge holds, and
    the project is no git checkout, so nothing is fast-forwarded after one (act_landing_test.py has the rest).
    Given a `run` (the bead's metadata), `p-1` was started from the board and has no ref: gh lists pull 7
    on its run's branch, and the git calls of its worktree's teardown reach the same runner."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch, run: dict | None = None) -> None:
        from avlib import passkey, pulls, runs
        from avlib.act import landing, press

        self.calls: list[tuple[Path, list[str]]] = []
        self.reads: list[int] = []
        self.pull = {
            "number": 7,
            "title": "Add <b>the</b> thing",
            "state": "OPEN",
            "isDraft": False,
            "mergeable": "MERGEABLE",
            "baseRefName": "main",
            "headRefOid": HEAD,
            "url": "https://github.com/o/r/pull/7",
        }
        bead = {"_type": "issue", "id": "p-1", **({"metadata": run} if run else {"external_ref": "gh-7"})}
        if run:
            listed = [{"number": 7, "state": "OPEN", "isDraft": False, "url": self.pull["url"], "title": "t", "headRefName": run["av_branch"]}]
            # contract: av/avlib/pulls.py, _gh(project) -> str | None: what `gh pr list` printed.
            monkeypatch.setattr(pulls, "_gh", lambda project: json.dumps(listed))
            # contract: av/avlib/runs.py, _run(cwd, argv, timeout) -> (exit status, what the call printed): its git calls.
            monkeypatch.setattr(runs, "_run", self.run)
            # The run record's bd calls.
            answer_writes(monkeypatch, lambda project, argv: self.run(project, argv, 0))
        # contract: av/avlib/tracker.py, read(project, *args) -> str | None: bd's output, here of `bd export`.
        # It answers nothing else, so the refresh a merge makes finds no tracker and asks gh for no list.
        answer_reads(monkeypatch, lambda project, *args: json.dumps(bead) + "\n" if args == ("export",) else None)
        # contract: av/avlib/pulls.py, _view(project, number) -> str | None: what `gh pr view` printed.
        monkeypatch.setattr(pulls, "_view", self.view)
        # contract: av/avlib/act/press.py, call(project, argv, timeout) -> (exit status, what the call printed).
        monkeypatch.setattr(press, "call", self.run)
        # contract: lib/tools/managed_merge.py, merge(project, pr, base, head, repo) -> Result:
        # the one gh merge call, answered by the same runner as act's own calls.
        monkeypatch.setattr(landing.managed_merge, "merge", self.managed_merge)
        # The owner's passkey is the fixtures' test key, registered for the passkey window's origin: what
        # each check of a passkey decides is passkey_test.py's and act_landing_test.py's.
        self.count = 0
        ticket = passkey.challenge("register")["publicKey"]["challenge"]
        assert passkey.register(make_fixtures.registration(ticket, origin=passkey.origin()), passkey.origin()) == ""

    def managed_merge(self, project: Path, pr: str, base: str | None = None, head: str | None = None,
                      repo: str | None = None) -> SimpleNamespace:
        status, said = self.run(project, ["gh", "pr", "merge", pr, "--merge", "--match-head-commit", head or ""], 60)
        return SimpleNamespace(merged=status == 0, said=said.strip())

    def confirm(self, signed: str, answer: object = "owner", repo: str | None = None) -> dict:
        """What the panel's Confirm posts after its read of the pull, with `answer` handed to the passkey
        window's challenge first: the owner's assertion unless a test says otherwise (None hands nothing).
        `repo` is the key the one board names the project by, on the hub page's posts."""
        from server_support import own_host, page, window
        named = {"repo": repo} if repo else {}
        ticket = json.loads(page("POST", f"/p/{signed}/pull", {"bead": "p-1", **named}, own_host(signed))[2])["passkey"]["ticket"]
        if answer == "owner":
            from avlib import passkey

            self.count += 1
            answer = make_fixtures.assertion(ticket, origin=passkey.origin(), count=self.count)
        if answer is not None:
            assert window("POST", ticket, answer)[0] == 200
        return {**CONFIRM, "ticket": ticket, **named}

    def view(self, project: Path, number: int) -> str:
        self.reads.append(number)
        return json.dumps(self.pull)

    def run(self, project: Path, argv: list[str], timeout: float) -> tuple[int, str]:
        self.calls.append((project, argv))
        if argv[:3] == ["git", "worktree", "list"]:
            return 128, "fatal: not a git repository\n"
        return 0, "merged it\n" if argv[0] == "gh" else ""

    def merges(self) -> list[tuple[Path, list[str]]]:
        return [(project, argv) for project, argv in self.calls if argv[0] == "gh"]


CONFIRM = {"bead": "p-1", "number": 7}
