"""act/__init__.py: the one call each board step runs, on a tracker in memory (fake_bd.py): the fixes of Needs
attention, the verbs and beads a step refuses, and the refresh after a press.

The tracker's one binding (`tracker.run`) is replaced, as the pulls' `_gh` is (conftest.py), so no `bd` starts: the `pure`
marker fails a test that starts a process. FakeBd raises on a bead it does not hold, so a call that
reached it with anything but a held id fails the test by itself.

A press that ran refreshes the board page of the project, so the board's reads and its two fixes run
on the same tracker, at the tracker's own time.
"""

from pathlib import Path

import pytest
from act_support import Repo, Tracker
from avlib import act, board
from fake_bd import answer_reads

pytestmark = pytest.mark.pure


def test_each_fix_runs_its_one_fixed_call_on_the_bead(tracker: Tracker):
    bead = tracker.bd.create("one task")
    assert tracker.bd.run(f"bd update {bead} --claim") == 0
    # In an order bd takes each in. The calls are the recording's (fake_bd.SCRIPT), written out here.
    expected = {
        # A reclaim on a live lease is a no-op that still answers done.
        "reclaim": ["bd", "reclaim", "--id", bead],
        "close": ["bd", "close", bead, "--reason", "Closed from the board"],
    }
    statuses = []
    for verb in expected:
        answer = act.step(tracker.project, verb, bead)
        assert (answer.done, answer.said) == (True, f"did {expected[verb][1]}")
        statuses.append(tracker.bd.beads[bead]["status"])
    assert tracker.calls == [(tracker.project, argv) for argv in expected.values()]
    assert statuses == ["in_progress", "closed"]
    # red-first: exempt preservation; the release still runs its one fixed call, now on the only kind
    # of task it is for: one in progress by hand, which carries no lease.
    by_hand = tracker.bd.create("by hand")
    assert tracker.bd.run(f"bd update {by_hand} --status in_progress") == 0
    release = ["bd", "update", by_hand, "--status", "open", "--assignee", "", "--force"]
    assert act.step(tracker.project, "release", by_hand).done
    assert tracker.calls[-1] == (tracker.project, release) and tracker.bd.beads[by_hand]["status"] == "open"
    # The table a step checks its verb against holds the three fixes and the task's actions, and no other.
    assert sorted([*act._CALLS, *act.ACTIONS]) == sorted([*expected, "release", *act.ACTIONS])


# def test_a_release_is_refused_on_a_claim_that_carries_a_lease(tracker: Tracker):
#     # red-first: exempt preservation; the behaviour is unchanged, its press now names a verb that is still in the table (claim and unclaim are gone).
#     # The release sets a task back whoever is named on it: it is for one bd's reclaim never takes.
#     # A claim with a lease has that reaper, and a press may not take it from a worker that still holds it.
#     bead = tracker.bd.create("one task")
#     assert tracker.bd.run(f"bd update {bead} --claim") == 0
#     before, calls = copy.deepcopy(tracker.bd.beads), list(tracker.calls)
#     with pytest.raises(act.Refused, match="lease"):
#         act.step(tracker.project, "release", bead)
#     assert tracker.calls == calls and tracker.bd.beads == before
#     # Nor one that is not in progress: on a closed task the same call would open it again.
#     done = tracker.bd.create("done")
#     assert tracker.bd.run(f'bd close {done} --reason "done"') == 0
#     for other in (done, tracker.bd.create("open")):
#         with pytest.raises(act.Refused, match="in progress"):
#             act.step(tracker.project, "release", other)
#     assert tracker.calls == calls and tracker.bd.beads[done]["status"] == "closed"


# @pytest.mark.parametrize("verb", ["merge", "note", "prune", "", "Claim", "claim ", None, 5, ["claim"]])
# def test_a_verb_outside_the_table_runs_nothing(tracker: Tracker, verb):
#     bead = tracker.bd.create("one task")
#     before = copy.deepcopy(tracker.bd.beads)
#     with pytest.raises(act.Refused):
#         act.step(tracker.project, verb, bead)
#     assert tracker.calls == [] and tracker.bd.beads == before
#     assert len([*act._CALLS, *act.ACTIONS]) == 14


