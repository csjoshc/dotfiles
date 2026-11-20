"""act/review.py: Request review and what follows the reviewer it starts. `agents` runs the real acp over a
fake agent per bead — a reviewer is one, under `<bead>:review` — and `host` keeps runs and acp in memory for
a start that fails. git's review-worktree calls go through act.press._run, which `_git` answers here:
`worktree add` makes a directory and `remove` takes it away; every other call goes to Host's own answers,
`git fetch` an empty success included.
"""

import shutil
from pathlib import Path

import pytest
from act_support import URL, Agents, Host, Tracker, meta, opened
from avlib import act, board, threads

pytestmark = pytest.mark.pure


def _git(host: Host, calls: list[list[str]]):
    """act.press._run for the review tests: every call recorded, the worktree a review makes and removes a
    real directory, and every other call answered as Host answers it."""

    def ran(cwd: Path, argv: list[str], timeout: float) -> tuple[int, str]:
        calls.append(argv)
        if argv[:3] == ["git", "worktree", "add"]:
            Path(argv[4]).mkdir(parents=True, exist_ok=True)
            return 0, ""
        if argv[:3] == ["git", "worktree", "remove"]:
            shutil.rmtree(argv[3], ignore_errors=True)
            return 0, ""
        return host.run(cwd, argv, timeout)

    return ran


def filed(project: Path, bead: str) -> list:
    """The requests filed on a task's thread, oldest first."""
    return list(threads.Thread(board.task_subject(project, bead)).requests.values())


def test_request_review_starts_a_reviewer_on_the_pulls_head(tracker: Tracker, host: Host, agents: Agents,
                                                          monkeypatch: pytest.MonkeyPatch):
    bead = opened(tracker, host, monkeypatch)
    calls: list[list[str]] = []
    monkeypatch.setattr(act.press, "_run", _git(host, calls))
    worktree = tracker.project / ".worktrees" / f"review-{bead}"

    answer = act.step(tracker.project, "review", bead)

    assert answer.done
    # The pull request's head is fetched under its own ref, and the worktree is detached at it: on no branch.
    assert calls[:2] == [["git", "fetch", "--quiet", "--no-tags", "origin", "refs/pull/7/head"],
                         ["git", "worktree", "add", "--detach", str(worktree), "FETCH_HEAD"]]
    fake = agents.fakes[f"review-{bead}"]
    [new] = [params for method, params in fake.seen if method == "session/new"]
    assert new["cwd"] == str(worktree)
    agents.until("the review brief reaches the reviewer", lambda: bool(fake.prompts()))
    [brief] = fake.prompts()
    assert "pull request #7" in brief and "pr-review" in brief and str(worktree) in brief


def test_a_finished_review_reaches_the_tasks_agent_once(tracker: Tracker, host: Host, agents: Agents,
                                                        monkeypatch: pytest.MonkeyPatch):
    bead = opened(tracker, host, monkeypatch)
    calls: list[list[str]] = []
    monkeypatch.setattr(act.press, "_run", _git(host, calls))
    worktree = tracker.project / ".worktrees" / f"review-{bead}"
    assert act.step(tracker.project, "review", bead).done

    # The reviewer's turn ends idle: it is ended, its worktree removed, and the task's agent told, once.
    agents.until("the review's message reaches the task's agent",
                 lambda: any("Run pr-fix" in prompt for prompt in agents.fakes[bead].prompts()))
    [told] = [prompt for prompt in agents.fakes[bead].prompts() if "Run pr-fix" in prompt]
    assert "comment: A review of pull request #7 was posted. Run pr-fix on its comments, push the fixes, then end your turn." in told
    assert agents.status(f"{bead}:review") == {} and not worktree.exists()
    [request] = [r for r in filed(tracker.project, bead) if "Run pr-fix" in r.text]
    assert request.delivered


def test_a_finished_review_resumes_a_stopped_task(tracker: Tracker, host: Host, agents: Agents,
                                                  monkeypatch: pytest.MonkeyPatch):
    bead = tracker.bd.create("one task")
    assert act.step(tracker.project, "start", bead).done
    session = meta(tracker, bead)["av_session"]
    # Stopped, then its pull request is there: the task shows In review with no agent.
    assert act.step(tracker.project, "stop", bead).done
    host.pulls.append({"number": 7, "state": "OPEN", "isDraft": False, "url": URL, "title": "t",
                       "headRefName": f"task/{bead}"})
    calls: list[list[str]] = []
    monkeypatch.setattr(act.press, "_run", _git(host, calls))

    assert act.step(tracker.project, "review", bead).done

    # Its own conversation is taken up again and the review's message is its next prompt.
    agents.until("the task's session is resumed", lambda: any(
        method == "session/resume" and params.get("sessionId") == session for method, params in agents.fakes[bead].seen))
    agents.until("the review's message is its next prompt",
                 lambda: any("Run pr-fix" in prompt for prompt in agents.fakes[bead].prompts()))


def test_a_cancel_ends_a_running_review_with_its_task(tracker: Tracker, host: Host, monkeypatch: pytest.MonkeyPatch):
    bead = opened(tracker, host, monkeypatch)
    calls: list[list[str]] = []
    monkeypatch.setattr(act.press, "_run", _git(host, calls))
    worktree = tracker.project / ".worktrees" / f"review-{bead}"
    assert act.step(tracker.project, "review", bead).done
    [reviewer] = [session for session, agent in host.agents.items() if agent["bead"] == f"{bead}:review"]

    answer = act.step(tracker.project, "cancel", bead)

    assert answer.done and "Its reviewer was stopped." in answer.said
    assert reviewer not in host.agents and not worktree.exists()


def test_a_failed_review_offers_request_review_again(tracker: Tracker, host: Host, monkeypatch: pytest.MonkeyPatch):
    bead = opened(tracker, host, monkeypatch)
    calls: list[list[str]] = []
    monkeypatch.setattr(act.press, "_run", _git(host, calls))
    worktree = tracker.project / ".worktrees" / f"review-{bead}"
    host.fails = "the model is overloaded"

    answer = act.step(tracker.project, "review", bead)

    assert not answer.done and "the model is overloaded" in answer.said and not worktree.exists()
    got = board.collect(tracker.project)
    assert got is not None
    issue, data = next(i for i in got[1]["issues"] if i["id"] == bead), got[1]
    assert board.task_state(issue, data) == "in_review"
    assert data["reviews"][bead] == {"status": "failed", "cause": "the model is overloaded"}
    assert "review" in board.actions(issue, data)
    assert board.label(issue, data, "in_review") == "In review, review failed: the model is overloaded"


def test_review_outside_in_review_is_refused(tracker: Tracker, host: Host):
    bead = tracker.bd.create("one task")
    assert act.step(tracker.project, "start", bead).done

    with pytest.raises(act.Refused, match=f"{bead} is Working now"):
        act.step(tracker.project, "review", bead)

    assert len(host.agents) == 1 and list(host.worktrees) == [str(tracker.project / ".worktrees" / bead)]
