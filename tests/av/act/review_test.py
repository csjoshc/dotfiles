"""act/review.py: Request review and what follows the reviewer it starts. `agents` runs the real acp over a
fake agent per bead — a reviewer is one, under `<bead>:review` — and `host` keeps runs and acp in memory for
a start that fails. git's review-worktree calls go through act.press._run, which `_git` answers here:
`worktree add` makes a directory and `remove` takes it away; every other call goes to Host's own answers,
including the object id the fetch reports.
"""

import shutil
import threading
from pathlib import Path

import pytest
from act_support import HEAD, URL, Agents, Host, Tracker, meta, opened, owners_passkey, publish_pull
from avlib import act, board, threads
from fake_acp import FakeAgent

pytestmark = pytest.mark.pure


def _fails(fake: FakeAgent, process) -> dict:
    """A turn's script that fails the reviewer's turn: what an agent that lost its model answers."""
    return {"code": -32603, "message": "the model is overloaded"}


def _reviewer(agents: Agents, bead: str, **kwargs) -> FakeAgent:
    """The fake the next reviewer's spawn uses: `agents` makes one per worktree, named for it."""
    agents.fakes[f"review-{bead}"] = FakeAgent(session=f"sess-review-{bead}", **kwargs)
    return agents.fakes[f"review-{bead}"]


def _git(host: Host, calls: list[list[str]]):
    """act.press._run for the review tests: every call recorded, the worktree a review makes and removes a
    real directory, and every other call answered as Host answers it."""

    def ran(cwd: Path, argv: list[str], timeout: float) -> tuple[int, str]:
        calls.append(argv)
        if argv[:2] == ["git", "fetch"]:
            return 0, f"* {HEAD} {HEAD} FETCH_HEAD"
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
    assert calls[0][-1] == "refs/pull/7/head"
    assert calls[1] == ["git", "worktree", "add", "--detach", str(worktree), HEAD]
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


def test_a_run_of_another_harness_does_not_trust_the_reviewer(tracker: Tracker, host: Host,
                                                            monkeypatch: pytest.MonkeyPatch):
    # The task's run was started on devin, which asks no trust: it carries none for codex's folder.
    bead = tracker.bd.create("one task")
    assert act.step(tracker.project, "start", bead, harness="devin").done
    publish_pull(host, bead, monkeypatch)
    monkeypatch.setattr(act.press, "_run", _git(host, []))
    host.rows["codex"].offer = {"folder": str(tracker.project)}

    answer = act.step(tracker.project, "review", bead)

    assert not answer.done and "Trust and start asks first" in answer.said
    assert [a for a in host.agents.values() if a["bead"] == f"{bead}:review"] == []


def test_review_outside_in_review_is_refused(tracker: Tracker, host: Host):
    bead = tracker.bd.create("one task")
    assert act.step(tracker.project, "start", bead).done

    with pytest.raises(act.Refused, match=f"{bead} is Working now"):
        act.step(tracker.project, "review", bead)

    assert len(host.agents) == 1 and list(host.worktrees) == [str(tracker.project / ".worktrees" / bead)]


def test_a_review_whose_turn_fails_can_be_asked_again(tracker: Tracker, host: Host, agents: Agents,
                                                    monkeypatch: pytest.MonkeyPatch):
    bead = opened(tracker, host, monkeypatch)
    calls: list[list[str]] = []
    monkeypatch.setattr(act.press, "_run", _git(host, calls))
    worktree = tracker.project / ".worktrees" / f"review-{bead}"
    fake = _reviewer(agents, bead, turns={"Review": _fails})
    assert act.step(tracker.project, "review", bead).done

    # The failed turn ends the reviewer: the client holds nothing for it, its worktree is gone and
    # the task offers Request review again.
    agents.until("the failed reviewer is ended", lambda: agents.status(f"{bead}:review") == {})
    agents.until("the review worktree is removed", lambda: not worktree.exists())
    got = board.collect(tracker.project)
    assert got is not None
    issue, data = next(i for i in got[1]["issues"] if i["id"] == bead), got[1]
    assert "review" in board.actions(issue, data)

    answer = act.step(tracker.project, "review", bead)

    assert answer.done and len(fake.spawned) == 2


