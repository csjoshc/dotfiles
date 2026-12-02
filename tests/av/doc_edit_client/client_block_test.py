"""The `block` slice: the box that is open on a block of the doc, or none. Its reducer is the phase
table: what a box becomes on each action, in each phase it can be in. The table is copied below as
literal rows, one cell a case, and each state is a literal of the four slices. An arrival of the
file is an action of the `file` slice, written here as a literal."""

# Each case is a state and the calls sent to it one after the other; each call answers the box
# and whether it is the very object the reducer was handed. The calls after an arrival meet its
# text and revision as the file the page holds, which is the `file` slice's part of an arrival.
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
# What a save says when the file changed while it was on its way and the refusal leaves
# the box open: it was not saved, the draft is kept, and Save is live.
OUTRUN = "Not saved: the file changed while saving. Your text is kept; save again."


def box(lines, was, draft, phase="open", asked=None, said=None, disk=None):
    """A box as the slice holds it; `asked` is its `from`, the phase Cancel was asked in."""
    return {"lines": lines, "was": was, "draft": draft, "phase": phase, "from": asked, "said": said, "disk": disk}


def state(block=None, text=TEXT, mode="edit"):
    """A literal of the four slices: a file the page has drawn at revision r1."""
    file = {"path": "/tmp/plan.md", "name": "plan.md", "text": text, "rev": "r1", "drawn": "r1", "editable": True}
    return {"file": {**file, "why": ""}, "mode": {"name": mode}, "block": block, "notice": None}


def arrival(text, rev="r2"):
    """A `fileArrived` action literal, as the `file` slice makes it: a new revision the page has drawn.
    It carries no `path`, as an arrival of the page's event does not."""
    return ["raw", {"type": "fileArrived", "text": text, "rev": rev, "editable": True, "why": "", "drawn": rev}]


def one(run_node, cases):
    """What one call answers in each `(state, call)` of `cases`."""
    seen = run_node(BLOCK, [{"state": given, "calls": [call]} for given, call in cases])
    return [calls[0] for calls in seen]


def boxes(run_node, cases):
    """The box after each call of each `(state, calls)` of `cases`."""
    seen = run_node(BLOCK, [{"state": given, "calls": calls} for given, calls in cases])
    return [[call["block"] for call in calls] for calls in seen]


def test_an_unrelated_draw_keeps_a_draft_that_trims_the_end_of_its_block(run_node):
    shortened = box("2-3", "b\nc", "b")
    [[after]] = boxes(run_node, [(state(shortened), [arrival(TEXT + "elsewhere\n")])])
    assert after == shortened


# The text of most cases, and the same text with the box's line 3 changed on disk and deleted.
CHANGED = "a\nb\nx\nd\ne\n"
DELETED = "a\nb\nd\ne\n"

# The columns of the table: a box on line 3 in each phase. `asking` is one column of the table and
# four here, one for each phase Cancel can be asked in.
CLEAN = box("3", "c", "c")
MINE = box("3", "c", "C")
ASKED_OPEN = box("3", "c", "C", "asking", asked="open")
ASKED_FAILED = box("3", "c", "C", "asking", asked="failed", said=NOT_SAVED)
ASKED_STALE = box("3", "c", "C", "asking", asked="stale")
ASKED_GONE = box("3", "c", "C", "asking", asked="gone")
SAVING = box("3", "c", "C", "saving")
FAILED = box("3", "c", "C", "failed", said=NOT_SAVED)
STALE = box("3", "c", "C", "stale", disk="x")
GONE = box("3", "c", "C", "gone")
COLUMNS = {
    "closed": state(),
    "clean": state(CLEAN),
    "changed": state(MINE),
    "asking, asked in open": state(ASKED_OPEN),
    "asking, asked in failed": state(ASKED_FAILED),
    "asking, asked in stale": state(ASKED_STALE, text=CHANGED),
    "asking, asked in gone": state(ASKED_GONE, text=DELETED),
    "saving": state(SAVING),
    "failed": state(FAILED),
    "stale": state(STALE, text=CHANGED),
    "gone": state(GONE, text=DELETED),
}

# A cell the action is ignored in, and the one cell no action reaches: `place` says `saved` only of
# a draft that differs from the old text, so no arrival is `saved` for a box with no change.
SAME = "-"
NEVER = "never"


def said(held):
    return {**held, "said": HELD}


STORED = box("2", "b", "B")

