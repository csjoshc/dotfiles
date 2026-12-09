"""`pulls`: the repo's pull requests as gh tells them, asked at most once a minute. Pure. The
pull-harness cases at the end read the snapshot a page renders for a waiting entry."""

import json
import os
import subprocess
from pathlib import Path

import pytest
from avlib import core, deliver, pulls, registry, threads

pytestmark = pytest.mark.pure

_LISTED = json.dumps(
    [
        {"number": 417, "state": "MERGED", "isDraft": False, "url": "https://github.com/o/r/pull/417", "title": "a"},
        {"number": 12, "state": "OPEN", "isDraft": True, "url": "https://github.com/o/r/pull/12", "title": "b"},
        {"number": 13, "state": "OPEN", "isDraft": False, "url": "https://github.com/o/r/pull/13", "title": "c"},
        {"number": 14, "state": "CLOSED", "isDraft": False, "url": "https://github.com/o/r/pull/14", "title": "d"},
    ]
)


def _gh(answer, calls):
    def run(project):
        calls.append(project)
        return answer

    return run


def test_a_ref_names_a_pull_request_only_as_gh_number():
    assert [pulls.number(ref) for ref in ("gh-417", "GH-12", "jira-9", "gh-x")] == [417, 12, None, None]
    assert [pulls.number(ref) for ref in ("", None, "gh-417-b", "xgh-4")] == [None] * 4


def test_gh_is_asked_at_most_once_a_minute(tmp_path: Path):
    cache, calls = tmp_path / "board" / ".pulls.json", list[Path]()
    first = pulls.read(tmp_path, cache, _gh(_LISTED, calls))
    assert pulls.read(tmp_path, cache, _gh("[]", calls)) == first and len(calls) == 1
    # A draft is a state of its own; the URL is gh's.
    assert first == {
        417: {"number": 417, "state": "merged", "url": "https://github.com/o/r/pull/417"},
        12: {"number": 12, "state": "draft", "url": "https://github.com/o/r/pull/12"},
        13: {"number": 13, "state": "open", "url": "https://github.com/o/r/pull/13"},
        14: {"number": 14, "state": "closed", "url": "https://github.com/o/r/pull/14"},
    }
    # Past the minute the file is stale and gh is asked again.
    old = cache.stat().st_mtime - 61
    os.utime(cache, (old, old))
    assert pulls.read(tmp_path, cache, _gh("[]", calls)) == {} and len(calls) == 2



def test_the_list_keeps_each_pulls_head_branch(tmp_path: Path):
    listed = [
        {"number": 30, "state": "OPEN", "isDraft": False, "url": "https://github.com/o/r/pull/30", "headRefName": "task/p-1"},
        # Not branch names: a leading dash, a space, a colon, not a string, none given. Each pull is kept by its number.
        {"number": 31, "state": "OPEN", "isDraft": False, "url": "https://github.com/o/r/pull/31", "headRefName": "-x"},
        {"number": 32, "state": "MERGED", "isDraft": False, "url": "https://github.com/o/r/pull/32", "headRefName": "a b"},
        {"number": 33, "state": "CLOSED", "isDraft": False, "url": "https://github.com/o/r/pull/33", "headRefName": "a:b"},
        {"number": 34, "state": "OPEN", "isDraft": True, "url": "https://github.com/o/r/pull/34", "headRefName": 7},
        {"number": 35, "state": "OPEN", "isDraft": False, "url": "https://github.com/o/r/pull/35"},
    ]
    read = pulls.read(tmp_path, tmp_path / ".pulls.json", _gh(json.dumps(listed), []))
    assert {n: p.get("branch") for n, p in read.items()} == {30: "task/p-1", 31: None, 32: None, 33: None, 34: None, 35: None}
    assert read[30] == {"number": 30, "state": "open", "url": "https://github.com/o/r/pull/30", "branch": "task/p-1"}
    # gh is asked for the head branch with the rest.
    assert "headRefName" in pulls._LIST[-1].split(",")



@pytest.mark.parametrize("answer", [None, "", "not json", '{"message": "no"}', '[{"number": "x"}]'])
def test_a_gh_that_fails_gives_no_pulls(tmp_path: Path, answer):
    cache, calls = tmp_path / ".pulls.json", list[Path]()
    assert pulls.read(tmp_path, cache, _gh(answer, calls)) == {}
    # The failure is kept for the minute too: a missing gh is not started on every poll.
    assert pulls.read(tmp_path, cache, _gh(answer, calls)) == {} and len(calls) == 1



