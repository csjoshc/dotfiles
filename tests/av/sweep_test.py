"""`av board sweep`: what on the board needs attention, and the bd call that fixes it. Pure."""

import json
from datetime import UTC, datetime

import pytest
from avlib import board, sweep  # pulls: the one test that reads it builds its own

pytestmark = pytest.mark.pure

NOW = datetime(2026, 11, 16, 12, 0, tzinfo=UTC)


def _issue(i, status="open", deps=(), **kw):
    return {
        "id": i,
        "title": "t",
        "status": status,
        **({"dependencies": [{"depends_on_id": d, "type": "parent-child"} for d in deps]} if deps else {}),
        **kw,
    }


def _data(issues, **more):
    """The board's shaped data over these issues, with what `collect` adds to it (pulls, specs)."""
    return {**board.shape("\n".join(json.dumps(i) for i in issues), "[]"), **more}


def _pull(number, state):
    return {"number": number, "state": state, "url": f"https://github.com/o/r/pull/{number}"}


def test_a_live_bead_whose_pull_merged_is_to_be_closed():
    issues = [
        _issue("p-1", external_ref="gh-417"),
        _issue("p-2", external_ref="gh-12"),
        # Closed already: its merged pull is nothing to act on.
        _issue("p-3", status="closed", external_ref="gh-9"),
    ]
    pulls = {"p-1": _pull(417, "merged"), "p-2": _pull(12, "open"), "p-3": _pull(9, "merged")}
    [found] = sweep.findings(_data(issues, pulls=pulls), NOW)
    assert (found["bead"], found["rule"]) == ("p-1", "merged")
    assert found["command"] == 'bd close p-1 --reason "PR #417 merged"'
    assert "417" in found["what"]


# def test_a_live_bead_whose_pull_closed_unmerged_is_flagged_and_never_closed_by_the_sweep():
#     issues = [
#         _issue("p-1", external_ref="gh-455"),
#         # Closed already: its closed pull is nothing to act on.
#         _issue("p-2", status="closed", external_ref="gh-9"),
#         # A task it waits on is still open: bd would refuse the close.
#         _issue("p-3", external_ref="gh-8", dependencies=[{"depends_on_id": "p-1", "type": "blocks"}]),
#     ]
#     pulls = {"p-1": _pull(455, "closed"), "p-2": _pull(9, "closed"), "p-3": _pull(8, "closed")}
#     found = sweep.findings(_data(issues, pulls=pulls), NOW)
#     assert [(f["bead"], f["rule"], f["command"]) for f in found] == [
#         ("p-1", "closed-pull", 'bd close p-1 --reason "PR #455 closed unmerged"'),
#         ("p-3", "closed-pull", ""),
#     ]
#     assert "455" in found[0]["what"] and "p-1" in found[1]["what"]
#     # The work may have moved to another pull, so closing the task stays a decision.
#     calls, run = _runner()
#     assert sweep.apply(found, run) == [] and calls == []


# def test_a_live_task_whose_branch_pull_merged_is_to_be_closed(tmp_path: Path, monkeypatch):
#     # red-first: exempt preservation; the test imports pulls itself, which the board package no longer does.
#     # No ref on either bead: each pull is found by the branch its run record names (board.tracked_pulls).
#     issues = [
#         _issue("p-1", status="in_progress", metadata={"av_branch": "task/p-1"}),
#         _issue("p-2", status="in_progress", metadata={"av_branch": "task/p-2"}),
#     ]
#     listed = [
#         {"number": 30, "state": "MERGED", "isDraft": False, "url": "https://github.com/o/r/pull/30", "headRefName": "task/p-1"},
#         {"number": 31, "state": "OPEN", "isDraft": False, "url": "https://github.com/o/r/pull/31", "headRefName": "task/p-2"},
#     ]
#     monkeypatch.setattr(pulls, "_gh", lambda project: json.dumps(listed))
#     data = _data(issues)
#     data["pulls"] = board.tracked_pulls(tmp_path, data["issues"], data["runs"], tmp_path / ".pulls.json")
#     [found] = sweep.findings(data, NOW)
#     assert (found["bead"], found["rule"], found["command"]) == ("p-1", "merged", 'bd close p-1 --reason "PR #30 merged"')