# The table: a row is its name, the mode, the call, and its cell under each column in the order
# above. A cell is SAME, None for no box, or the box the action leaves.
TABLE = [
    (
        "blockOpened on another block, Edit on",
        "edit",
        ["blockOpened", "5"],
        [box("5", "e", "e"), box("5", "e", "e"), said(MINE)]
        + [said(ASKED_OPEN), said(ASKED_FAILED), said(ASKED_STALE), said(ASKED_GONE)]
        + [said(SAVING), said(FAILED), said(STALE), said(GONE)],
    ),
    ("blockOpened, Edit off", "none", ["blockOpened", "5"], [SAME] * 11),
    (
        "blockTyped",
        "edit",
        ["blockTyped", "Z"],
        [SAME, box("3", "c", "Z"), box("3", "c", "Z")]
        + [box("3", "c", "Z"), box("3", "c", "Z", "failed", said=NOT_SAVED)]
        + [box("3", "c", "Z", "stale", disk="x"), box("3", "c", "Z", "gone")]
        + [SAME, box("3", "c", "Z", "failed", said=NOT_SAVED)]
        + [box("3", "c", "Z", "stale", disk="x"), box("3", "c", "Z", "gone")],
    ),
    (
        "blockSaveAsked",
        "edit",
        ["blockSaveAsked"],
        [SAME, None, SAVING, SAVING, SAVING, SAME, SAME, SAME, SAVING, SAME, SAME],
    ),
    ("blockSaved", "edit", ["blockSaved", "3"], [SAME] * 7 + [None, SAME, SAME, SAME]),
    # The old text still stands at line 3 of the text the page holds, so the refused box shows it.
    ("blockRefused", "edit", ["blockRefused"], [SAME] * 7 + [box("3", "c", "C", "stale", disk="c"), SAME, SAME, SAME]),
    ("blockFailed", "edit", ["blockFailed", NOT_SAVED], [SAME] * 7 + [FAILED, SAME, SAME, SAME]),
    (
        "cancelAsked",
        "edit",
        ["cancelAsked"],
        [SAME, None, ASKED_OPEN, SAME, SAME, SAME, SAME, SAME, ASKED_FAILED, ASKED_STALE, ASKED_GONE],
    ),
    ("keepChosen", "edit", ["keepChosen"], [SAME, SAME, SAME, MINE, FAILED, STALE, GONE, SAME, SAME, SAME, SAME]),
    ("discardChosen", "edit", ["discardChosen"], [SAME, SAME, SAME, None, None, None, None, SAME, SAME, SAME, None]),
    ("diskTextTaken", "edit", ["diskTextTaken"], [SAME] * 9 + [box("3", "x", "x"), SAME]),
    (
        "diskTextReplaced",
        "edit",
        ["diskTextReplaced"],
        # Lines put back are sent as a block of their own: a blank line parts them from the
        # text above and below them.
        [SAME] * 9 + [box("3", "x", "C", "saving"), box("3", "", "\nC\n", "saving")],
    ),
    # A line is added above and line 3 is as it was opened: the old text stands at line 4.
    (
        "fileArrived, placed at",
        "edit",
        arrival("X\na\nb\nc\nd\ne\n"),
        [SAME, box("4", "c", "c"), box("4", "c", "C")]
        + [box("4", "c", "C", "asking", asked="open"), box("4", "c", "C", "asking", asked="failed", said=NOT_SAVED)]
        + [box("4", "c", "C", "asking", asked="open"), box("4", "c", "C", "asking", asked="open")]
        + [SAVING, box("4", "c", "C", "failed", said=NOT_SAVED), box("4", "c", "C"), box("4", "c", "C")],
    ),
    # Line 3 holds another text. Where line 3 was deleted, the new line is before the box's line.
    (
        "fileArrived, placed stale",
        "edit",
        arrival("a\nb\ny\nd\ne\n"),
        [SAME, box("3", "y", "y"), box("3", "c", "C", "stale", disk="y")]
        + [ASKED_STALE, ASKED_STALE, ASKED_STALE, box("4", "c", "C", "asking", asked="gone")]
        + [SAVING, box("3", "c", "C", "stale", disk="y"), box("3", "c", "C", "stale", disk="y")]
        + [box("4", "c", "C", "gone")],
    ),
    # Lines 3 and 4 are deleted, or line 3 where the box's line was deleted before.
    (
        "fileArrived, placed gone",
        "edit",
        arrival("a\nb\ne\n"),
        [SAME, None, GONE, ASKED_GONE, ASKED_GONE, ASKED_GONE, ASKED_GONE, SAVING, GONE, GONE, GONE],
    ),
    # Line 3 holds the draft.
    (
        "fileArrived, placed saved",
        "edit",
        arrival("a\nb\nC\nd\ne\n"),
        [SAME, NEVER, None, None, None, None, None, SAVING, None, None, None],
    ),
    ("restored", "edit", ["restored", {"mode": {"name": "edit"}, "block": STORED}], [STORED] * 11),
    ("an action of another slice", "edit", ["raw", {"type": "modeChosen", "on": False}], [SAME] * 11),
]


def cells(want):
    """`(name, state, call, cell)` for each cell of the table that `want` picks."""
    return [
        (f"{row} / {column}", {**COLUMNS[column], "mode": {"name": mode}}, call, cell)
        for row, mode, call, row_cells in TABLE
        for column, cell in zip(COLUMNS, row_cells, strict=True)
        if want(cell)
    ]