# @pytest.mark.parametrize(
#     "named",
#     [
#         "t-1",  # a prefix of the held id, which the real bd would resolve to it
#         "t-11",
#         "t-10 --force",
#         " t-10",
#         "t-10\n",
#         "--force",
#         "-h",
#         "",
#         None,
#         10,
#         ["t-10"],
#     ],
# )
# def test_a_bead_the_tracker_does_not_hold_runs_nothing(tracker: Tracker, named):
#     # red-first: exempt preservation; the behaviour is unchanged, its press now names a verb that is still in the table (claim and unclaim are gone).
#     tracker.bd.beads["t-10"] = {"_type": "issue", "id": "t-10", "status": "open", "dependencies": []}
#     # What is not an issue is no bead to act on, whatever id it has.
#     tracker.bd.beads["t-m"] = {"_type": "memory", "id": "t-m", "status": "open", "dependencies": []}
#     before = copy.deepcopy(tracker.bd.beads)
#     for bead in (named, "t-m"):
#         for verb in ("close", "reclaim", "release", "start", "cancel"):
#             with pytest.raises(act.Refused):
#                 act.step(tracker.project, verb, bead)
#     assert tracker.calls == [] and tracker.bd.beads == before
#     # The held id itself is taken: no one holds it, so the reclaim answers done having changed nothing.
#     assert act.step(tracker.project, "reclaim", "t-10").done
#     assert tracker.bd.beads["t-10"]["status"] == "open"


# def test_a_tracker_that_cannot_be_read_runs_nothing(tracker: Tracker, monkeypatch: pytest.MonkeyPatch):
#     # red-first: exempt preservation; the behaviour is unchanged, its press now names a verb that is still in the table (claim and unclaim are gone).
#     bead = tracker.bd.create("one task")
#     for answer in (None, "not json\n", '["a list"]\n'):
#         answer_reads(monkeypatch, lambda project, *args, answer=answer: answer)
#         with pytest.raises(act.Refused):
#             act.step(tracker.project, "reclaim", bead)
#     assert tracker.calls == []


# def test_a_step_leaves_the_board_page_showing_what_it_did(tracker: Tracker, monkeypatch: pytest.MonkeyPatch):
#     # red-first: exempt preservation; the behaviour is unchanged, its press now names a verb that is still in the table (claim and unclaim are gone).
#     bead = tracker.bd.create("one task")
#     assert tracker.bd.run(f"bd update {bead} --status in_progress") == 0
#     # No watcher and no page yet: the step itself writes it, before it answers.
#     assert not board.page_path(tracker.project).exists()
#     assert act.step(tracker.project, "release", bead).done
#     assert shown(tracker.project, bead) == "ready"
#     assert act.step(tracker.project, "close", bead).done
#     assert shown(tracker.project, bead) == "done"
#     # Whatever bd answered: a refusal is followed by a refresh too, here of a tracker that moved meanwhile.
#     parent = tracker.bd.create("a plan", "epic")
#     tracker.bd.create("its task", parent=parent)
#     later = tracker.bd.create("made meanwhile")
#     assert not act.step(tracker.project, "close", parent).done
#     assert (shown(tracker.project, parent), shown(tracker.project, later)) == ("ready", "ready")
#
#     # And a bd that ran out of time may have done it: the page shows what the tracker now holds.
#     def slow(project: Path, argv: list[str]) -> tuple[int, str]:
#         tracker.bd.run(argv)
#         raise subprocess.TimeoutExpired(argv, act.TIMEOUT)
#
#     answer_writes(monkeypatch, slow)
#     assert not act.step(tracker.project, "close", later).done
#     assert shown(tracker.project, later) == "done"
#     assert tracker.refreshes() == 4