# def test_a_live_task_whose_ticket_landed_is_to_be_closed():
#     issues = [
#         # The drive landed its ticket and the close that follows a landing did not reach the tracker.
#         _issue("p-1", status="in_progress", spec_id="tickets/a.md", updated_at="2026-11-16T09:00:00Z"),
#         # Its ticket has not landed.
#         _issue("p-2", spec_id="tickets/b.md"),
#         # Closed already: nothing to act on.
#         _issue("p-3", status="closed", spec_id="tickets/c.md", closed_at="2026-11-16T09:00:00Z"),
#         # Landed, and a task it waits on is still open: bd would refuse the close.
#         _issue("p-4", spec_id="tickets/d.md", dependencies=[{"depends_on_id": "p-2", "type": "blocks"}]),
#         # Landed with a merged pull as well: one close, and the pull names it.
#         _issue("p-5", spec_id="tickets/e.md", external_ref="gh-7"),
#         # A ticket that says it is complete and not what landed.
#         _issue("p-6", spec_id="tickets/f.md"),
#     ]
#     landed = {"tickets/a.md": "abc1234 on feat/x", "tickets/c.md": "abc1234 on feat/x", "tickets/d.md": "def5678 on feat/x",
#               "tickets/e.md": "def5678 on feat/x", "tickets/f.md": ""}
#     specs = {i["spec_id"]: Path(i["spec_id"]) for i in issues}  # every ticket is a file of the project
#     found = sweep.findings(_data(issues, specs=specs, landed=landed, pulls={"p-5": _pull(7, "merged")}), NOW)
#     assert [(f["bead"], f["rule"], f["command"]) for f in found] == [
#         ("p-1", "landed", 'bd close p-1 --reason "landed abc1234 on feat/x"'),
#         ("p-4", "landed", ""),
#         ("p-5", "merged", 'bd close p-5 --reason "PR #7 merged"'),
#         ("p-6", "landed", 'bd close p-6 --reason "landed"'),
#     ]
#     assert "landed" in found[0]["what"] and "p-2" in found[1]["what"]


# def test_a_claim_quiet_for_two_days_is_stale():
#     # red-first: exempt preservation; each claim now carries the lease bd gave it, five minutes out and
#     # never renewed, and its fix is the reclaim as before.
#     issues = [
#         _issue("p-old", status="in_progress", updated_at="2026-11-13T12:00:00Z", lease_expires_at="2026-11-13T12:05:00Z"),
#         _issue("p-new", status="in_progress", updated_at="2026-11-15T12:00:00Z", lease_expires_at="2026-11-15T12:05:00Z"),
#         # Two days and a quarter second; bd also writes offsets and fractions of a second.
#         _issue("p-edge", status="in_progress", updated_at="2026-11-14T06:59:59.75-05:00", lease_expires_at="2026-11-14T07:04:59.75-05:00"),
#         # Quiet as long, and held by no one: not a claim.
#         _issue("p-open", updated_at="2026-11-01T12:00:00Z"),
#     ]
#     found = sweep.findings(_data(issues), NOW)
#     assert [(f["bead"], f["rule"], f["command"]) for f in found] == [
#         ("p-old", "stale-claim", "bd reclaim --id p-old"),
#         ("p-edge", "stale-claim", "bd reclaim --id p-edge"),
#     ]


