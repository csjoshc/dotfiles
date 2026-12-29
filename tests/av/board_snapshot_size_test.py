"""The board snapshot's size: closed history past the prune horizon leaves the payload.

`views.snapshot` is the revision seam every published view goes through, so trimming there is
what keeps a year's closed beads out of `board.json` and the opening stream snapshot. The List
still shows closed work inside the horizon (the Done column folds at `rules.done_days`, the
payload does not), and a prune finding naming a trimmed bead still stands.
"""

import json
from datetime import UTC, datetime, timedelta

import pytest
from avlib import views
from board_support import _issue, _shape

pytestmark = pytest.mark.pure


def test_the_snapshot_drops_closed_history_past_the_prune_horizon():
    now = datetime.now(UTC)
    kept = [
        _issue("p-open", title="open"),
        _issue("p-recent", title="recent", status="closed", closed_at=now.isoformat()),
        _issue("p-89", title="89", status="closed", closed_at=(now - timedelta(days=89)).isoformat()),
        _issue("p-linked", title="linked", deps=[("p-91", "blocks")]),
        _issue("p-child", title="child", deps=[("p-old-0", "parent-child")]),
    ]
    old = [
        _issue(f"p-old-{index}", title=f"OLDMARKER{index} " + "x" * 200,
               status="closed", closed_at="2020-01-01T00:00:00Z")
        for index in range(200)
    ] + [_issue("p-91", title="91", status="closed", closed_at=(now - timedelta(days=91)).isoformat())]
    data = _shape([*kept, *old])
    data["findings"] = [{
        "bead": "p-old-0", "rule": "prune", "what": "closed long ago",
        "command": "bd prune --older-than 90d --force",
    }]

    snap = views.snapshot([("r1", "repo", data)])

    assert {task["id"] for task in snap["tasks"]} == {"p-open", "p-recent", "p-89", "p-linked", "p-child"}
    # A kept child of a trimmed parent snapshots without naming the gone parent as its epic.
    child = next(task for task in snap["tasks"] if task["id"] == "p-child")
    assert child["epic"] is None
    # A kept task's link to a trimmed bead is filtered with it, not left dangling into the payload.
    linked = next(task for task in snap["tasks"] if task["id"] == "p-linked")
    assert linked["needs"] == [] and linked["blocked_by"] == ""
    payload = json.dumps(snap)
    assert "OLDMARKER" not in payload
    # Two kept tasks and one finding: nothing like the 200 dropped views' worth of text.
    assert len(payload) < 10_000
    # The prune prompt for a trimmed bead survives the trim.
    assert snap["repos"][0]["findings"][0]["uid"] == "r1/p-old-0"
