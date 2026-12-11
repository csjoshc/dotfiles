"""`av board sweep`: what on the board needs attention, and the bd call that fixes it. Pure.

Each per-bead rule is a row of `_FINDINGS`: the issues, what `collect` adds to the board's data, the
findings expected, and the words their sentence must carry. The tracker's old beads, the pull a run
branch names, the fixes `apply` runs and the note `note_released` writes follow in their own tests.
"""

import json
from datetime import UTC, datetime
from pathlib import Path

import pytest
from avlib import pulls, sweep  # pulls: the one test that reads it builds its own
from avlib.board import inputs
from avlib.board import state as board_state

pytestmark = pytest.mark.pure

NOW = datetime(2026, 11, 16, 12, 0, tzinfo=UTC)
# A claim quiet for six days: the update time every release case below starts from.
QUIET = {"status": "in_progress", "updated_at": "2026-11-10T12:00:00Z"}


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
    return {**board_state.shape("\n".join(json.dumps(i) for i in issues), "[]"), **more}


def _pull(number, state):
    return {"number": number, "state": state, "url": f"https://github.com/o/r/pull/{number}"}


_FINDINGS = [
    (
        [
            _issue("p-1", external_ref="gh-417"),
            _issue("p-2", external_ref="gh-12"),
            # Closed already: its merged pull is nothing to act on.
            _issue("p-3", status="closed", external_ref="gh-9"),
        ],
        {"pulls": {"p-1": _pull(417, "merged"), "p-2": _pull(12, "open"), "p-3": _pull(9, "merged")}},
        [("p-1", "merged", 'bd close p-1 --reason "PR #417 merged"')],
        ((0, "417"),),
        "a live bead whose pull merged is closed",
    ),
    (
        [
            _issue("p-1", external_ref="gh-455"),
            _issue("p-2", status="closed", external_ref="gh-9"),
            # A task it waits on is still open: bd would refuse the close.
            _issue("p-3", external_ref="gh-8", dependencies=[{"depends_on_id": "p-1", "type": "blocks"}]),
        ],
        {"pulls": {"p-1": _pull(455, "closed"), "p-2": _pull(9, "closed"), "p-3": _pull(8, "closed")}},
        [
            ("p-1", "closed-pull", 'bd close p-1 --reason "PR #455 closed unmerged"'),
            ("p-3", "closed-pull", ""),
        ],
        ((0, "455"), (1, "p-1")),
        "a pull closed unmerged is flagged, and its close stays a decision",
    ),
    (
        [
            # The drive landed its ticket and the close that follows a landing did not reach the tracker.
            _issue("p-1", status="in_progress", spec_id="tickets/a.md", updated_at="2026-11-16T09:00:00Z"),
            _issue("p-2", spec_id="tickets/b.md"),
            _issue("p-3", status="closed", spec_id="tickets/c.md", closed_at="2026-11-16T09:00:00Z"),
            # Landed, and a task it waits on is still open: bd would refuse the close.
            _issue("p-4", spec_id="tickets/d.md", dependencies=[{"depends_on_id": "p-2", "type": "blocks"}]),
            # Landed with a merged pull as well: one close, and the pull names it.
            _issue("p-5", spec_id="tickets/e.md", external_ref="gh-7"),
            # A ticket that says it is complete and not what landed.
            _issue("p-6", spec_id="tickets/f.md"),
        ],
        {
            "specs": {f"tickets/{name}.md": Path(f"tickets/{name}.md") for name in "abcdef"},
            "landed": {
                "tickets/a.md": "abc1234 on feat/x",
                "tickets/c.md": "abc1234 on feat/x",
                "tickets/d.md": "def5678 on feat/x",
                "tickets/e.md": "def5678 on feat/x",
                "tickets/f.md": "",
            },
            "pulls": {"p-5": _pull(7, "merged")},
        },
        [
            ("p-1", "landed", 'bd close p-1 --reason "landed abc1234 on feat/x"'),
            ("p-4", "landed", ""),
            ("p-5", "merged", 'bd close p-5 --reason "PR #7 merged"'),
            ("p-6", "landed", 'bd close p-6 --reason "landed"'),
        ],
        ((0, "landed"), (1, "p-2")),
        "a ticket that landed is closed, unless something keeps it open",
    ),
    (
        [
            _issue("p-old", status="in_progress", updated_at="2026-11-13T12:00:00Z", lease_expires_at="2026-11-13T12:05:00Z"),
            _issue("p-new", status="in_progress", updated_at="2026-11-15T12:00:00Z", lease_expires_at="2026-11-15T12:05:00Z"),
            # Two days and a quarter second; bd also writes offsets and fractions of a second.
            _issue("p-edge", status="in_progress", updated_at="2026-11-14T06:59:59.75-05:00", lease_expires_at="2026-11-14T07:04:59.75-05:00"),
            # Quiet as long, and held by no one: not a claim.
            _issue("p-open", updated_at="2026-11-01T12:00:00Z"),
        ],
        {},
        [("p-old", "stale-claim", "bd reclaim --id p-old"), ("p-edge", "stale-claim", "bd reclaim --id p-edge")],
        (),
        "a claim quiet for two days is stale",
    ),
    (
        [
            # Quiet for days but heartbeating: a worker holds it, and its reclaim could not act.
            _issue("p-live", **QUIET, lease_expires_at="2026-11-17T12:00:00Z"),
            _issue("p-dead", **QUIET, lease_expires_at="2026-11-16T11:00:00Z"),
            _issue("p-beat", **QUIET, heartbeat_at="2026-11-15T12:00:00Z", lease_expires_at="2026-11-17T12:00:00Z"),
            # Dead for a second less than bd's ten-minute grace: `bd reclaim` answers 0 there.
            _issue("p-just", **QUIET, lease_expires_at="2026-11-16T11:50:01Z"),
            _issue("p-grace", **QUIET, lease_expires_at="2026-11-16T11:50:00Z"),
            # No lease on the export (a status set by hand, an old tracker): set the status back instead.
            _issue("p-none", **QUIET),
            # A lease whose time cannot be read is a lease still.
            _issue("p-odd", **QUIET, lease_expires_at="soon"),
            _issue("p-int", **QUIET, lease_expires_at=1767000000),
        ],
        {},
        [
            ("p-dead", "stale-claim", "bd reclaim --id p-dead"),
            ("p-grace", "stale-claim", "bd reclaim --id p-grace"),
            ("p-none", "stale-claim", 'bd update p-none --status open --assignee "" --force'),
        ],
        (),
        "a quiet claim is handed over only once its release would act",
    ),
    (
        [
            _issue("p-1"),
            _issue("p-1.1", status="closed", deps=["p-1"]),
            _issue("p-1.2", status="closed", deps=["p-1"]),
            _issue("p-2"),
            _issue("p-2.1", status="closed", deps=["p-2"]),
            _issue("p-2.2", deps=["p-2"]),
            _issue("p-3"),
        ],
        {},
        [("p-1", "parent-done", 'bd close p-1 --reason "all children closed"')],
        (),
        "a parent whose children are all closed is closed",
    ),
    (
        [
            _issue("p-1", external_ref="gh-7"),
            _issue("p-1.1", status="closed", deps=["p-1"]),
            _issue("p-2", external_ref="gh-8"),
            _issue("p-2.1", status="closed", deps=["p-2"]),
            _issue("p-3", external_ref="gh-9"),
            _issue("p-3.1", status="closed", deps=["p-3"]),
        ],
        {"pulls": {"p-1": _pull(7, "open"), "p-2": _pull(8, "draft"), "p-3": _pull(9, "closed")}},
        [("p-3", "parent-done", 'bd close p-3 --reason "all children closed"')],
        (),
        "a finished parent waits while its pull request is open",
    ),
    (
        [
            _issue("p-1"),
            _issue("p-1.1", status="deferred", deps=["p-1"]),
            _issue("p-1.2", status="closed", deps=["p-1"]),
            _issue("p-2"),
            _issue("p-2.1", status="closed", deps=["p-2"]),
        ],
        {},
        [("p-2", "parent-done", 'bd close p-2 --reason "all children closed"')],
        (),
        "a deferred child is live work",
    ),
    (
        [
            _issue("p-1", spec_id="tickets/gone.md"),
            _issue("p-2", status="in_progress", spec_id="tickets/gone-too.md", updated_at="2026-11-16T09:00:00Z"),
            # Its ticket file left with its worktree: nothing to act on.
            _issue("p-3", status="closed", spec_id="tickets/left.md", closed_at="2026-11-10T00:00:00Z"),
        ],
        {"specs": {}},
        [("p-1", "missing-ticket", ""), ("p-2", "missing-ticket", "")],
        (),
        "a ticket path that names no file is found, a closed bead left alone",
    ),
    (
        [
            _issue("p-1", status="in_progress",
                   metadata={"av_branch": "task/p-1", "av_reattach_failed": "its worktree /r/.worktrees/p-1 is gone"}),
            # A mark kept empty is not set, and a closed task's is nothing to act on.
            _issue("p-2", status="in_progress", metadata={"av_branch": "task/p-2", "av_reattach_failed": ""}),
            _issue("p-3", status="closed", closed_at="2026-11-10T00:00:00Z",
                   metadata={"av_branch": "task/p-3", "av_reattach_failed": "the model refused"}),
        ],
        {},
        [("p-1", "reattach-failed", "")],
        ((0, "could not be reattached"), (0, "its worktree /r/.worktrees/p-1 is gone")),
        "a failed reattach is an attention finding with its reason",
    ),
]