# What the table does not take, beside its `-` cells.
UNTAKEN = (
    # An arrival of the revision the page holds is no arrival, whatever its text.
    [
        (f"an arrival of the same revision / {column}", given, arrival("a\nb\ne\n", rev="r1"))
        for column, given in COLUMNS.items()
    ]
    # A box whose save is on its way is the very object after any arrival: its answer decides.
    + [
        (f"{row} / saving, the very object", COLUMNS["saving"], call)
        for row, _, call, _ in TABLE
        if row.startswith("fileArrived")
    ]
    # Comment on is Edit off.
    + [
        (f"blockOpened, Comment on / {column}", {**given, "mode": {"name": "comment"}}, ["blockOpened", "5"])
        for column, given in COLUMNS.items()
    ]
    + [
        (f"{action['type']} / {column}", given, ["raw", action])
        for action in (
            {"type": "modeChosen", "on": True},
            {"type": "modeMirrored", "on": True},
            {"type": "draftNotKept"},
            {"type": "noticeClosed"},
            {"type": "an action no slice has"},
        )
        for column, given in COLUMNS.items()
    ]
)


def arrivals(column):
    """The table's four arrivals, each with the box its row leaves under `column`."""
    return [
        (call, dict(zip(COLUMNS, row_cells, strict=True))[column])
        for row, _, call, row_cells in TABLE
        if row.startswith("fileArrived")
    ]


def restored(stored):
    return ["restored", {"mode": {"name": "edit"}, "block": stored}]


def more(row, call, cases):
    """More cases of one row, sent the same call: `(case, state, the box it leaves)` each."""
    return [(f"{row} / {case}", given, call, cell) for case, given, cell in cases]


# The arrival of a file that is not text: it has no text, and may not be edited.
NOT_TEXT = ["raw", {**arrival(None)[1], "editable": False, "why": "not UTF-8"}]