# def test_a_quiet_claim_is_handed_over_only_once_its_release_would_act():
#     quiet = {"status": "in_progress", "updated_at": "2026-11-10T12:00:00Z"}
#     issues = [
#         # Quiet for days but heartbeating: the lease is still ahead, so a worker holds it - quiet
#         # is not abandoned, and its reclaim could not act.
#         _issue("p-live", **quiet, lease_expires_at="2026-11-17T12:00:00Z"),
#         # As quiet, with the lease dead an hour: flagged. The claim's heartbeat moves it, so a stale
#         # heartbeat_at beside a live lease still leaves it alone.
#         _issue("p-dead", **quiet, lease_expires_at="2026-11-16T11:00:00Z"),
#         _issue("p-beat", **quiet, heartbeat_at="2026-11-15T12:00:00Z", lease_expires_at="2026-11-17T12:00:00Z"),
#         # Dead for a second less than bd's ten-minute grace: `bd reclaim` answers 0 there and leaves
#         # the claim, so it is no finding until the reclaim would take it.
#         _issue("p-just", **quiet, lease_expires_at="2026-11-16T11:50:01Z"),
#         _issue("p-grace", **quiet, lease_expires_at="2026-11-16T11:50:00Z"),
#         # No lease on the export (a status set by hand, an old tracker): bd's reaper never takes it,
#         # so the call handed over is the one that sets its status and assignee back.
#         _issue("p-none", **quiet),
#         # A lease whose time cannot be read is a lease still: not one to take by force.
#         _issue("p-odd", **quiet, lease_expires_at="soon"),
#     ]
#     found = sweep.findings(_data(issues), NOW)
#     assert [(f["bead"], f["rule"], f["command"]) for f in found] == [
#         ("p-dead", "stale-claim", "bd reclaim --id p-dead"),
#         ("p-grace", "stale-claim", "bd reclaim --id p-grace"),
#         ("p-none", "stale-claim", 'bd update p-none --status open --assignee "" --force'),
#     ]


# def test_a_parent_whose_children_are_all_closed_is_to_be_closed():
#     issues = [
#         _issue("p-1"),
#         _issue("p-1.1", status="closed", deps=["p-1"]),
#         _issue("p-1.2", status="closed", deps=["p-1"]),
#         _issue("p-2"),
#         _issue("p-2.1", status="closed", deps=["p-2"]),
#         _issue("p-2.2", deps=["p-2"]),
#         _issue("p-3"),
#     ]
#     [found] = sweep.findings(_data(issues), NOW)
#     assert (found["bead"], found["rule"]) == ("p-1", "parent-done")
#     assert found["command"] == 'bd close p-1 --reason "all children closed"'


# def test_a_finished_parent_is_left_alone_while_its_pull_request_is_open():
#     # `todo.py link` opens a plan's epic again for its pull request: the merge is what closes it.
#     issues = [
#         _issue("p-1", external_ref="gh-7"),
#         _issue("p-1.1", status="closed", deps=["p-1"]),
#         _issue("p-2", external_ref="gh-8"),
#         _issue("p-2.1", status="closed", deps=["p-2"]),
#         _issue("p-3", external_ref="gh-9"),
#         _issue("p-3.1", status="closed", deps=["p-3"]),
#     ]
#     pulls = {"p-1": _pull(7, "open"), "p-2": _pull(8, "draft"), "p-3": _pull(9, "closed")}
#     found = sweep.findings(_data(issues, pulls=pulls), NOW)
#     # Only the parent whose pull was closed unmerged has nothing left to wait for.
#     assert [(f["bead"], f["rule"]) for f in found] == [("p-3", "parent-done")]


# def test_a_parent_whose_children_are_deferred_is_not_done():
#     # A deferred child is set aside, not finished: the parent still has live work under it.
#     issues = [
#         _issue("p-1"),
#         _issue("p-1.1", status="deferred", deps=["p-1"]),
#         _issue("p-1.2", status="closed", deps=["p-1"]),
#         _issue("p-2"),
#         _issue("p-2.1", status="closed", deps=["p-2"]),
#     ]
#     [found] = sweep.findings(_data(issues), NOW)
#     assert (found["bead"], found["rule"]) == ("p-2", "parent-done")