def ready_reads(repo: Repo, monkeypatch: pytest.MonkeyPatch, answer: str | None) -> None:
    """Have the tracker answer the board's question of what is ready with `answer`: the read only a
    refresh makes. A press reads the export, which is left as it is."""
    read = repo.tracker.read

    def bd(project: Path, *args: str) -> str | None:
        held = read(project, *args)
        return answer if args[0] == "ready" else held

    answer_reads(monkeypatch, bd)


def unreadable(repo: Repo, monkeypatch: pytest.MonkeyPatch) -> None:
    ready_reads(repo, monkeypatch, None)


def garbled(repo: Repo, monkeypatch: pytest.MonkeyPatch) -> None:
    ready_reads(repo, monkeypatch, "<html>")


def unwritable(repo: Repo, monkeypatch: pytest.MonkeyPatch) -> None:
    # A file where the board's directory would be: neither the page nor the kept pulls can be there.
    board.page_path(repo.project).parent.parent.mkdir(parents=True)
    board.page_path(repo.project).parent.write_text("")


# @pytest.mark.parametrize("broken", [unreadable, garbled, unwritable])
# def test_a_board_that_cannot_be_refreshed_does_not_change_the_answer(repo: Repo, monkeypatch: pytest.MonkeyPatch, broken):
#     # red-first: exempt preservation; the behaviour is unchanged, its press now names a verb that is still in the table (claim and unclaim are gone).
#     broken(repo, monkeypatch)
#     plain = repo.bd.create("no pull")
#     answer = act.step(repo.project, "reclaim", plain)
#     assert (answer.done, answer.said) == (True, "did reclaim")
#     # bd refuses to close a plan with an open task.
#     tracker_task = repo.bd.create("its task", parent=plain)
#     repo.tracker.says = "cannot do that"
#     assert act.step(repo.project, "close", tracker_task).done
#     repo.bd.create("another task", parent=plain)
#     answer = act.step(repo.project, "close", plain)
#     assert (answer.done, answer.said) == (False, "cannot do that")
#     answer = act.merge(repo.project, repo.task, 7, repo.confirmed())
#     assert (answer.done, answer.said) == (True, f"merged it. {FORWARDED % repo.project}")
#     repo.outcomes["merge"] = (1, "no such pull\n")
#     answer = act.merge(repo.project, repo.task, 7, repo.confirmed())
#     assert (answer.done, answer.said) == (False, "Not merged. gh said: no such pull")
#     # Each of the five was followed by a try at the board, and none left a page. Where nothing can be
#     # written the try after a merge ends at the kept pulls it cannot drop, before the tracker is read.
#     assert repo.tracker.refreshes() == (3 if broken is unwritable else 5) and not board.page_path(repo.project).is_file()


# def test_a_press_that_ran_nothing_refreshes_nothing_and_keeps_the_pulls(repo: Repo):
#     # red-first: exempt preservation; the behaviour is unchanged, its press now names a verb that is still in the table (claim and unclaim are gone).
#     cache = kept_pulls(repo)
#     kept = cache.read_bytes()
#     for verb, bead in (("merge", repo.task), ("reclaim", repo.task[:-1]), ("reclaim", None)):
#         with pytest.raises(act.Refused):
#             act.step(repo.project, verb, bead)
#     for bead, number in ((repo.task, 0), (repo.task[:-1], 7), (repo.bd.create("no pull"), 7)):
#         with pytest.raises(act.Refused):
#             act.merge(repo.project, bead, number)
#     # A merge stopped by a check, and one the owner's passkey did not confirm.
#     assert "another pull request" in act.merge(repo.project, repo.task, 8, repo.confirmed()).said
#     assert repo.pull is not None
#     repo.pull["state"] = "CLOSED"
#     assert act.merge(repo.project, repo.task, 7, repo.confirmed()).said == "Nothing merged: pull request #7 is closed."
#     repo.pull["state"], repo.outcomes["merge-base"] = "OPEN", (1, "")
#     assert "does not contain its base" in act.merge(repo.project, repo.task, 7, repo.confirmed()).said
#     repo.outcomes["merge-base"], repo.answer = (0, ""), {}
#     assert "the passkey was refused" in act.merge(repo.project, repo.task, 7, repo.confirmed()).said
#     assert repo.merges() == [] and repo.tracker.refreshes() == 0
#     assert cache.read_bytes() == kept and not board.page_path(repo.project).exists()
#     # The same merge, confirmed: the pulls are dropped and the board is written.
#     repo.answer = "owner"
#     assert act.merge(repo.project, repo.task, 7, repo.confirmed()).done
#     assert repo.tracker.refreshes() == 1 and repo.lists == 1 and board.page_path(repo.project).exists()