def test_a_missing_gh_answers_nothing(tmp_path: Path, monkeypatch):
    def missing(*args, **kwargs):
        raise FileNotFoundError("gh")

    monkeypatch.setattr(pulls.subprocess, "run", missing)
    assert pulls.read(tmp_path, tmp_path / ".pulls.json") == {}



HEAD = "5f2c1e0d9b8a7c6d5e4f3a2b1c0d9e8f7a6b5c4d"
# What `gh pr view 7 --json ...` prints for an open pull request.
_VIEWED = {
    "number": 7,
    "title": "Add <b>the</b> thing",
    "state": "OPEN",
    "isDraft": False,
    "mergeable": "MERGEABLE",
    "baseRefName": "main",
    "headRefOid": HEAD,
    "url": "https://github.com/o/r/pull/7",
}


def _viewed(**changed) -> str:
    return json.dumps(_VIEWED | changed)


def _one(project: Path, number: int, view=None) -> dict:
    read = pulls.one(project, number, view)
    assert read is not None
    return read


def test_one_pull_is_read_with_what_the_panel_shows_and_the_merge_checks(tmp_path: Path, monkeypatch):
    asked = []

    def view(project, number):
        asked.append((project, number))
        return _viewed()

    assert _one(tmp_path, 7, view) == {
        "repo": "o/r",
        "base": "main",
        "number": 7,
        "title": "Add <b>the</b> thing",
        "state": "open",
        "mergeable": "MERGEABLE",
        "head": HEAD,
        "checks": [],
    }
    # Not kept: each read asks gh again, so a merge is checked against the pull as it is now.
    assert _one(tmp_path, 7, view)["state"] == "open" and asked == [(tmp_path, 7)] * 2
    # A draft is a state of its own, as in the list, and what gh says of merging comes back as gh said it.
    states = [("OPEN", True, "draft"), ("MERGED", False, "merged"), ("CLOSED", False, "closed"), ("CLOSED", True, "closed")]
    for state, draft, read in states:
        assert _one(tmp_path, 7, lambda *_: _viewed(state=state, isDraft=draft))["state"] == read  # noqa: B023
    for mergeable in ("CONFLICTING", "UNKNOWN"):
        assert _one(tmp_path, 7, lambda *_: _viewed(mergeable=mergeable))["mergeable"] == mergeable  # noqa: B023
    # The call itself: gh's view of that one number, in the project, under a timeout.
    ran = []

    def gh(argv, **named):
        ran.append((argv, named["cwd"], named["timeout"]))
        return subprocess.CompletedProcess(argv, 0, _viewed(), "")

    monkeypatch.setattr(pulls.subprocess, "run", gh)
    assert _one(tmp_path, 7)["number"] == 7
    fields = "number,title,state,isDraft,mergeable,baseRefName,headRefOid,url,statusCheckRollup"
    assert ran == [(["gh", "pr", "view", "7", "--json", fields], tmp_path, 15)]


def test_the_checks_are_read_as_pass_fail_or_pending(tmp_path: Path):
    rollup = [
        {"__typename": "CheckRun", "name": "tests", "status": "COMPLETED", "conclusion": "SUCCESS"},
        {"__typename": "CheckRun", "name": "slow", "status": "IN_PROGRESS", "conclusion": ""},
        {"__typename": "CheckRun", "name": "fail", "status": "COMPLETED", "conclusion": "FAILURE"},
        {"__typename": "StatusContext", "context": "lint", "state": "SUCCESS"},
        {"__typename": "StatusContext", "context": "old", "state": "PENDING"},
        {"__typename": "StatusContext", "context": "bad", "state": "ERROR"},
        "not a check",
        {"name": ""},
    ]
    read = _one(tmp_path, 7, lambda *_: _viewed(statusCheckRollup=rollup))
    assert read["checks"] == [
        {"name": "tests", "state": "pass"},
        {"name": "slow", "state": "pending"},
        {"name": "fail", "state": "fail"},
        {"name": "lint", "state": "pass"},
        {"name": "old", "state": "pending"},
        {"name": "bad", "state": "fail"},
    ]
    # A pull with no rollup, or one that is not a list, has no checks.
    assert _one(tmp_path, 7, lambda *_: _viewed(statusCheckRollup=None))["checks"] == []
    assert _one(tmp_path, 7, lambda *_: _viewed(statusCheckRollup={"name": "x"}))["checks"] == []


