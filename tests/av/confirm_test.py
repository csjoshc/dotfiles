"""The board's Start, Cancel and Merge contract, run by a real node."""

from pathlib import Path

import pytest
from node_driver import module_session

CONFIRM = Path(__file__).resolve().parents[2] / "av/web/src/confirm.js"


@pytest.fixture(scope="module")
def confirmed(tmp_path_factory, request):
    """confirmed(name, calls) -> what confirm.js's function of that name returns for each call."""
    return module_session(tmp_path_factory, request, CONFIRM, "confirm.js")


def test_a_confirm_carries_the_bead_and_the_number_the_panel_showed(confirmed):
    # red-first: exempt preservation; mergeOf and confirmBody are unchanged: the bead is handed over as it is, where
    # a press report held it before.
    # What the server answered for the bead's pull: the things the dialog shows, and no more is kept.
    # The head is one of them now: the dialog reads it before any passkey, so it is carried.
    shown = {"repo": "o/r", "base": "main", "number": 7, "title": "Add <b>the</b> thing", "state": "open"}
    [merging] = confirmed("mergeOf", [["p-1", {**shown, "head": "5f2c", "said": "dropped"}]])
    assert merging == {"bead": "p-1", "pull": {**shown, "head": "5f2c"}}
    # Confirm posts the bead and the number shown: nothing else, and nothing the page said.
    assert confirmed("confirmBody", [[merging]]) == [{"bead": "p-1", "number": 7}]
    # An answer that is not a pull's shape opens no Confirm.
    odd = [
        {**shown, "number": "7"},
        {**shown, "number": 0},
        {**shown, "number": 7.5},
        {**shown, "title": 5},
        {**shown, "repo": None},
        {name: value for name, value in shown.items() if name != "state"},
        "o/r #7",
        None,
    ]
    assert confirmed("mergeOf", [["p-1", answer] for answer in odd]) == [None] * len(odd)


def test_the_start_section_posts_the_harness_picked_and_trust_only_with_the_folder_it_showed(confirmed):
    read = {
        "harnesses": [{"name": "codex", "available": ""}, {"name": "g-omp", "available": "omp is not installed"}],
        "chosen": "codex",
        "trust": {"codex": "/r/proj"},
        "verbs": {"start": {"label": "Start", "tip": "starts it"}, "trust_start": {"label": "Trust and start", "tip": "trusts it"}},
        "more": "dropped",
    }
    [starting] = confirmed("startPlanOf", [["p-1", read]])
    assert starting == {"bead": "p-1", "harnesses": read["harnesses"], "chosen": "codex", "trust": {"codex": "/r/proj"},
                        "verbs": read["verbs"], "passkey": {"registered": True}}
    # The owner a plan says is not enrolled reads as not enrolled: the board keeps Start off for them.
    [unenrolled] = confirmed("startPlanOf", [["p-1", {**read, "passkey": {"registered": False}}]])
    assert unenrolled["passkey"] == {"registered": False}
    assert confirmed("startBody", [[starting, "codex"], [{**starting, "trust": {}}, "codex"], [starting, "devin"]]) == [
        {"verb": "trust_start", "bead": "p-1", "harness": "codex", "folder": "/r/proj"},
        {"verb": "start", "bead": "p-1", "harness": "codex"},
        {"verb": "start", "bead": "p-1", "harness": "devin"},
    ]
    odd = [{**read, "harnesses": []}, {**read, "harnesses": [{"name": "codex"}]}, {**read, "chosen": 5}, {**read, "trust": {"codex": 1}},
           {**read, "trust": None}, {**read, "verbs": None}, {**read, "verbs": {"start": {"label": "Start", "tip": "t"}}},
           {**read, "verbs": {"start": {"label": 1, "tip": "t"}, "trust_start": {"label": "T", "tip": "t"}}}, "codex", None]
    assert confirmed("startPlanOf", [["p-1", answer] for answer in odd]) == [None] * len(odd)


def test_the_cancel_section_says_what_a_cancel_stops_closes_removes_and_keeps(confirmed):
    read = {"agent": True, "pull": {"number": 7, "url": "https://example.test/pull/7"}, "worktree": "/r/.worktrees/p-1", "kept": [],
            "branch": "task/p-1"}
    [cancelling] = confirmed("cancelPlanOf", [["p-1", {**read, "more": "dropped"}]])
    assert cancelling == {"bead": "p-1", **read}
    # Without origin the panel promises only here; with it, here and on GitHub: true in both outcomes.
    assert confirmed("cancelSays", [[cancelling]]) == [[
        "Its agent is stopped.",
        "Pull request #7 is closed.",
        "Its worktree at /r/.worktrees/p-1 is removed.",
        "Its branch task/p-1 stays here.",
    ]]
    [pushed] = confirmed("cancelPlanOf", [["p-1", {**read, "origin": True}]])
    assert pushed == {"bead": "p-1", **read, "origin": True}
    assert confirmed("cancelSays", [[pushed]])[0][-1] == "Its branch task/p-1 stays, here and on GitHub."
    assert confirmed("cancelPlanOf", [["p-1", {**read, "origin": "yes"}]]) == [None]
    kept = {**cancelling, "agent": False, "pull": None, "kept": ["a.py", ".agent-local/n.md"]}
    assert confirmed("cancelSays", [[kept], [{**kept, "worktree": "", "branch": "", "kept": []}]]) == [
        ["No agent runs it.", "It has no open pull request.",
         "Its worktree at /r/.worktrees/p-1 is kept: it holds files that are not committed: a.py, .agent-local/n.md.",
         "Its branch task/p-1 stays here."],
        ["No agent runs it.", "It has no open pull request.", "It has no worktree."],
    ]
    # Confirm posts the verb and the bead, and nothing the section showed.
    assert confirmed("cancelBody", [[cancelling]]) == [{"verb": "cancel", "bead": "p-1"}]
    odd = [{**read, "agent": "yes"}, {**read, "pull": {"number": 0, "url": "u"}}, {**read, "kept": [1]}, {**read, "worktree": None}, None]
    assert confirmed("cancelPlanOf", [["p-1", answer] for answer in odd]) == [None] * len(odd)


def test_the_cancel_section_names_the_plan_tickets_a_cancel_closes(confirmed):
    read = {"agent": False, "pull": None, "worktree": "", "kept": [], "branch": "",
            "children": [{"id": "p-1.1", "title": "First ticket"}, {"id": "p-1.2", "title": "Second"}]}
    [cancelling] = confirmed("cancelPlanOf", [["p-1", read]])
    assert cancelling == {"bead": "p-1", **read}
    assert confirmed("cancelSays", [[cancelling], [{**cancelling, "children": []}]]) == [
        ["No agent runs it.", "It has no open pull request.", "It has no worktree.",
         "Its live plan tickets are cancelled: p-1.1 (First ticket), p-1.2 (Second)."],
        ["No agent runs it.", "It has no open pull request.", "It has no worktree."],
    ]
    odd = [{**read, "children": "p-1.1"}, {**read, "children": [{"id": 1, "title": "t"}]}, {**read, "children": [{"id": "p-1.1"}]}]
    assert confirmed("cancelPlanOf", [["p-1", answer] for answer in odd]) == [None] * len(odd)