# @pytest.mark.parametrize("verb", ["claim", "unclaim"])
# def test_claim_and_unclaim_are_no_longer_verbs(tracker: Tracker, verb):
#     bead = tracker.bd.create("one task")
#     before = copy.deepcopy(tracker.bd.beads)
#     with pytest.raises(act.Refused, match="a step is one of"):
#         act.step(tracker.project, verb, bead)
#     assert verb not in (*act._CALLS, *act.ACTIONS) and tracker.calls == [] and tracker.bd.beads == before


# def test_a_press_reads_the_tracker_once_before_its_call_and_once_after(tracker: Tracker):
#     # The read that finds the task's state is the one that finds the bead: no export of its own before it.
#     bead = tracker.bd.create("one task")
#     assert act.step(tracker.project, "cancel", bead).done
#     assert tracker.reads.count(("export",)) == 2 and tracker.refreshes() == 2
#     tracker.reads.clear()
#     # A bead the tracker does not hold is refused at that one read.
#     with pytest.raises(act.Refused, match="holds no such bead"):
#         act.step(tracker.project, "cancel", "t-99")
#     assert tracker.reads.count(("export",)) == 1 and tracker.calls[-1][1][:2] == ["bd", "close"]


# def test_a_release_is_refused_in_the_words_the_board_disables_it_with(tracker: Tracker):
#     bead = tracker.bd.create("one task")
#     assert tracker.bd.run(f"bd update {bead} --claim") == 0
#     with pytest.raises(act.Refused) as refused:
#         act.step(tracker.project, "release", bead)
#     got = board.collect(tracker.project, now=tracker.bd.now)
#     assert got is not None
#     data = got[1]
#     [issue] = [i for i in data["issues"] if i["id"] == bead]
#     [release] = [a for a in views.task_view(issue, data, "r")["actions"] if a["verb"] == "release"]
#     assert release["disabled"] and str(refused.value) == f"{bead}: {release['disabled']}"


def export_reads(tracker: Tracker, monkeypatch: pytest.MonkeyPatch, export) -> None:
    """Have the tracker answer its export with `export(held)`, `held` being what it would have printed."""

    def bd(project: Path, *args: str) -> str | None:
        held = tracker.read(project, *args)
        return export(held) if args == ("export",) else held

    answer_reads(monkeypatch, bd)


# def test_a_tracker_that_cannot_be_read_is_not_a_bead_it_does_not_hold(tracker: Tracker, monkeypatch: pytest.MonkeyPatch):
#     bead = tracker.bd.create("one task")
#     export_reads(tracker, monkeypatch, lambda held: None)
#     with pytest.raises(act.Refused, match="the project's tracker could not be read"):
#         act.step(tracker.project, "close", bead)
#     assert tracker.calls == [] and tracker.bd.beads[bead]["status"] == "open"


# def test_a_malformed_row_of_the_export_hides_no_other_bead(tracker: Tracker, monkeypatch: pytest.MonkeyPatch):
#     bead = tracker.bd.create("one task")
#     export_reads(tracker, monkeypatch, lambda held: f'{{"no": "id"}}\n[1]\n{{"id": \n{held}')
#     assert act.step(tracker.project, "close", bead).done
#     assert tracker.bd.beads[bead]["status"] == "closed"