# More cases of the cells above, as `(name, state, call, the box it leaves)`.
MORE = [
    # Into saving: a draft is saved as typed, but white space alone is empty text, and a save
    # that would change nothing closes the box.
    *more(
        "blockSaveAsked",
        ["blockSaveAsked"],
        [
            ("changed, white space alone", state(box("3", "c", " \n\t")), box("3", "c", "", "saving")),
            ("changed, blank lines at its end", state(box("3", "c", "C\n\n")), box("3", "c", "C\n\n", "saving")),
            ("clean, a line of white space alone", state(box("3", "  ", "  "), "a\nb\n  \nd\n"), None),
            ("failed, the draft is the old text", state({**FAILED, "draft": "c"}), None),
            ("asking, asked in failed, the draft is the old text", state({**ASKED_FAILED, "draft": "c"}), None),
            ("failed, white space alone to add", state(box("3", "", " ", "failed", said=NOT_SAVED), DELETED), None),
        ],
    ),
    *more(
        "diskTextReplaced",
        ["diskTextReplaced"],
        [
            ("stale, the draft is the text on disk", state({**STALE, "draft": "x"}, CHANGED), None),
            ("stale, white space alone", state({**STALE, "draft": "  "}, CHANGED), box("3", "x", "", "saving")),
            ("gone, an empty draft", state({**GONE, "draft": ""}, DELETED), None),
            ("gone, white space alone", state({**GONE, "draft": " \n"}, DELETED), None),
        ],
    ),
    # What a box said stays while its phase does, and goes when the phase changes.
    ("blockTyped / changed, it said something", state(said(MINE)), ["blockTyped", "Z"], box("3", "c", "Z", said=HELD)),
    ("cancelAsked / changed, it said something", state(said(MINE)), ["cancelAsked"], said(ASKED_OPEN)),
    ("blockSaveAsked / changed, it said something", state(said(MINE)), ["blockSaveAsked"], SAVING),
    ("blockFailed / saving, it said something", state(said(SAVING)), ["blockFailed", NOT_SAVED], FAILED),
    ("diskTextTaken / stale, it said something", state(said(STALE), CHANGED), ["diskTextTaken"], box("3", "x", "x")),
    *more(
        "fileArrived, placed at",
        arrival("X\na\nb\nc\nd\ne\n"),
        [("changed, it said something", state(said(MINE)), box("4", "c", "C", said=HELD))],
    ),
    *more(
        "fileArrived, placed stale",
        arrival("a\nb\ny\nd\ne\n"),
        [
            ("changed, it said something", state(said(MINE)), box("3", "c", "C", "stale", disk="y")),
            ("gone, it said something", state(said(GONE), DELETED), box("4", "c", "C", "gone", said=HELD)),
        ],
    ),
    # A refused save: the box is placed in the text the page holds by its old text and its line
    # numbers. Lines to add show the line they would be added before, as `place` names it.
    *more(
        "blockRefused",
        ["blockRefused"],
        [
            ("saving, its line changed on disk", state(SAVING, CHANGED), STALE),
            ("saving, its old text in two other places", state(SAVING, "c\nb\nq\nd\nc\n"), {**STALE, "disk": "q"}),
            (
                "saving, its old text at one other place",
                state(SAVING, "a\nb\nq\nc\ne\n"),
                {**STALE, "lines": "4", "disk": "c"},
            ),
            ("saving, its line holds the draft", state(SAVING, "a\nb\nC\nd\ne\n"), {**STALE, "disk": "C"}),
            (
                "saving, the file ends inside its lines",
                state(box("3-4", "c\nd", "C", "saving"), "a\nb\nx\n"),
                box("3", "c\nd", "C", "stale", disk="x"),
            ),
            ("saving, the file ends before its lines", state(SAVING, "a\nb\n"), GONE),
            ("saving, the file is not text", state(SAVING, None), {**GONE, "lines": "1"}),
            ("saving, lines to add", state(box("3", "", "C", "saving"), DELETED), box("3", "", "C", "stale", disk="d")),
        ],
    ),
    # An arrival over several lines: the text on disk is cut from the arrival at the lines it names.
    *more(
        "fileArrived, placed stale over more lines",
        arrival("a\nb\nc\nX\nY\ne\n"),
        [
            ("changed", state(box("3-4", "c\nd", "C")), box("3-5", "c\nd", "C", "stale", disk="c\nX\nY")),
            ("clean", state(box("3-4", "c\nd", "c\nd")), box("3-5", "c\nX\nY", "c\nX\nY")),
        ],
    ),
    ("fileArrived, placed stale over two lines / gone", state(GONE, DELETED), arrival("a\nb\nP\nQ\ne\n"), GONE),
    # A file that is not text has no line: a box with no change closes, and any other is gone with
    # its draft. When text comes again there is none to compare it with.
    *more(
        "fileArrived, not text",
        NOT_TEXT,
        [
            ("clean", state(CLEAN), None),
            ("changed", state(MINE), {**GONE, "lines": "1"}),
            ("stale", state(STALE, CHANGED), {**GONE, "lines": "1"}),
            ("gone, past the last line", state(box("2", "b", "B", "gone"), "a\n"), box("1", "b", "B", "gone")),
        ],
    ),
    ("fileArrived, text again / gone", state({**GONE, "lines": "1"}, None), arrival(TEXT), MINE),
    (
        "fileArrived, text again / gone, its old text is not in it",
        state({**GONE, "lines": "1"}, None),
        arrival("a\nb\n"),
        {**GONE, "lines": "1"},
    ),
    # A block deleted at the end of the file: the page held `a b`, the file is `a`, the box on `b`.
    *more(
        "fileArrived, the last block deleted",
        arrival("a\n"),
        [
            ("clean", state(box("2", "b", "b"), "a\nb\n"), None),
            ("changed", state(box("2", "b", "B"), "a\nb\n"), box("2", "b", "B", "gone")),
            ("changed, an empty draft", state(box("2", "b", ""), "a\nb\n"), None),
            (
                "asking, asked in open",
                state(box("2", "b", "B", "asking", asked="open"), "a\nb\n"),
                box("2", "b", "B", "asking", asked="gone"),
            ),
            ("failed", state(box("2", "b", "B", "failed", said=NOT_SAVED), "a\nb\n"), box("2", "b", "B", "gone")),
            ("stale", state(box("2", "b", "B", "stale", disk="x"), "a\nx\n"), box("2", "b", "B", "gone")),
        ],
    ),
    (
        "fileArrived, the last block deleted / changed, no final newline",
        state(box("2", "b", "B"), "a\nb"),
        arrival("a"),
        box("2", "b", "B", "gone"),
    ),
    # That box is then one past the last line, where no text on disk can have changed: it stays
    # gone as the file goes on changing, and its line moves with the lines above it. So is a box
    # whose save failed after its lines went; an empty draft there is a removal that landed.
    *more(
        "fileArrived, past the last line",
        arrival("X\na\n"),
        [
            ("gone", state(box("2", "b", "B", "gone"), "a\n"), box("3", "b", "B", "gone")),
            (
                "asking, asked in gone",
                state(box("2", "b", "B", "asking", asked="gone"), "a\n"),
                box("3", "b", "B", "asking", asked="gone"),
            ),
            ("gone, an empty draft", state(box("2", "b", "", "gone"), "a\n"), None),
            ("failed", state(box("2", "b", "B", "failed", said=NOT_SAVED), "a\n"), box("3", "b", "B", "gone")),
            ("failed, an empty draft", state(box("2", "b", "", "failed", said=NOT_SAVED), "a\n"), None),
        ],
    ),
    (
        "fileArrived, past the last line / gone, a line added at the end",
        state(box("2", "b", "B", "gone"), "a\n"),
        arrival("a\nc\n"),
        box("3", "b", "B", "gone"),
    ),
    (
        "fileArrived, past the last line / gone, its old text is back",
        state(box("2", "b", "B", "gone"), "a\n"),
        arrival("a\nb\n"),
        box("2", "b", "B"),
    ),
    # A box with no old text holds lines to add, as the save of a gone box does. Where text stands
    # at its line it is gone at that line, so its text is still added there and no line is replaced;
    # where none stands it stays open, and a save that failed follows its line to be tried again.
    *more(
        "fileArrived, lines to add where text now stands",
        arrival("a\nb\nq\nd\n"),
        [
            ("changed", state(box("3", "", "C"), "a\nb\n\nd\n"), box("3", "", "C", "gone")),
            ("clean", state(box("3", "", ""), "a\nb\n\nd\n"), None),
        ],
    ),
    (
        "fileArrived, lines to add where no text stands / changed",
        state(box("3", "", "C"), "a\nb\n\nd\n"),
        arrival("X\na\nb\n\nd\n"),
        box("4", "", "C"),
    ),
    (
        "fileArrived, lines to add / failed",
        state(box("3", "", "C", "failed", said=NOT_SAVED), DELETED),
        arrival("X\na\nb\nd\ne\n"),
        box("4", "", "C", "failed", said=NOT_SAVED),
    ),
    # What storage held meets the file as it now is: placed by its old text and its line numbers,
    # it lands where an arrival puts a box of its phase.
    ("restored / changed, nothing was stored", state(MINE), restored(None), None),
    ("restored / closed, a box that was saving", state(), restored(SAVING), MINE),
    ("restored / closed, a box that was saving and said something", state(), restored(said(SAVING)), MINE),
    ("restored / closed, a box that was asked in open", state(), restored(ASKED_OPEN), MINE),
    ("restored / closed, a box that was asked in failed", state(), restored(ASKED_FAILED), FAILED),
    ("restored / closed, a failed box", state(), restored(FAILED), FAILED),
    ("restored / closed, a stale box", state(text=CHANGED), restored({**STALE, "disk": "w"}), STALE),
    ("restored / closed, a stale box whose old text is back", state(), restored(STALE), MINE),
    ("restored / closed, a gone box", state(text=DELETED), restored(GONE), GONE),
    (
        "restored / closed, its text at one other place",
        state(text="X\na\nb\nc\nd\ne\n"),
        restored(MINE),
        box("4", "c", "C"),
    ),
    ("restored / closed, a clean box whose line changed", state(text=CHANGED), restored(CLEAN), box("3", "x", "x")),
    ("restored / closed, a changed box whose line changed", state(text=CHANGED), restored(MINE), STALE),
    ("restored / closed, a clean box past the end of the file", state(text="a\nb\n"), restored(CLEAN), None),
    ("restored / closed, a changed box past the end of the file", state(text="a\nb\n"), restored(MINE), GONE),
    ("restored / closed, a save that landed", state(text="a\nb\nC\nd\ne\n"), restored(SAVING), None),
    (
        "restored / closed, a changed box, the file is not text",
        state(text=None),
        restored(MINE),
        {**GONE, "lines": "1"},
    ),
    (
        "restored / closed, a save of lines to add was on its way",
        state(text=DELETED),
        restored(box("3", "", "C", "saving")),
        box("3", "", "C", "gone"),
    ),
    # What storage held and is no box opens nothing.
    ("restored / closed, a list", state(), restored([MINE]), None),
    ("restored / changed, a word", state(MINE), restored("open"), None),
    ("restored / closed, no lines", state(), restored({**MINE, "lines": None}), None),
    ("restored / closed, lines that are no line numbers", state(), restored({**MINE, "lines": "3-"}), None),
    ("restored / closed, lines that run backwards", state(), restored({**MINE, "lines": "3-2"}), None),
    ("restored / closed, an old text that is no text", state(), restored({**MINE, "was": 3}), None),
    ("restored / closed, a draft that is no text", state(), restored({**MINE, "draft": None}), None),
    ("restored / closed, a phase the table has not", state(), restored({**MINE, "phase": "closed"}), None),
    ("restored / closed, asked in no phase", state(), restored({**MINE, "phase": "asking"}), None),
]


