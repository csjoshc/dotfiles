"""messages.create's parent: a New task made in an epic's lane of the board joins that epic, on the tracker in memory."""


import copy
import re

import pytest
from act_support import Host, Tracker
from avlib.act import messages, press

pytestmark = pytest.mark.pure


def made(tracker: Tracker, before: set[str]) -> dict:
    """The one bead the tracker holds now that it did not hold in `before`."""
    [bead] = set(tracker.bd.beads) - before
    return tracker.bd.beads[bead]


def test_a_task_is_created_under_its_epic(tracker: Tracker, host: Host):
    epic = tracker.bd.create("the epic", "epic")
    before = set(tracker.bd.beads)

    answer = messages.create(tracker.project, "a child", "", None, epic)

    [(_, argv)] = tracker.calls
    # The parent is one element of the argv, after --parent: no shell reads it.
    assert argv[argv.index("--parent") + 1] == epic
    bead = made(tracker, before)
    assert answer["done"] and answer["bead"] == bead["id"]
    assert {"issue_id": bead["id"], "depends_on_id": epic, "type": "parent-child"} in bead["dependencies"]


@pytest.mark.parametrize("parent", ["-rf", "--help", "../etc/passwd", "/tmp/x", 42, "42", ["t-1"], "t-1 t-2", "t-1\n"])
def test_a_parent_that_is_no_bead_id_is_refused(tracker: Tracker, host: Host, parent: object):
    before = copy.deepcopy(tracker.bd.beads)

    with pytest.raises(press.Refused, match=re.escape("a task's parent is the id of a bead, such as dotfiles-1a4")):
        messages.create(tracker.project, "a child", "", None, parent)

    assert tracker.calls == [] and tracker.bd.beads == before



def test_an_unknown_parent_creates_nothing(tracker: Tracker, host: Host):
    before = copy.deepcopy(tracker.bd.beads)

    answer = messages.create(tracker.project, "a child", "", None, "t-999")

    assert not answer["done"] and answer["bead"] == ""
    assert answer["said"] == "Nothing created: Error: parent issue t-999 not found"
    assert tracker.bd.beads == before



@pytest.mark.parametrize("parent", [None, ""])
def test_a_create_without_a_parent_is_unchanged(tracker: Tracker, host: Host, parent: object):
    messages.create(tracker.project, "plain", "d", None, parent)

    [(_, argv)] = tracker.calls
    assert argv == ["bd", "create", "--title", "plain", "--description", "d", "--silent"]

