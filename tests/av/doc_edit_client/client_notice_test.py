"""The `notice` slice: null, or `{tone, text, lines}` — the words of each state outside a box.
A save that landed says "Saved lines 6-7"; one that removed its lines says "Removed line 6" and
names the line the block after them now starts on, or none when they were the last. A refused Edit
says the file's own reason; a draft the storage did not take is told once. A new notice takes the
place of the one before. Actions of other slices are literals here."""

NOTICE = """
const { actions, reducer } = await load("state/notice.js");
const act = (call) =>
  call[0] === "draft" ? actions.draftNotKept() :
  call[0] === "closed" ? actions.noticeClosed() :
  call[1];
return given.map(({ state, calls }) => {
  const seen = [];
  let { notice } = state;
  for (const call of calls) {
    const next = reducer({ ...state, notice }, act(call));
    seen.push({ same: next === notice, notice: next });
    notice = next;
  }
  return seen;
});
"""


def file(**fields):
    return {
        "path": "/tmp/plan.md",
        "name": "plan.md",
        "text": "a\nb\nc\nd\ne\n",
        "rev": "r1",
        "drawn": "r1",
        "editable": True,
        "why": "",
        **fields,
    }


def block(lines, was, draft="", phase="saving"):
    """A box as the block slice holds it; `saving` is the phase a `blockSaved` answers."""
    return {"lines": lines, "was": was, "draft": draft, "phase": phase, "from": None, "said": None, "disk": None}


def state(file_=None, block_=None, notice=None):
    """A literal of the four slices."""
    return {"file": file_ or file(), "mode": {"name": "none"}, "block": block_, "notice": notice}


def saved(lines):
    return ["raw", {"type": "blockSaved", "lines": lines}]


def refused():
    return ["raw", {"type": "blockRefused"}]


def chosen(on):
    return ["raw", {"type": "modeChosen", "on": on}]


def test_the_notice_says_one_thing_for_each_state(run_node):
    answers = run_node(
        NOTICE,
        [
            # A save landed: its lines are named, one in the singular.
            {"state": state(block_=block("6-7", "c\nd", "x\ny")), "calls": [saved("6-7")]},
            {"state": state(block_=block("6", "c", "x")), "calls": [saved("6")]},
            # A save emptied the box: the words name the lines the box had, and `lines` is the
            # one line the block after them now starts on — here with the removal not yet arrived.
            {"state": state(file_=file(text="a\n\nb\n\nc\n"), block_=block("3", "b")), "calls": [saved("")]},
            # The same removal when the file's arrival came first: the same answer.
            {"state": state(file_=file(text="a\n\n\nc\n"), block_=block("3", "b")), "calls": [saved("")]},
            # The removed lines were the last of the file, in either order too.
            {"state": state(file_=file(text="a\nb\n"), block_=block("2", "b")), "calls": [saved("")]},
            {"state": state(file_=file(text="a\n"), block_=block("2", "b")), "calls": [saved("")]},
            # A removal over a span names the span.
            {"state": state(file_=file(text="a\n\nb\nc\n\nd\n"), block_=block("3-4", "b\nc")), "calls": [saved("")]},
            # Edit refused: the file's own reason, as a warning.
            {"state": state(file_=file(editable=False, why="read-only on disk")), "calls": [chosen(True)]},
            # No reason, no notice; Edit allowed, no notice either.
            {"state": state(file_=file(editable=False)), "calls": [chosen(True)]},
            {"state": state(), "calls": [chosen(True)]},
            # The storage did not take the draft.
            {"state": state(), "calls": [["draft"]]},
            # The close clears whatever showed.
            {"state": state(notice={"tone": "ok", "text": "Saved line 6", "lines": "6"}), "calls": [["closed"]]},
            # No box in saving: a save's answer raises nothing.
            {"state": state(), "calls": [saved("6-7")]},
        ],
    )
    assert answers == [
        [{"same": False, "notice": {"tone": "ok", "text": "Saved lines 6-7", "lines": "6-7"}}],
        [{"same": False, "notice": {"tone": "ok", "text": "Saved line 6", "lines": "6"}}],
        [{"same": False, "notice": {"tone": "ok", "text": "Removed line 3", "lines": "4"}}],
        [{"same": False, "notice": {"tone": "ok", "text": "Removed line 3", "lines": "4"}}],
        [{"same": False, "notice": {"tone": "ok", "text": "Removed line 2", "lines": None}}],
        [{"same": False, "notice": {"tone": "ok", "text": "Removed line 2", "lines": None}}],
        [{"same": False, "notice": {"tone": "ok", "text": "Removed lines 3-4", "lines": "4"}}],
        [{"same": False, "notice": {"tone": "warn", "text": "read-only on disk", "lines": None}}],
        [{"same": True, "notice": None}],
        [{"same": True, "notice": None}],
        [{"same": False, "notice": {"tone": "warn", "text": "This draft is not kept across a reload", "lines": None}}],
        [{"same": False, "notice": None}],
        [{"same": True, "notice": None}],
    ]