# def test_opening_a_block_takes_its_lines_from_the_text_the_page_holds(run_node):
#     answers = one(
#         run_node,
#         [
#             # The first line.
#             (state(text="a\nb\nc\n"), ["blockOpened", "1"]),
#             # The last line, of a text that ends with a newline and of one that does not.
#             (state(text="a\nb\nc\n"), ["blockOpened", "3"]),
#             (state(text="a\nb\nc"), ["blockOpened", "3"]),
#             # A file of one line, with a final newline and without.
#             (state(text="a\n"), ["blockOpened", "1"]),
#             (state(text="a"), ["blockOpened", "1"]),
#             # Several lines keep the line ends between them, a blank line too, and none at the end.
#             (state(text="a\nb\n\nd\ne\n"), ["blockOpened", "2-4"]),
#             (state(text="a\nb\nc"), ["blockOpened", "2-3"]),
#         ],
#     )
#     assert [seen["block"] for seen in answers] == [
#         box("1", "a", "a"),
#         box("3", "c", "c"),
#         box("3", "c", "c"),
#         box("1", "a", "a"),
#         box("1", "a", "a"),
#         box("2-4", "b\n\nd", "b\n\nd"),
#         box("2-3", "b\nc", "b\nc"),
#     ]


# def test_a_click_on_another_block_moves_a_clean_box_and_is_refused_by_one_that_holds_changes(run_node):
#     stale = state(box("3", "c", "C", "stale", disk="x"), text="a\nb\nx\nd\ne\n")
#     gone = state(box("3", "c", "C", "gone"), text="a\nb\nd\ne\n")
#     answers = run_node(
#         BLOCK,
#         [
#             # A box with no change is on the block that was clicked.
#             {"state": state(box("3", "c", "c")), "calls": [["blockOpened", "5"]]},
#             # A draft typed back to the old text is no change: the box moves and says nothing there.
#             {"state": state(box("3", "c", "C", said=HELD)), "calls": [["blockTyped", "c"], ["blockOpened", "1-2"]]},
#             # A box that holds a change stays on its block with its draft, and says why.
#             {"state": state(box("3", "c", "C")), "calls": [["blockOpened", "5"]]},
#             {"state": state(box("3", "c", "C", "asking", asked="open")), "calls": [["blockOpened", "5"]]},
#             {"state": state(box("3", "c", "C", "failed", said=NOT_SAVED)), "calls": [["blockOpened", "5"]]},
#             {"state": stale, "calls": [["blockOpened", "5"]]},
#             {"state": gone, "calls": [["blockOpened", "4"]]},
#             # So does a box whose save is on its way.
#             {"state": state(box("3", "c", "C", "saving")), "calls": [["blockOpened", "5"]]},
#         ],
#     )
#     assert [calls[-1]["block"] for calls in answers] == [
#         box("5", "e", "e"),
#         box("1-2", "a\nb", "a\nb"),
#         box("3", "c", "C", said=HELD),
#         box("3", "c", "C", "asking", asked="open", said=HELD),
#         box("3", "c", "C", "failed", said=HELD),
#         box("3", "c", "C", "stale", said=HELD, disk="x"),
#         box("3", "c", "C", "gone", said=HELD),
#         box("3", "c", "C", "saving", said=HELD),
#     ]


