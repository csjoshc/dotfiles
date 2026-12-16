"""`av board`: a task's review of its pull request by an agent of its own — `board/reviews.py`'s label and
offer rules and the action's words, and the step of `board/inputs.py`'s `collect` that moves a reviewer's
status to `data["reviews"]`. Pure.
"""


from pathlib import Path

import pytest
from avlib.acp import supervisor
from avlib.board import state
from board_support import _NOON, _asking, _collected, _issue, _shape, _started, _url

pytestmark = pytest.mark.pure


def _reviewing(agent: dict | None = None, review: dict | None = None, pull_state: str = "open") -> tuple[dict, dict]:
    """A task In review (its pull is `pull_state`) with its agent's and its review's statuses, when given."""
    issue = _issue("p-1", status="in_progress", **_started("task/p-1"))
    data = _shape([issue])
    data["pulls"]["p-1"] = {"number": 7, "state": pull_state, "url": _url(7)}
    if agent:
        data["agents"]["p-1"] = agent
    if review:
        data["reviews"]["p-1"] = review
    return issue, data


@pytest.mark.parametrize("status", ["starting"])
def test_a_task_under_review_offers_no_second_review(status: str):
    issue, data = _reviewing(agent={"status": "working"}, review={"status": status})

    assert "review" not in state.actions(issue, data)
    assert state.label(issue, data, "in_review") == "In review, reviewing"


def test_an_agents_own_needs_come_before_the_review_in_the_label():
    # Its agent's own needs wait on a press; the review's words never stand before them.
    issue, data = _reviewing(agent=_asking(), review={"status": "working"})
    assert state.label(issue, data, "in_review") == "In review, its agent asks a permission"
    assert state.actions(issue, data)[:2] == ("allow", "deny")

    issue, data = _reviewing(agent={"status": "failed", "cause": "lost its model"}, review={"status": "working"})
    assert state.label(issue, data, "in_review") == "In review, its agent failed: lost its model"
    assert "try_again" in state.actions(issue, data)



def test_request_review_is_offered_in_every_in_review_case():
    # Its agent asks a permission: Allow and Deny answer it, and Request review still follows View changes.
    issue, data = _reviewing(agent=_asking())
    assert state.actions(issue, data) == ("allow", "deny", "merge", "diff", "review", "open", "terminal", "cancel")
    # Its agent failed.
    issue, data = _reviewing(agent={"status": "failed", "cause": "lost its model"})
    assert state.actions(issue, data) == ("merge", "diff", "review", "try_again", "cancel")
    # Neither: its agent works.
    issue, data = _reviewing(agent={"status": "working"})
    assert state.actions(issue, data) == ("merge", "diff", "review", "reply", "open", "terminal", "cancel")
    # And the pull request is a draft, which GitHub does not merge: no Merge, the review still offered.
    issue, data = _reviewing(agent={"status": "working"}, pull_state="draft")
    assert state.actions(issue, data) == ("diff", "review", "reply", "open", "terminal", "cancel")
    # It is never the filled button.
    assert state.PRIMARY["in_review"] == ("allow", "deny", "merge")



def test_a_failed_reviews_cause_is_shown_and_the_offer_is_back():
    issue, data = _reviewing(agent={"status": "working"},
                             review={"status": "failed", "cause": "the model is overloaded"})

    assert state.label(issue, data, "in_review") == "In review, review failed: the model is overloaded"
    assert "review" in state.actions(issue, data)



def test_the_actions_words_say_what_a_review_is():
    name, said = state.ACTIONS["review"]

    assert name == "Request review" and "reviewer" in said and "pull request" in said



def test_collect_moves_a_reviewers_status_out_of_the_tasks_agents(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    issues = [_issue("p-1", status="in_progress", **_started("task/p-1"))]
    agents = {"p-1": {"status": "working"}, "p-1:review": {"status": "working", "detail": "reads the diff"}}
    monkeypatch.setattr(supervisor, "statuses", lambda project: dict(agents))

    before, data = _collected(tmp_path, monkeypatch, issues, _NOON)

    assert data["agents"] == {"p-1": {"status": "working"}}
    assert data["reviews"] == {"p-1": {"status": "working", "detail": "reads the diff"}}
    # A reviewer's move is a change of the board: its words join the snapshot a change is told from.
    agents["p-1:review"]["detail"] = "writes its findings"
    after, _ = _collected(tmp_path, monkeypatch, issues, _NOON)
    assert after != before