def test_a_refused_save_that_ends_closed_is_told(run_node):
    answers = run_node(
        NOTICE,
        [
            # The newest text holds the draft at the box's first line: the refusal closes the
            # box as a save that landed, and the notice is the save's own on those lines.
            {
                "state": state(file_=file(text="a\nb\nC\nd\ne\n"), block_=block("3", "c", "C")),
                "calls": [refused()],
            },
            {
                "state": state(file_=file(text="a\nb\nC\nD\ne\n"), block_=block("3-4", "c\nd", "C\nD")),
                "calls": [refused()],
            },
            # It does not, so the box is placed there: nothing is said of a save.
            {"state": state(block_=block("3", "c", "C")), "calls": [refused()]},
            {"state": state(file_=file(text="a\nb\nx\nd\ne\n"), block_=block("3", "c", "C")), "calls": [refused()]},
            # An empty draft is held by no line.
            {"state": state(file_=file(text="a\nb\n"), block_=block("3", "c", "")), "calls": [refused()]},
            # A box that is not saving answers nothing to a refusal, and nor does no box.
            {"state": state(block_=block("3", "c", "C", "open")), "calls": [refused()]},
            {"state": state(), "calls": [refused()]},
        ],
    )
    assert answers == [
        [{"same": False, "notice": {"tone": "ok", "text": "Saved line 3", "lines": "3"}}],
        [{"same": False, "notice": {"tone": "ok", "text": "Saved lines 3-4", "lines": "3-4"}}],
        [{"same": True, "notice": None}],
        [{"same": True, "notice": None}],
        [{"same": True, "notice": None}],
        [{"same": True, "notice": None}],
        [{"same": True, "notice": None}],
    ]


def test_one_notice_shows_at_a_time_and_closes(run_node):
    answers = run_node(
        NOTICE,
        [
            # A save's word gives way to the storage's warning, which the close then clears.
            {
                "state": state(block_=block("6", "c", "x")),
                "calls": [saved("6"), ["draft"], ["closed"]],
            },
            # A refusal's word gives way to the next save's.
            {
                "state": state(file_=file(editable=False, why="gone from disk"), block_=block("2", "b", "x")),
                "calls": [chosen(True), saved("2")],
            },
        ],
    )
    assert answers == [
        [
            {"same": False, "notice": {"tone": "ok", "text": "Saved line 6", "lines": "6"}},
            {"same": False, "notice": {"tone": "warn", "text": "This draft is not kept across a reload", "lines": None}},
            {"same": False, "notice": None},
        ],
        [
            {"same": False, "notice": {"tone": "warn", "text": "gone from disk", "lines": None}},
            {"same": False, "notice": {"tone": "ok", "text": "Saved line 2", "lines": "2"}},
        ],
    ]