def test_every_check_is_kept_so_a_late_failure_still_gates_the_merge(tmp_path: Path):
    """The preflight reads this list, so a check ranked past any display limit must stay in it."""
    rollup = [{"__typename": "CheckRun", "name": f"job {at}", "status": "COMPLETED", "conclusion": "SUCCESS"}
              for at in range(60)]
    rollup.append({"__typename": "CheckRun", "name": "last fails", "status": "COMPLETED", "conclusion": "FAILURE"})
    checks = _one(tmp_path, 7, lambda *_: _viewed(statusCheckRollup=rollup))["checks"]
    assert len(checks) == 61
    assert checks[-1] == {"name": "last fails", "state": "fail"}



@pytest.mark.parametrize(
    "answer",
    [
        None,
        "",
        "not json",
        '{"message": "no"}',
        "[]",
        _viewed(number=8),  # another pull than the one asked for
        _viewed(number="7"),
        _viewed(url="https://github.com/o/r/issues/7"),
        _viewed(url="javascript:alert(1)"),
        _viewed(headRefOid="main"),
        _viewed(headRefOid=None),
        _viewed(baseRefName="main:refs/heads/x"),
        _viewed(baseRefName="-f"),
        _viewed(baseRefName=""),
        _viewed(title=["a"]),
        _viewed(mergeable=None),
    ],
)
def test_a_pull_gh_cannot_read_is_no_pull(tmp_path: Path, monkeypatch, answer):
    assert pulls.one(tmp_path, 7, lambda project, number: answer) is None
    # A gh that is missing, that fails, and that runs out of time.
    outcomes = [FileNotFoundError("gh"), subprocess.TimeoutExpired(["gh"], 15), subprocess.CompletedProcess(["gh"], 1, _viewed(), "no")]
    for outcome in outcomes:

        def gh(argv, outcome=outcome, **named):
            if isinstance(outcome, Exception):
                raise outcome
            return outcome

        monkeypatch.setattr(pulls.subprocess, "run", gh)
        assert pulls.one(tmp_path, 7) is None



def _waiting(tmp_path: Path, harness: str, pid: int | None) -> tuple[str, str]:
    """A page bound to a session of `harness`, with one request a hook already took (delivered)."""
    subject = str(tmp_path / "note.md")
    registry.note_session(registry.SessionIdentity("s", harness, pid=pid))
    registry.bind(subject, "s")
    thread = threads.Thread(subject)
    request = thread.add_request("chat", "hello")
    thread.mark_delivered([request.id])
    return subject, request.id


def test_unpulled_entry_never_claims_sent(tmp_path: Path):
    """A waiting entry whose harness never pulls again. Its session row is gone (SessionEnd),
    the binding is all that is left, and the panel still reads held to next turn: no state claims
    delivery, and the banner's flag is the harness's, not the dead session's reachability."""
    subject, rid = _waiting(tmp_path, "freebuff", 12345)
    registry.drop_session("s")
    snap = deliver.thread_snapshot(subject)
    assert snap["requests"][rid]["status"] == "waiting"
    assert snap["requests"][rid]["state"] == threads.NEXT_TURN
    assert snap["harnessPulls"] is True
    assert snap["agentPulls"] is False


def test_a_dead_pull_harness_still_holds_its_entry(tmp_path: Path, monkeypatch):
    """The row is there and the process is dead: tag and banner both stay held, because the harness
    still takes requests at its next turn."""
    subject, rid = _waiting(tmp_path, "freebuff", 12345)
    monkeypatch.setattr(core, "pid_alive", lambda pid: False)
    snap = deliver.thread_snapshot(subject)
    assert snap["requests"][rid]["state"] == threads.NEXT_TURN
    assert snap["harnessPulls"] is True
    assert snap["agentPulls"] is False


def test_a_post_harness_calls_a_waiting_entry_sent(tmp_path: Path):
    """A harness that posts delivers at once: a waiting entry is sent, and no banner claims a pull."""
    subject, rid = _waiting(tmp_path, "claude", None)
    snap = deliver.thread_snapshot(subject)
    assert snap["requests"][rid]["state"] == "sent"
    assert snap["harnessPulls"] is False
