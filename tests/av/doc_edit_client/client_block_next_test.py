"""The `block` slice beyond one box: a cell box edits its words inside the row, and a click on
another block queues it behind the open box's save. The phase table of a single box is
`client_block_test.py`; each case here is a state and the calls sent to it, and an arrival of the
file is written as a literal."""
import pytest

BLOCK = """
const { actions, reducer } = await load("state/block.js");
return given.map(({ state, calls }) => {
  let { file, block } = state;
  return calls.map((call) => {
    const action = call[0] === "raw" ? call[1] : actions[call[0]](...call.slice(1));
    const next = reducer({ ...state, file, block }, action);
    const seen = { same: next === block, block: next };
    block = next;
    if (action.type === "fileArrived") file = { ...file, text: action.text, rev: action.rev };
    return seen;
  });
});
"""

TEXT = "a\nb\nc\nd\ne\n"
HELD = "Save or cancel this edit first"
NOT_SAVED = "Not saved: the page server did not answer. Your text is kept."


def box(lines, was, draft, phase="open", asked=None, said=None, disk=None):
    """A box as the slice holds it; `asked` is its `from`, the phase Cancel was asked in."""
    return {"lines": lines, "was": was, "draft": draft, "phase": phase, "from": asked, "said": said, "disk": disk}


def state(block=None, text=TEXT):
    """A literal of the four slices: a file the page has drawn at revision r1."""
    file = {"path": "/tmp/plan.md", "name": "plan.md", "text": text, "rev": "r1", "drawn": "r1", "editable": True, "why": ""}
    return {"file": file, "mode": {"name": "edit"}, "block": block, "notice": None}


def queued(held, lines):
    """A box that holds a change, with the block a click on another one queued behind its save."""
    return {**held, "next": {"lines": lines, "cell": None}}


def arrival(text, rev="r2"):
    """A `fileArrived` action literal, as the `file` slice makes it: a new revision the page drew."""
    return ["raw", {"type": "fileArrived", "text": text, "rev": rev, "editable": True, "why": "", "drawn": rev}]


def one(run_node, cases):
    """What one call answers in each `(state, call)` of `cases`."""
    seen = run_node(BLOCK, [{"state": given, "calls": [call]} for given, call in cases])
    return [calls[0] for calls in seen]


SAVING = box("3", "c", "C", "saving")
FAILED = box("3", "c", "C", "failed", said=NOT_SAVED)
ASKED_OPEN = box("3", "c", "C", "asking", asked="open")


@pytest.mark.slow
def test_a_cell_box_edits_its_words_inside_the_row_and_keeps_its_offsets(run_node):
    row = "| a | b |"
    cell = {"start": 2, "end": 3}
    opened = {"lines": "1", "was": row, "draft": row, "phase": "open", "from": None, "said": None, "disk": None, "cell": cell}
    answers = one(
        run_node,
        [
            # A cell click opens the row line, the field's words cut out of it by the cell.
            (state(text=row + "\n"), ["blockOpened", "1", cell]),
            # Typing is the row with those words replaced; the cell's end moves with them.
            (state(opened, text=row + "\n"), ["blockTyped", "| xy | b |"]),
        ],
    )
    assert answers[0]["block"] == opened
    assert answers[1]["block"] == {**opened, "draft": "| xy | b |", "cell": {"start": 2, "end": 4}}
    # A reload keeps the cell's offsets and drops the queue, which no save of the page is behind.
    [restored] = one(
        run_node,
        [(state(text=row + "\n"), ["restored", {"mode": {"name": "edit"}, "block": {**opened, "next": {"lines": "2", "cell": None}}}])],
    )
    assert restored["block"] == opened
    # A row that changed on disk is another row: taking it drops the cell's offsets.
    [taken] = one(
        run_node,
        [(state({**opened, "phase": "stale", "disk": "| x | b |"}, text="| x | b |\n"), ["diskTextTaken"])],
    )
    assert taken["block"] == {"lines": "1", "was": "| x | b |", "draft": "| x | b |", "phase": "open", "from": None, "said": None, "disk": None}


@pytest.mark.slow
def test_a_queued_block_follows_its_text_when_a_draw_lands_before_the_save_answer(run_node):
    # The click queued line 5 of the text the save was asked on; the draw adds a line above it
    # before the answer, so the queued block is line 6 in the text the page now holds.
    calls = [["blockOpened", "5"], arrival("X\na\nb\nc\nd\ne\n"), ["blockSaved", "3"]]
    [[_queued, _arrived, last]] = run_node(BLOCK, [{"state": state(box("3", "c", "C")), "calls": calls}])
    assert last["block"] == box("6", "e", "e")


@pytest.mark.slow
def test_a_cell_whose_row_changed_is_not_put_back_whole(run_node):
    # The row on disk holds a sibling cell's change: replacing it with the old row would undo that.
    stale = {**box("1", "| a | b |", "| A | b |", "stale", disk="| a | X |"), "cell": {"start": 2, "end": 3}}
    [seen] = one(run_node, [(state(stale, text="| a | X |\n"), ["diskTextReplaced"])])
    assert seen["block"] == {**stale, "said": "Not replaced: the row changed on disk. Use the text on disk, then edit the cell."}


@pytest.mark.slow
def test_the_queue_opens_the_next_block_and_a_refused_or_failed_save_drops_it(run_node):
    answers = one(
        run_node,
        [
            (state(queued(SAVING, "5")), ["blockSaved", "3"]),
            (state({**queued(ASKED_OPEN, "5"), "said": HELD}), ["discardChosen"]),
            (state(queued(SAVING, "5")), ["blockRefused"]),
            (state(queued(SAVING, "5")), ["blockFailed", NOT_SAVED]),
        ],
    )
    assert [seen["block"] for seen in answers] == [
        box("5", "e", "e"),
        box("5", "e", "e"),
        box("3", "c", "C", "stale", disk="c"),
        FAILED,
    ]