@pytest.mark.parametrize(
    ("issues", "more", "expected", "said"), [pytest.param(*row[:4], id=row[4]) for row in _FINDINGS]
)
def test_findings(issues, more, expected, said):
    found = sweep.findings(_data(issues, **more), NOW)
    assert [(f["bead"], f["rule"], f["command"]) for f in found] == expected
    for at, words in said:
        assert words in found[at]["what"], (at, words, found[at]["what"])


def test_a_ticket_file_the_project_has_is_no_finding(tmp_path: Path):
    (tmp_path / "here.md").write_text("# here\n")
    issues = [
        _issue("p-1", spec_id="tickets/gone.md"),
        _issue("p-2", spec_id="here.md"),
        # Not a path to a ticket file: nothing to miss.
        _issue("p-3", spec_id="gh-9"),
    ]
    data = _data(issues)
    data["specs"] = inputs.spec_files(tmp_path, data["issues"])
    [found] = sweep.findings(data, NOW)
    assert (found["bead"], found["rule"], found["command"]) == ("p-1", "missing-ticket", "")
    assert "tickets/gone.md" in found["what"]


def test_a_run_branch_names_the_pull(tmp_path: Path, monkeypatch):
    """No ref on either bead: each pull is found by the branch its run record names."""
    issues = [
        _issue("p-1", status="in_progress", metadata={"av_branch": "task/p-1"}),
        _issue("p-2", status="in_progress", metadata={"av_branch": "task/p-2"}),
    ]
    listed = [
        {"number": 30, "state": "MERGED", "isDraft": False, "url": "https://github.com/o/r/pull/30", "headRefName": "task/p-1"},
        {"number": 31, "state": "OPEN", "isDraft": False, "url": "https://github.com/o/r/pull/31", "headRefName": "task/p-2"},
    ]
    monkeypatch.setattr(pulls, "_gh", lambda project: json.dumps(listed))
    data = _data(issues)
    data["pulls"] = inputs.tracked_pulls(tmp_path, data["issues"], data["runs"], tmp_path / ".pulls.json")
    [found] = sweep.findings(data, NOW)
    assert (found["bead"], found["rule"], found["command"]) == ("p-1", "merged", 'bd close p-1 --reason "PR #30 merged"')