# def test_an_open_block_follows_its_text_to_its_new_lines_and_keeps_the_draft(run_node):
#     held = state(box("3-4", "c\nd", "C\nD"))
#     answers = one(
#         run_node,
#         [
#             # Lines are added above it.
#             (held, arrival("X\nY\na\nb\nc\nd\ne\n")),
#             # Lines are removed above it.
#             (held, arrival("b\nc\nd\ne\n")),
#             # Lines below it change.
#             (held, arrival("a\nb\nc\nd\nE\nf\n")),
#             # Its text moves to one other place.
#             (held, arrival("a\nb\ne\nc\nd\n")),
#             # A box with no change of mine follows its text the same way.
#             (state(box("3", "c", "c")), arrival("X\na\nb\nc\nd\ne\n")),
#         ],
#     )
#     assert [seen["block"] for seen in answers] == [
#         box("5-6", "c\nd", "C\nD"),
#         box("2-3", "c\nd", "C\nD"),
#         box("3-4", "c\nd", "C\nD"),
#         box("4-5", "c\nd", "C\nD"),
#         box("4", "c", "c"),
#     ]


# def test_an_action_a_phase_does_not_take_changes_nothing(run_node):
#     named = [(name, given, call) for name, given, call, _ in cells(lambda cell: cell == SAME)] + UNTAKEN
#     answers = one(run_node, [(given, call) for _, given, call in named])
#     assert [name for (name, *_), seen in zip(named, answers, strict=True) if not seen["same"]] == []


# def test_every_cell_of_the_block_table_lands_in_its_phase(run_node):
#     named = cells(lambda cell: cell not in (SAME, NEVER)) + MORE
#     answers = one(run_node, [(given, call) for _, given, call, _ in named])
#     landed = {name: seen["block"] for (name, *_), seen in zip(named, answers, strict=True)}
#     assert len(landed) == len(named), "two cases share a name"
#     assert landed == {name: cell for name, _, _, cell in named}


# A save's answer when the file changed while the save was on its way. The box's lines number the
# text the save was asked on, so it is placed from that text onto the one the page now holds.