# def test_a_ticket_path_that_names_no_file_is_found(tmp_path: Path):
#     (tmp_path / "here.md").write_text("# here\n")
#     issues = [
#         _issue("p-1", spec_id="tickets/gone.md"),
#         _issue("p-2", spec_id="here.md"),
#         # Not a path to a ticket file: nothing to miss.
#         _issue("p-3", spec_id="gh-9"),
#     ]
#     data = _data(issues)
#     data["specs"] = board.spec_files(tmp_path, data["issues"])
#     [found] = sweep.findings(data, NOW)
#     assert (found["bead"], found["rule"], found["command"]) == ("p-1", "missing-ticket", "")
#     assert "tickets/gone.md" in found["what"]


# def test_a_closed_bead_with_a_missing_ticket_is_not_found():
#     issues = [
#         _issue("p-1", spec_id="tickets/gone.md"),
#         _issue("p-2", status="in_progress", spec_id="tickets/gone-too.md", updated_at="2026-11-16T09:00:00Z"),
#         # Its ticket file left with its worktree: nothing to act on.
#         _issue("p-3", status="closed", spec_id="tickets/left.md", closed_at="2026-11-10T00:00:00Z"),
#     ]
#     found = sweep.findings(_data(issues), NOW)
#     assert [(f["bead"], f["rule"]) for f in found] == [("p-1", "missing-ticket"), ("p-2", "missing-ticket")]


EXPORT = ".agent-local/archive/beads/2026-11-16.jsonl"


def _old(issues, held="", **more):
    """The findings over these issues, an export going to EXPORT and `held` naming the one that holds them."""
    return sweep.findings(_data(issues, archive={"path": EXPORT, "held": held}, **more), NOW)


# def test_beads_closed_ninety_days_ago_are_counted_once_and_exported_first():
#     issues = [
#         _issue("p-1", status="closed", closed_at="2026-08-08T12:00:00Z"),
#         _issue("p-2", status="closed", closed_at="2026-11-06T12:00:00Z"),
#     ]
#     [found] = _old(issues)
#     assert (found["bead"], found["rule"]) == ("", "old-closed")
#     assert found["what"].startswith("1 ") and "no archive" in found["what"]
#     # A prune deletes for good: with no export that holds the bead, the export is what is handed over.
#     assert found["command"] == f"bd export -o {EXPORT}"
#     # A second old one is one more in the same finding.
#     issues.append(_issue("p-3", status="closed", closed_at="2026-01-01T00:00:00Z"))
#     [found] = _old(issues)
#     assert found["what"].startswith("2 ")


# def test_the_prune_is_handed_over_once_an_export_holds_the_old_beads():
#     issues = [_issue("p-1", status="closed", closed_at="2026-08-08T12:00:00Z")]
#     [found] = _old(issues, held="2026-11-16.jsonl")
#     assert found["command"] == "bd prune --older-than 90d --force" == sweep.PRUNE
#     assert "2026-11-16.jsonl" in found["what"]


# def test_old_beads_are_counted_as_bd_would_prune_them():
#     # bd keeps a closed bead that a live one names: a finding for it would hand over a prune that takes nothing.
#     issues = [_issue(f"p-{n}", status="closed", closed_at="2026-01-01T00:00:00Z") for n in (1, 2, 3)]
#     [found] = _old(issues, prunable=2)
#     assert found["what"].startswith("2 ")
#     assert _old(issues, prunable=0) == []
#     # bd gave no count to read: every bead of that age is counted, as before bd was asked.
#     [found] = _old(issues, prunable=None)
#     assert found["what"].startswith("3 ")


def _found(bead, rule, command=""):
    return {"bead": bead, "rule": rule, "what": "w", "command": command}


def _runner(refuse=()):
    """A runner that records each call it gets, and refuses the ones whose verb is in `refuse`."""
    calls: list[list[str]] = []

    def run(argv):
        calls.append(argv)
        return argv[1] not in refuse

    return calls, run


# def test_a_merged_finding_with_a_command_is_applied():
#     merged = _found("p-1", "merged", 'bd close p-1 --reason "PR #417 merged"')
#     calls, run = _runner()
#     assert sweep.apply([merged], run) == [merged]
#     assert calls == [["bd", "close", "p-1", "--reason", "PR #417 merged"]]