EXPORT = ".agent-local/archive/beads/2026-11-16.jsonl"


def _old(issues, held="", **more):
    """The findings over these issues, an export going to EXPORT and `held` naming the one that holds them."""
    return sweep.findings(_data(issues, archive={"path": EXPORT, "held": held}, **more), NOW)


def test_old_closed_beads_are_exported_before_they_are_pruned():
    issues = [
        _issue("p-1", status="closed", closed_at="2026-08-08T12:00:00Z"),
        _issue("p-2", status="closed", closed_at="2026-11-06T12:00:00Z"),
    ]
    [found] = _old(issues)
    assert (found["bead"], found["rule"]) == ("", "old-closed")
    assert found["what"].startswith("1 ") and "no archive" in found["what"]
    # A prune deletes for good: with no export that holds the bead, the export is what is handed over.
    assert found["command"] == f"bd export -o {EXPORT}"
    # A second old one is one more in the same finding.
    issues.append(_issue("p-3", status="closed", closed_at="2026-01-01T00:00:00Z"))
    [found] = _old(issues)
    assert found["what"].startswith("2 ")
    # An export that holds them hands over the prune.
    [found] = _old(issues, held="2026-11-16.jsonl")
    assert found["command"] == "bd prune --older-than 90d --force" == sweep.PRUNE
    assert "2026-11-16.jsonl" in found["what"]