def test_a_failed_review_keeps_a_worktree_with_work_in_it(tracker: Tracker, host: Host, agents: Agents,
                                                        monkeypatch: pytest.MonkeyPatch):
    bead = opened(tracker, host, monkeypatch)
    calls: list[list[str]] = []
    monkeypatch.setattr(act.press, "_run", _git(host, calls))
    worktree = tracker.project / ".worktrees" / f"review-{bead}"
    _reviewer(agents, bead, turns={"Review": _fails})
    host.dirty[str(worktree)] = ["notes.md"]
    assert act.step(tracker.project, "review", bead).done

    agents.until("the failed reviewer is ended", lambda: agents.status(f"{bead}:review") == {})

    # Its worktree holds files that are not committed: it stays, and the next press's answer names them.
    assert worktree.exists()
    answer = act.step(tracker.project, "review", bead)
    assert not answer.done and str(worktree) in answer.said and "notes.md" in answer.said


def test_cancel_ends_a_reviewer_no_record_names(tracker: Tracker, host: Host, agents: Agents,
                                                monkeypatch: pytest.MonkeyPatch):
    bead = opened(tracker, host, monkeypatch)
    calls: list[list[str]] = []
    monkeypatch.setattr(act.press, "_run", _git(host, calls))
    monkeypatch.setattr(act.lifecycle, "START_WAIT", 0.05)
    # A start that outlasts the wait: the press answered "starting" and the reviewer has no session yet.
    worktree = tracker.project / ".worktrees" / f"review-{bead}"
    hold = threading.Event()
    _reviewer(agents, bead, hold_new=hold)
    assert act.step(tracker.project, "review", bead).done

    answer = act.step(tracker.project, "cancel", bead)

    assert answer.done and "Its reviewer" in answer.said and f"{worktree} was removed" in answer.said
    hold.set()
    agents.until("the reviewer the start left is ended", lambda: agents.status(f"{bead}:review") == {})
    assert not worktree.exists()

    # A record a failure dropped: the reviewer runs, nothing names it — the same on a merge.
    host.pulls.clear()
    bead = tracker.bd.create("one task")
    assert act.step(tracker.project, "start", bead).done
    host.origin.add(f"task/{bead}")
    host.pulls.append({"number": 7, "state": "OPEN", "isDraft": False, "url": URL, "title": "t",
                       "headRefName": f"task/{bead}"})
    worktree = tracker.project / ".worktrees" / f"review-{bead}"
    fake = _reviewer(agents, bead, turns={"Review": lambda fake, process: fake.held()})
    assert act.step(tracker.project, "review", bead).done
    agents.until("the reviewer is briefed", lambda: bool(fake.prompts()))
    agents.until("the review's session is recorded",
                 lambda: bool(act.review._REVIEWS.get((str(tracker.project), f"{bead}:review"), {}).get("session")))
    act.review._REVIEWS.pop((str(tracker.project), f"{bead}:review"), None)

    answer = act.merge(tracker.project, bead, 7, owners_passkey())

    assert answer.done and "Its reviewer was stopped." in answer.said
    assert f"The review worktree at {worktree} was removed." in answer.said
    assert agents.status(f"{bead}:review") == {} and not worktree.exists()


def test_duplicate_review_does_not_replace_running_reviewer(tracker: Tracker, host: Host, agents: Agents,
                                                             monkeypatch: pytest.MonkeyPatch):
    bead = opened(tracker, host, monkeypatch)
    calls: list[list[str]] = []
    monkeypatch.setattr(act.press, '_run', _git(host, calls))
    _reviewer(agents, bead, hold_new=threading.Event())
    monkeypatch.setattr(act.lifecycle, 'START_WAIT', 0.05)
    assert act.step(tracker.project, 'review', bead).done
    before = list(calls)
    collected = board.collect(tracker.project)
    assert collected is not None
    issue = next(item for item in collected[1]['issues'] if item['id'] == bead)
    press = act.press._Press('review', bead, None, None, lambda project: None)
    answer = act.review.request_review(tracker.project, issue, collected[1], press)
    assert not answer.done
    assert calls == before