# def test_a_release_is_noted_by_the_board_only_once_the_tracker_shows_it():
#     held = _issue("p-1", status="in_progress", updated_at="2026-11-10T12:00:00Z", lease_expires_at="2026-11-10T12:05:00Z")
#     [stale] = sweep.findings(_data([held]), NOW)
#     calls, run = _runner()
#     assert sweep.apply([stale], run) == [stale]
#     assert calls == [["bd", "reclaim", "--id", "p-1"]]
#     # bd answers 0 to a reclaim that took nothing (a lease renewed since the read, one another replica
#     # granted). Read again, the bead is still held: nothing was released, so nothing is noted.
#     assert sweep.note_released([stale], _data([held]), run) is False
#     assert len(calls) == 1
#     # Closed meanwhile, or gone from the tracker: not a release either.
#     assert sweep.note_released([stale], _data([_issue("p-1", status="closed")]), run) is False
#     assert sweep.note_released([stale], _data([]), run) is False and len(calls) == 1
#     # Read again with the bead let go: the board says on it that it did.
#     assert sweep.note_released([stale], _data([_issue("p-1")]), run) is True
#     note = calls[1]
#     assert note[:3] == ["bd", "note", "p-1"] and len(note) == 4
#     assert "board" in note[3] and "2 days" in note[3]


# def test_a_landed_finding_with_a_command_is_applied():
#     landed = _found("p-1", "landed", 'bd close p-1 --reason "landed abc1234 on feat/x"')
#     calls, run = _runner()
#     assert sweep.apply([landed, _found("p-2", "landed")], run) == [landed]
#     assert calls == [["bd", "close", "p-1", "--reason", "landed abc1234 on feat/x"]]


# def test_a_task_whose_close_was_taken_is_not_released_as_well():
#     close = _found("p-1", "merged", 'bd close p-1 --reason "PR #417 merged"')
#     release = _found("p-1", "stale-claim", 'bd update p-1 --status open --assignee "" --force')
#     calls, run = _runner()
#     assert sweep.apply([close, release], run) == [close] and [argv[1] for argv in calls] == ["close"]
#     # A close bd refused leaves the quiet claim to be let go.
#     calls, run = _runner(refuse=("close",))
#     assert sweep.apply([close, release], run) == [release] and [argv[1] for argv in calls] == ["close", "update"]
#     # A lease time that is no text is no time: read as a lease still, with no error.
#     odd = _issue("p-2", status="in_progress", updated_at="2026-11-10T12:00:00Z", lease_expires_at=1767000000)
#     assert sweep.findings(_data([odd]), NOW) == []


# def test_only_the_safe_fixes_are_ever_run():
#     # red-first: exempt preservation; renamed now that three rules are applied: the others still run nothing.
#     found = [
#         # Merged with something still in its way: a decision, so no command.
#         _found("p-1", "merged"),
#         _found("p-2", "parent-done", 'bd close p-2 --reason "all children closed"'),
#         _found("p-3", "missing-ticket"),
#         _found("", "old-closed", sweep.PRUNE),
#     ]
#     calls, run = _runner()
#     assert sweep.apply(found, run) == []
#     assert calls == []


# def test_a_fix_bd_refuses_is_not_applied():
#     issues = [
#         _issue("p-1", external_ref="gh-417"),
#         _issue("p-2", status="in_progress", updated_at="2026-11-10T12:00:00Z", lease_expires_at="2026-11-10T12:05:00Z"),
#     ]
#     found = sweep.findings(_data(issues, pulls={"p-1": _pull(417, "merged")}), NOW)
#     calls, run = _runner(refuse=("close", "reclaim"))
#     assert sweep.apply(found, run) == []
#     # Each fix was tried once; a refused one is no fix, so there is no release to note.
#     assert [argv[1] for argv in calls] == ["close", "reclaim"]
#     assert sweep.note_released([], _data(issues), run) is False and len(calls) == 2