def test_old_beads_are_counted_as_bd_would_prune_them():
    # bd keeps a closed bead that a live one names: a finding for it would hand over a prune that takes nothing.
    issues = [_issue(f"p-{n}", status="closed", closed_at="2026-01-01T00:00:00Z") for n in (1, 2, 3)]
    assert _old(issues, prunable=2)[0]["what"].startswith("2 ")
    assert _old(issues, prunable=0) == []
    # bd gave no count to read: every bead of that age is counted, as before bd was asked.
    assert _old(issues, prunable=None)[0]["what"].startswith("3 ")


def _found(bead, rule, command=""):
    return {"bead": bead, "rule": rule, "what": "w", "command": command}


def _runner(refuse=()):
    """A runner that records each call it gets, and refuses the ones whose verb is in `refuse`."""
    calls: list[list[str]] = []

    def run(argv):
        calls.append(argv)
        return argv[1] not in refuse

    return calls, run


def test_apply_runs_the_fixes_that_follow_from_facts():
    merged = _found("p-1", "merged", 'bd close p-1 --reason "PR #417 merged"')
    landed = _found("p-2", "landed", 'bd close p-2 --reason "landed abc1234 on feat/x"')
    # A fix that needs a decision: no command, a finished parent that may get more children, a missing
    # ticket with no one fix, and a prune that deletes for good.
    decisions = [
        _found("p-3", "merged"),
        _found("p-4", "parent-done", 'bd close p-4 --reason "all children closed"'),
        _found("p-5", "missing-ticket"),
        _found("", "old-closed", sweep.PRUNE),
    ]
    calls, run = _runner()
    assert sweep.apply([merged, *decisions, landed], run) == [merged, landed]
    assert calls == [
        ["bd", "close", "p-1", "--reason", "PR #417 merged"],
        ["bd", "close", "p-2", "--reason", "landed abc1234 on feat/x"],
    ]


def test_a_close_taken_is_not_also_released():
    close = _found("p-1", "merged", 'bd close p-1 --reason "PR #417 merged"')
    release = _found("p-1", "stale-claim", 'bd update p-1 --status open --assignee "" --force')
    calls, run = _runner()
    assert sweep.apply([close, release], run) == [close] and [argv[1] for argv in calls] == ["close"]
    # A close bd refused leaves the quiet claim to be let go.
    calls, run = _runner(refuse=("close",))
    assert sweep.apply([close, release], run) == [release] and [argv[1] for argv in calls] == ["close", "update"]


def test_note_released_notes_only_a_bead_the_tracker_shows_open():
    held = _issue("p-1", **QUIET, lease_expires_at="2026-11-10T12:05:00Z")
    [stale] = sweep.findings(_data([held]), NOW)
    calls, run = _runner()
    assert sweep.apply([stale], run) == [stale]
    assert calls == [["bd", "reclaim", "--id", "p-1"]]
    # bd answers 0 to a reclaim that took nothing: read again, the bead is still held, so nothing is noted.
    assert sweep.note_released([stale], _data([held]), run) is False
    # Closed meanwhile, or gone from the tracker: not a release either.
    assert sweep.note_released([stale], _data([_issue("p-1", status="closed")]), run) is False
    assert sweep.note_released([stale], _data([]), run) is False and len(calls) == 1
    # Read again with the bead let go: the board says on it that it did.
    assert sweep.note_released([stale], _data([_issue("p-1")]), run) is True
    note = calls[1]
    assert note[:3] == ["bd", "note", "p-1"] and len(note) == 4
    assert "board" in note[3] and "2 days" in note[3]