# def test_a_refused_save_is_placed_on_the_newest_text(run_node):
#     asked = state(MINE)
#     both = "X\na\nb\ny\nd\ne\n"
#     table = arrivals("stale")
#     answers = boxes(
#         run_node,
#         [
#             # A line is added at the top and the box's line changes. The two texts share no first
#             # line and end alike in `d e`, so lines 1 to 4 are what the file's change left of line 3.
#             (asked, [["blockSaveAsked"], arrival(both), ["blockRefused"]]),
#             # The refusal and the arrival settle alike in either order.
#             (asked, [["blockSaveAsked"], ["blockRefused"], arrival(both)]),
#             # A box that answered a click on another block while it was saving is placed the same.
#             (asked, [["blockSaveAsked"], ["blockOpened", "5"], arrival(both), ["blockRefused"]]),
#             # No arrival: the box is stale at its own line, as the table says of a refusal.
#             (asked, [["blockSaveAsked"], ["blockRefused"]]),
#             # Each arrival of the table: the box is where its row puts a stale box — and where
#             # that is open, it says the save was refused for the file's change.
#             *[(asked, [["blockSaveAsked"], call, ["blockRefused"]]) for call, _ in table],
#             # A save that replaces the text on disk is placed the same: its line is deleted.
#             (state(STALE, CHANGED), [["diskTextReplaced"], arrival(DELETED), ["blockRefused"]]),
#             (state(STALE, CHANGED), [["diskTextReplaced"], ["blockRefused"]]),
#         ],
#     )
#     over_both = box("1-4", "c", "C", "stale", disk="X\na\nb\ny")
#     assert [calls[-1] for calls in answers] == [
#         over_both,
#         over_both,
#         over_both,
#         box("3", "c", "C", "stale", disk="c"),
#         *[{**cell, "said": OUTRUN} if cell is not None and cell["phase"] == "open" else cell for _, cell in table],
#         box("3", "x", "C", "gone"),
#         box("3", "x", "C", "stale", disk="x"),
#     ]


# def test_a_failed_save_is_placed_on_the_newest_text(run_node):
#     lost = ["blockFailed", NOT_SAVED]
#     asked = state(MINE)
#     short = state(MINE, text="a\nb\nc\n")
#     table = arrivals("failed")
#     answers = boxes(
#         run_node,
#         [
#             # `b c` are deleted while the save is on its way and the save fails; a line is then
#             # added at the top.
#             (short, [["blockSaveAsked"], arrival("a\n"), lost, arrival("X\na\n", rev="r3")]),
#             # Both changes come while the save is on its way. The box is placed once, from the
#             # text the save was asked on: that text and `X a` share no line at either end, so
#             # the whole file is what the change left of line 3.
#             (short, [["blockSaveAsked"], arrival("a\n"), arrival("X\na\n", rev="r3"), lost]),
#             # No arrival: the box is failed at its own line.
#             (asked, [["blockSaveAsked"], lost]),
#             # Each arrival of the table: the box is where its row puts a failed box.
#             *[(asked, [["blockSaveAsked"], call, lost]) for call, _ in table],
#         ],
#     )
#     # Gone at the line after `a`, and it stays there as the file goes on changing.
#     assert answers[0][2:] == [box("2", "c", "C", "gone"), box("3", "c", "C", "gone")]
#     assert [calls[-1] for calls in answers[1:]] == [
#         box("1-2", "c", "C", "stale", disk="X\na"),
#         FAILED,
#         *[cell for _, cell in table],
#     ]


# def test_refused_lines_to_add_do_not_sit_on_text(run_node):
#     blank = state(box("3", "", "C"), "a\nb\n\nd\n")
#     back = state(GONE, DELETED)
#     ended = state(box("3", "c", "C", "gone"), "a\nb\n")
#     answers = boxes(
#         run_node,
#         [
#             # Lines to add on a blank line, and the arrival puts text on that line.
#             (blank, [["blockSaveAsked"], arrival("a\nb\nq\nd\n"), ["blockRefused"]]),
#             # A deleted block put back before `d`, and a line is added above `d`: the lines are
#             # still to be added before `d`, which is line 4.
#             (back, [["diskTextReplaced"], arrival("a\nb\nq\nd\ne\n"), ["blockRefused"]]),
#             # A deleted block put back at the end of the file, and a line is added at the end: no
#             # text stands one past it, so the lines are to be added there. The box lands open
#             # and says the save was refused for the file's change.
#             (ended, [["diskTextReplaced"], arrival("a\nb\nq\n"), ["blockRefused"]]),
#             # No arrival: as the table says of a refusal, with the text at that line.
#             (back, [["diskTextReplaced"], ["blockRefused"]]),
#         ],
#     )
#     # "Put my text back" sends the draft parted from the text around it: `b d` stand on each
#     # side of `back`'s lines, and `q` came between `b` and the end for `ended`'s. A save asked
#     # in the box sends the draft as it is.
#     assert [calls[-1] for calls in answers] == [
#         box("3", "", "C", "gone"),
#         box("4", "", "\nC\n", "gone"),
#         box("4", "", "\nC", said=OUTRUN),
#         box("3", "", "\nC\n", "stale", disk="d"),
#     ]


# The block and notice slices settled together, as the store hands each reducer the same whole
# state as it was: the box a call leaves, and the notice the same call raises.
SETTLED = """
const block = await load("state/block.js");
const notice = await load("state/notice.js");
return given.map(({ state, calls }) => {
  let { file, block: box, notice: said } = state;
  return calls.map((call) => {
    const action = call[0] === "raw" ? call[1] : block.actions[call[0]](...call.slice(1));
    const held = { ...state, file, block: box, notice: said };
    box = block.reducer(held, action);
    said = notice.reducer(held, action);
    if (action.type === "fileArrived") file = { ...file, text: action.text, rev: action.rev };
    return { block: box, notice: said };
  });
});
"""


# def test_a_refused_save_that_ends_open_says_so(run_node):
#     asked = state(MINE)
#     replaced = state(STALE, CHANGED)
#     answers = boxes(
#         run_node,
#         [
#             # A line is added at the top while the save is on its way; the refusal leaves the
#             # box open at its moved lines with the draft — and it says what happened.
#             (asked, [["blockSaveAsked"], arrival("X\na\nb\nc\nd\ne\n"), ["blockRefused"]]),
#             # A save that replaced the text on disk lands open the same way, and says it too.
#             (replaced, [["diskTextReplaced"], arrival("Y\na\nb\nx\nd\ne\n"), ["blockRefused"]]),
#             # A landing that is not open says what its own phase says, or closes and says none.
#             (asked, [["blockSaveAsked"], arrival(CHANGED), ["blockRefused"]]),
#             (asked, [["blockSaveAsked"], arrival("a\nb\ne\n"), ["blockRefused"]]),
#             (asked, [["blockSaveAsked"], arrival("a\nb\nC\nd\ne\n"), ["blockRefused"]]),
#         ],
#     )
#     assert [calls[-1] for calls in answers] == [
#         box("4", "c", "C", said=OUTRUN),
#         box("4", "x", "C", said=OUTRUN),
#         box("3", "c", "C", "stale", disk="x"),
#         box("3", "c", "C", "gone"),
#         None,
#     ]


# def test_a_save_that_ends_closed_is_told(run_node):
#     answers = run_node(
#         SETTLED,
#         [
#             # The newest text holds the draft at the box's first line: the refusal closes the
#             # box as a save that landed, and the notice a save gives names those lines.
#             {
#                 "state": state(MINE),
#                 "calls": [["blockSaveAsked"], arrival("a\nb\nC\nd\ne\n"), ["blockRefused"]],
#             },
#             {
#                 "state": state(box("3-4", "c\nd", "C\nD")),
#                 "calls": [["blockSaveAsked"], arrival("a\nb\nC\nD\ne\n"), ["blockRefused"]],
#             },
#             # The notice names the lines of the text alone, not the blank line that parts it.
#             {
#                 "state": state(box("1", "a", "C", "gone"), "a\nb\nd\ne\n"),
#                 "calls": [["diskTextReplaced"], arrival("C\n\na\nb\nd\ne\n"), ["blockRefused"]],
#             },
#             # A refusal that leaves the box somewhere tells nothing.
#             {
#                 "state": state(MINE),
#                 "calls": [["blockSaveAsked"], arrival(CHANGED), ["blockRefused"]],
#             },
#         ],
#     )
#     assert [calls[-1] for calls in answers] == [
#         {"block": None, "notice": {"tone": "ok", "text": "Saved line 3", "lines": "3"}},
#         {"block": None, "notice": {"tone": "ok", "text": "Saved lines 3-4", "lines": "3-4"}},
#         {"block": None, "notice": {"tone": "ok", "text": "Saved line 1", "lines": "1"}},
#         {"block": box("3", "c", "C", "stale", disk="x"), "notice": None},
#     ]


# def test_lines_put_back_stand_as_their_own_block(run_node):
#     gone = box("3", "c", "C", "gone")
#     answers = one(
#         run_node,
#         [
#             # Text above and below: a blank line parts the draft from each.
#             (state(gone, DELETED), ["diskTextReplaced"]),
#             # A blank line on a side asks for none there, and so does the file's edge.
#             (state(gone, "a\nb\n\nd\n"), ["diskTextReplaced"]),
#             (state({**gone, "lines": "4"}, "a\n\n\nd\n"), ["diskTextReplaced"]),
#             (state({**gone, "lines": "1"}, "a\nb\n"), ["diskTextReplaced"]),
#             (state(gone, "a\nb\n"), ["diskTextReplaced"]),
#             # An empty file has neither side, and a line of white space alone is blank.
#             (state({**gone, "lines": "1"}, ""), ["diskTextReplaced"]),
#             (state(gone, "a\n \nd\n"), ["diskTextReplaced"]),
#             # And the line the draft goes before may be blank.
#             (state({**gone, "lines": "2"}, "a\n\nd\n"), ["diskTextReplaced"]),
#         ],
#     )
#     assert [seen["block"] for seen in answers] == [
#         box("3", "", "\nC\n", "saving"),
#         box("3", "", "\nC", "saving"),
#         box("4", "", "C\n", "saving"),
#         box("1", "", "C\n", "saving"),
#         box("3", "", "\nC", "saving"),
#         box("1", "", "C", "saving"),
#         box("3", "", "C\n", "saving"),
#         box("2", "", "\nC", "saving"),
#     ]
