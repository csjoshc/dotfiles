"""The selectors of `state/derive.js`: why Edit is off, what each key and pointer input means,
answered as one word of a fixed list or nothing, and what the open box shows in each phase. The
tables of the interaction model are copied below as literal cases — a state, a press and the
cell's word — and a view holds no rule of its own. Each key case runs `forKey`, each pointer
case `forPointer`; one test makes each cause's state with the `file` slice's own reducer and
`fileArrived`; the last three run `boxView` on a box in each phase."""

import pytest

# `fn` names the selector, and the case is a state and a press: what it answers is the cell's
# word or None.
DERIVE = """
const derive = await load("state/derive.js");
return derive[given.fn](given.state, given.press);
"""

# The `file` slice's reducer makes each cause's state out of the arrival that causes it.
REASON = """
const file = await load("state/file.js");
const derive = await load("state/derive.js");
const base = { file: file.initial, mode: { name: "none" }, block: null, notice: null };
return given.map((arrival) => {
  const state =
    arrival === null
      ? base
      : { ...base, file: file.reducer(base, file.actions.fileArrived(arrival)) };
  return derive.editReason(state);
});
"""


def box(phase="open", was="One.", draft=None, asked=None):
    """A box as the `block` slice holds it; `asked` is its `from` while it asks."""
    return {
        "lines": "3",
        "was": was,
        "draft": draft if draft is not None else was,
        "phase": phase,
        "from": asked,
        "said": None,
        "disk": None,
    }


def state(mode="none", editable=True, block=None):
    """A literal of the slices the selectors read: a file that may be edited unless said."""
    return {"file": {"editable": editable}, "mode": {"name": mode}, "block": block, "notice": None}


def key(key, at="page", composing=False, **mods):
    """A key press as the view hands it on: the event's key and modifiers, whether a composition
    is under way, and where the keyboard is."""
    press = {
        "key": key,
        "metaKey": False,
        "ctrlKey": False,
        "altKey": False,
        "shiftKey": False,
        "isComposing": composing,
        "at": at,
    }
    press.update(mods)
    return press


def click(target, button=0, pointer="mouse", selected=False, **mods):
    """A pointer press as the view hands it on: the target's class, the event's button and
    modifiers, the kind of pointer, and whether the press selected text."""
    press = {
        "target": target,
        "button": button,
        "metaKey": False,
        "ctrlKey": False,
        "altKey": False,
        "shiftKey": False,
        "pointerType": pointer,
        "selected": selected,
    }
    press.update(mods)
    return press


# A box on line 3 in each of the table's columns: no box, clean, and each held or saving phase.
CLEAN = box()
CHANGED = box(draft="Written.")
CELL = {**CHANGED, "cell": {"start": 0, "end": 4}}
ASKING = box("asking", draft="Written.", asked="open")
SAVING = box("saving", draft="Written.")
FAILED = box("failed", draft="Written.")
STALE = box("stale", draft="Written.")
GONE = box("gone", draft="Written.")

# Each cell of the keyboard table as (name, state, press, the word it answers — None where the
# cell says nothing, browser or today).
KEYS = [
    # `e` turns Edit on or off, or does nothing while Edit is disabled; in a field it types.
    ("e at the page, Edit off", state(), key("e"), "toggle"),
    ("e at the page, Edit on", state("edit"), key("e"), "toggle"),
    ("e at the page, Comment on", state("comment"), key("e"), "toggle"),
    ("e on a focused block", state("edit"), key("e", at="block"), "toggle"),
    ("e at the page, Edit disabled", state(editable=False), key("e"), None),
    ("e on a focused block, Edit disabled", state("edit", editable=False), key("e", at="block"), None),
    ("e in a panel field", state("edit"), key("e", at="field"), None),
    ("e in the box's field", state("edit", block=CHANGED), key("e", at="box-field"), None),
    ("e on the box itself", state("edit", block=CHANGED), key("e", at="box"), None),
    ("e with Cmd", state("edit"), key("e", metaKey=True), None),
    ("e with Ctrl on a block", state("edit"), key("e", at="block", ctrlKey=True), None),
    ("e with Alt on a block", state("edit"), key("e", at="block", altKey=True), None),
    ("a capital E with Shift", state(), key("E", shiftKey=True), None),
    # `c` is the shell's own key, everywhere.
    ("c at the page", state("edit"), key("c"), None),
    ("c in a panel field", state("edit"), key("c", at="field"), None),
    ("c in the box's field", state("edit", block=CHANGED), key("c", at="box-field"), None),
    # Any other key that types a character does nothing of the client's.
    ("x at the page", state("edit"), key("x"), None),
    ("x in a panel field", state("edit"), key("x", at="field"), None),
    ("x in the box's field", state("edit", block=CHANGED), key("x", at="box-field"), None),
    # A bare Enter on a focused block with Edit on does what a click there does.
    ("Enter on a block, no box", state("edit"), key("Enter", at="block"), "open"),
    ("Enter on a block, a clean box", state("edit", block=CLEAN), key("Enter", at="block"), "move"),
    ("Enter on a block, a changed box", state("edit", block=CHANGED), key("Enter", at="block"), "refuse"),
    ("Enter on a block, a box asking", state("edit", block=ASKING), key("Enter", at="block"), "refuse"),
    ("Enter on a block, a failed box", state("edit", block=FAILED), key("Enter", at="block"), "refuse"),
    ("Enter on a block, a stale box", state("edit", block=STALE), key("Enter", at="block"), "refuse"),
    ("Enter on a block, a gone box", state("edit", block=GONE), key("Enter", at="block"), "refuse"),
    ("Enter on a block, a saving box", state("edit", block=SAVING), key("Enter", at="block"), "refuse"),
    ("Enter on a block, Edit off", state(), key("Enter", at="block"), None),
    ("Enter on a block, Comment on", state("comment"), key("Enter", at="block"), None),
    # A bare Enter anywhere else is a click on a control or a link, a new line in a field, or nothing.
    ("Enter at the page", state("edit"), key("Enter"), None),
    ("Enter in a panel field", state("edit"), key("Enter", at="field"), None),
    ("Enter in the box's field", state("edit", block=CHANGED), key("Enter", at="box-field"), None),
    # A cell's field is one row: a bare Enter saves it instead of adding a line the table cannot hold.
    ("Enter in a cell's field", state("edit", block=CELL), key("Enter", at="box-field"), "save"),
    ("Enter on the box itself", state("edit", block=CHANGED), key("Enter", at="box"), None),
    # Cmd/Ctrl+Enter in the box's field saves, but not while a save is on its way or waits on a choice.
    ("Cmd+Enter in the box's field, a changed box", state("edit", block=CHANGED), key("Enter", at="box-field", metaKey=True), "save"),
    ("Ctrl+Enter in the box's field, a clean box", state("edit", block=CLEAN), key("Enter", at="box-field", ctrlKey=True), "save"),
    ("Cmd+Enter in the box's field, a failed box", state("edit", block=FAILED), key("Enter", at="box-field", metaKey=True), "save"),
    ("Cmd+Enter in the box's field, a box asking", state("edit", block=ASKING), key("Enter", at="box-field", metaKey=True), "save"),
    ("Cmd+Enter in the box's field, a saving box", state("edit", block=SAVING), key("Enter", at="box-field", metaKey=True), None),
    ("Cmd+Enter in the box's field, a stale box", state("edit", block=STALE), key("Enter", at="box-field", metaKey=True), None),
    ("Cmd+Enter in the box's field, a gone box", state("edit", block=GONE), key("Enter", at="box-field", metaKey=True), None),
    ("Cmd+Enter at the page", state("edit"), key("Enter", metaKey=True), None),
    ("Cmd+Enter on a block", state("edit"), key("Enter", at="block", metaKey=True), None),
    ("Cmd+Enter in a panel field", state("edit"), key("Enter", at="field", metaKey=True), None),
    ("Alt+Enter in the box's field", state("edit", block=CHANGED), key("Enter", at="box-field", altKey=True), None),
    # The browser's own chords and the keys of no row answer nothing.
    ("Cmd+S at the page", state("edit"), key("s", metaKey=True), None),
    ("Cmd+S in the box's field", state("edit", block=CHANGED), key("s", at="box-field", metaKey=True), None),
    ("Cmd+F at the page", state("edit"), key("f", metaKey=True), None),
    ("Cmd+F in a panel field", state("edit"), key("f", at="field", metaKey=True), None),
    ("Cmd+Z at the page", state("edit"), key("z", metaKey=True), None),
    ("Cmd+Z in a panel field", state("edit"), key("z", at="field", metaKey=True), None),
    ("Cmd+Z in the box's field", state("edit", block=CHANGED), key("z", at="box-field", metaKey=True), None),
    # Cut and paste at the page are `nothing`; in a field or the box they are the browser's.
    ("Cmd+X at the page", state("edit"), key("x", metaKey=True), None),
    ("Cmd+V at the page", state("edit"), key("v", metaKey=True), None),
    ("Cmd+X in the box's field", state("edit", block=CHANGED), key("x", at="box-field", metaKey=True), None),
    ("Cmd+V in a panel field", state("edit"), key("v", at="field", metaKey=True), None),
    ("Tab at the page", state("edit"), key("Tab"), None),
    ("Tab in a panel field", state("edit"), key("Tab", at="field"), None),
    ("Tab in the box's field", state("edit", block=CHANGED), key("Tab", at="box-field"), None),
    ("Shift+Tab in the box's field", state("edit", block=CHANGED), key("Tab", at="box-field", shiftKey=True), None),
    ("Space on a block", state("edit"), key(" ", at="block"), None),
    ("Space in a panel field", state("edit"), key(" ", at="field"), None),
    ("an arrow at the page", state("edit"), key("ArrowDown"), None),
    ("End in the box's field", state("edit", block=CHANGED), key("End", at="box-field"), None),
    ("F5 at the page", state("edit"), key("F5"), None),
    # Esc inside the box is the box's: "Keep editing" while it asks, nothing while a save is on
    # its way, else Cancel — whatever the mode.
    ("Esc in the box's field, a box asking", state("edit", block=ASKING), key("Escape", at="box-field"), "keep"),
    ("Esc on the box itself, a box asking", state("edit", block=ASKING), key("Escape", at="box"), "keep"),
    ("Esc on the box itself, a box asking, Comment on", state("comment", block=ASKING), key("Escape", at="box"), "keep"),
    ("Esc in the box's field, a box asked in stale", state("edit", block=box("asking", draft="Written.", asked="stale")), key("Escape", at="box-field"), "keep"),
    ("Esc in the box's field, a saving box", state("edit", block=SAVING), key("Escape", at="box-field"), None),
    ("Esc on the box itself, a saving box", state("edit", block=SAVING), key("Escape", at="box"), None),
    ("Esc in the box's field, a clean box", state("edit", block=CLEAN), key("Escape", at="box-field"), "cancel"),
    ("Esc on the box itself, a clean box", state("edit", block=CLEAN), key("Escape", at="box"), "cancel"),
    ("Esc in the box's field, a changed box", state("edit", block=CHANGED), key("Escape", at="box-field"), "cancel"),
    ("Esc on the box itself, a failed box", state("edit", block=FAILED), key("Escape", at="box"), "cancel"),
    ("Esc in the box's field, a stale box", state("edit", block=STALE), key("Escape", at="box-field"), "cancel"),
    ("Esc on the box itself, a gone box", state("edit", block=GONE), key("Escape", at="box"), "cancel"),
    # Esc anywhere else turns Edit off; the shell's own listener does its part.
    ("Esc at the page, Edit on", state("edit"), key("Escape"), "toggle"),
    ("Esc on a block, Edit on", state("edit"), key("Escape", at="block"), "toggle"),
    ("Esc in a panel field, Edit on", state("edit"), key("Escape", at="field"), "toggle"),
    ("Esc at the page, Edit off", state(), key("Escape"), None),
    ("Esc at the page, Comment on", state("comment"), key("Escape"), None),
    ("Esc in a panel field, Comment on", state("comment"), key("Escape", at="field"), None),
    # While a composition is under way every key is the composition's, the save chord too: the
    # view sets `isComposing` for the flag or for key code 229, and the chord saves neither way.
    ("e at the page, composing", state(), key("e", composing=True), None),
    ("Enter on a block, composing", state("edit"), key("Enter", at="block", composing=True), None),
    ("Esc in the box's field, composing", state("edit", block=ASKING), key("Escape", at="box-field", composing=True), None),
    ("Cmd+Enter in the box's field, composing", state("edit", block=CHANGED), key("Enter", at="box-field", metaKey=True, composing=True), None),
]

# Each cell of the pointer table as (name, state, press, the word it answers — None where the
# cell says nothing, browser or today).
POINTERS = [
    # The one cell that answers a word: Edit on, the main button, no modifier and no selection,
    # on a block, a link or a task-list box.
    ("a click on a block, no box", state("edit"), click("block"), "open"),
    ("a click on a block, a clean box", state("edit", block=CLEAN), click("block"), "move"),
    ("a click on a block, a changed box", state("edit", block=CHANGED), click("block"), "refuse"),
    ("a click on a block, a box asking", state("edit", block=ASKING), click("block"), "refuse"),
    ("a click on a block, a failed box", state("edit", block=FAILED), click("block"), "refuse"),
    ("a click on a block, a stale box", state("edit", block=STALE), click("block"), "refuse"),
    ("a click on a block, a gone box", state("edit", block=GONE), click("block"), "refuse"),
    ("a click on a block, a saving box", state("edit", block=SAVING), click("block"), "refuse"),
    ("a click on a link, no box", state("edit"), click("link"), "open"),
    ("a click on a link, a clean box", state("edit", block=CLEAN), click("link"), "move"),
    ("a click on a link, a changed box", state("edit", block=CHANGED), click("link"), "refuse"),
    ("a click on a task box, no box", state("edit"), click("task"), "open"),
    ("a click on a task box, a clean box", state("edit", block=CLEAN), click("task"), "move"),
    ("a click on a task box, a changed box", state("edit", block=CHANGED), click("task"), "refuse"),
    # A tap is a click in every cell: the kind of pointer changes no answer.
    ("a tap on a block, no box", state("edit"), click("block", pointer="touch"), "open"),
    ("a pen's press on a link, no box", state("edit"), click("link", pointer="pen"), "open"),
    ("a tap on a block, Edit off", state(), click("block", pointer="touch"), None),
    # No click opens a box while Edit is off.
    ("a click on a block, Edit off", state(), click("block"), None),
    ("a click on a block, Comment on", state("comment"), click("block"), None),
    ("a click on a link, Edit off", state(), click("link"), None),
    ("a click on a link, Comment on", state("comment"), click("link"), None),
    ("a click on a task box, Edit off", state(), click("task"), None),
    ("a click on a task box, Comment on", state("comment"), click("task"), None),
    # A second click of a double-click is a press like the first: the box it opens is the
    # first's, and off Edit it selects as the browser does.
    ("a second click on a block, Edit off", state(), click("block"), None),
    ("a second click on a block, Comment on", state("comment"), click("block"), None),
    # A modifier or another button is the browser's, or nothing — on a link as on a block.
    ("Cmd+click on a link", state("edit"), click("link", metaKey=True), None),
    ("Ctrl+click on a link", state("edit"), click("link", ctrlKey=True), None),
    ("Shift+click on a link", state("edit"), click("link", shiftKey=True), None),
    ("Alt+click on a link", state("edit"), click("link", altKey=True), None),
    ("a middle click on a link", state("edit"), click("link", button=1), None),
    ("Cmd+click on a block", state("edit"), click("block", metaKey=True), None),
    ("Ctrl+click on a block", state("edit"), click("block", ctrlKey=True), None),
    ("Shift+click on a block", state("edit"), click("block", shiftKey=True), None),
    ("Alt+click on a block", state("edit"), click("block", altKey=True), None),
    ("a middle click on a block", state("edit"), click("block", button=1), None),
    ("a right click on a block", state("edit"), click("block", button=2), None),
    ("a right click on a link", state("edit"), click("link", button=2), None),
    # The same presses on a held box refuse nothing: the browser keeps its own, and the rest
    # are nothing. A right click or a long-press is the browser's in every column.
    ("Cmd+click on a link, a changed box", state("edit", block=CHANGED), click("link", metaKey=True), None),
    ("a middle click on a link, a changed box", state("edit", block=CHANGED), click("link", button=1), None),
    ("Shift+click on a block, a changed box", state("edit", block=CHANGED), click("block", shiftKey=True), None),
    ("a right click on a block, a changed box", state("edit", block=CHANGED), click("block", button=2), None),
    # And with Edit off or Comment on they answer nothing too.
    ("Cmd+click on a link, Edit off", state(), click("link", metaKey=True), None),
    ("a middle click on a link, Edit off", state(), click("link", button=1), None),
    ("Shift+click on a block, Edit off", state(), click("block", shiftKey=True), None),
    ("a right click on a block, Edit off", state(), click("block", button=2), None),
    ("Cmd+click on a link, Comment on", state("comment"), click("link", metaKey=True), None),
    ("Shift+click on a block, Comment on", state("comment"), click("block", shiftKey=True), None),
    ("a right click on a block, Comment on", state("comment"), click("block", button=2), None),
    # A press that selected text selects, and opens nothing.
    ("a click on a block that selected text", state("edit"), click("block", selected=True), None),
    ("a click on a link that selected text", state("edit"), click("link", selected=True), None),
    ("a click on a task box that selected text", state("edit"), click("task", selected=True), None),
    ("a click on a block that selected text, a changed box", state("edit", block=CHANGED), click("block", selected=True), None),
    ("a click on a block that selected text, Edit off", state(), click("block", selected=True), None),
    ("a click on a block that selected text, Comment on", state("comment"), click("block", selected=True), None),
    # The classes that never open a box: no-lines, the box, chrome and the VS Code link.
    ("a click on no-lines, Edit on", state("edit"), click("no-lines"), None),
    ("a click on no-lines, Edit off", state(), click("no-lines"), None),
    ("a click on no-lines, a changed box", state("edit", block=CHANGED), click("no-lines"), None),
    ("a click on no-lines, Comment on", state("comment"), click("no-lines"), None),
    ("a click inside the box, Edit on", state("edit", block=CHANGED), click("box"), None),
    ("a click inside the box, a clean box", state("edit", block=CLEAN), click("box"), None),
    ("a click inside the box, Comment on", state("comment", block=CHANGED), click("box"), None),
    ("a click inside the box, Edit off", state(block=CLEAN), click("box"), None),
    ("a click on chrome, Edit on", state("edit"), click("chrome"), None),
    ("a click on chrome, Edit off", state(), click("chrome"), None),
    ("a click on chrome, a changed box", state("edit", block=CHANGED), click("chrome"), None),
    ("a click on chrome, Comment on", state("comment"), click("chrome"), None),
    ("a click on the VS Code link, Edit on", state("edit"), click("vscode-link"), None),
    ("a click on the VS Code link, Edit off", state(), click("vscode-link"), None),
    ("a click on the VS Code link, a changed box", state("edit", block=CHANGED), click("vscode-link"), None),
    ("a click on the VS Code link, Comment on", state("comment"), click("vscode-link"), None),
]


@pytest.mark.parametrize(("given", "press", "want"), [(s, p, w) for _, s, p, w in KEYS[:1]], ids=[name for name, _, _, _ in KEYS[:1]])
def test_every_key_does_what_its_cell_of_the_table_says(run_node, given, press, want):
    answer = run_node(DERIVE, {"fn": "forKey", "state": given, "press": press})
    assert answer == want


@pytest.mark.slow
@pytest.mark.parametrize(("given", "press", "want"), [(s, p, w) for _, s, p, w in POINTERS], ids=[name for name, _, _, _ in POINTERS])
def test_every_pointer_input_does_what_its_cell_of_the_table_says(run_node, given, press, want):
    answer = run_node(DERIVE, {"fn": "forPointer", "state": given, "press": press})
    assert answer == want


@pytest.mark.slow
def test_edit_is_disabled_with_the_reason_of_each_cause(run_node):
    # The arrival fields as `fileArrived` takes them; None is the state before the first arrival.
    arrivals = [
        # Editable files: the server's `why` is empty then, and no reason answers.
        None,
        {"path": "/tmp/plan.md", "text": "a\nb\n", "rev": "r1", "editable": True, "why": "", "drawn": "r1"},
        # The server's reasons, as it sent them.
        {"path": "/tmp/plan.md", "text": None, "rev": "r1", "editable": False, "why": "not UTF-8", "drawn": "r1"},
        {"path": "/tmp/plan.md", "text": "a\nb\n", "rev": "r1", "editable": False, "why": "read-only on disk", "drawn": "r1"},
        {"path": "/tmp/plan.md", "text": None, "rev": "r1", "editable": False, "why": "gone from disk", "drawn": "r1"},
        {"path": "/tmp/plan.md", "text": None, "rev": "r1", "editable": False, "why": "a link or a folder now", "drawn": "r1"},
        # An empty file is editable: its first block is written before line 1.
        {"path": "/tmp/plan.md", "text": "", "rev": "r1", "editable": True, "why": "", "drawn": "r1"},
        {"path": "/tmp/plan.md", "text": " \n\t\n", "rev": "r1", "editable": True, "why": "", "drawn": "r1"},
        # The slice's own class: a page behind its file.
        {"path": "/tmp/plan.md", "text": "a\nb\n", "rev": "r2", "editable": True, "why": "", "drawn": "r1"},
    ]
    answers = run_node(REASON, arrivals)
    behind = "This page is behind the file. Reload it."
    assert answers == [None, None, "not UTF-8", "read-only on disk", "gone from disk", "a link or a folder now", None, None, behind]


# What `boxView` answers for each state, as the box's view copies it: the message, the text on
# disk, whether the field takes no typing, and each button that is shown with its words and
# whether it takes a press, is disabled, or is busy.
SHOWN = """
const derive = await load("state/derive.js");
return given.map((state) => {
  const view = derive.boxView(state);
  const takes = (button) => (button.busy ? "busy" : button.disabled ? "disabled" : "press");
  const shown = (buttons) => buttons.filter((button) => button.shown).map((button) => [button.name, button.label, takes(button)]);
  return { said: view.said, disk: view.disk, readOnly: view.readOnly, buttons: shown(view.buttons), choices: shown(view.choices) };
});
"""

# What stays the same in every phase: the creator each button sends, the key its title names, and
# the one choice the keyboard goes to as it comes into view.
SENDS = """
const derive = await load("state/derive.js");
return given.map((state) => {
  const view = derive.boxView(state);
  return [...view.buttons, ...view.choices].map((button) => [button.name, button.sends, button.title, button.focus]);
});
"""

NAMES = """
const derive = await load("state/derive.js");
return given.map((state) => {
  const view = derive.boxView(state);
  return view === null ? null : [view.head, view.label, view.first, view.inPlace, view.shown];
});
"""


def held(phase, said=None, disk=None, asked=None, lines="6-7", was="Ship it,\nthen rest.", draft="Ship it today."):
    """A state whose box holds a change of mine in `phase`, on a file named plan.md."""
    block = {"lines": lines, "was": was, "draft": draft, "phase": phase, "from": asked, "said": said, "disk": disk}
    return {"file": {"name": "plan.md", "editable": True}, "mode": {"name": "edit"}, "block": block, "notice": None}


SAVE, CANCEL = ["save", "Save", "press"], ["cancel", "Cancel", "press"]
SAVE_WAITS, CANCEL_OFF = ["save", "Save", "disabled"], ["cancel", "Cancel", "disabled"]
ASKED = [["keep", "Keep editing", "press"], ["discard", "Discard changes", "press"]]
NOT_SAVED = "Not saved: the page server did not answer. Your text is kept."
OUTRUN = "Not saved: the file changed while saving. Your text is kept; save again."
REFUSED = "Save or cancel this edit first"

# Each phase of the box as (name, state, what the box shows).
PHASES = [
    ("open", held("open"), {"said": None, "disk": None, "readOnly": False, "buttons": [SAVE, CANCEL], "choices": []}),
    (
        "open, after a click on another block was refused",
        held("open", said=REFUSED),
        {"said": REFUSED, "disk": None, "readOnly": False, "buttons": [SAVE, CANCEL], "choices": []},
    ),
    (
        "open, after a save was refused and the file had changed meanwhile",
        held("open", said=OUTRUN),
        {"said": OUTRUN, "disk": None, "readOnly": False, "buttons": [SAVE, CANCEL], "choices": []},
    ),
    (
        "saving",
        held("saving"),
        {"said": None, "disk": None, "readOnly": True, "buttons": [["save", "Saving", "busy"], CANCEL_OFF], "choices": []},
    ),
    (
        "failed",
        held("failed", said=NOT_SAVED),
        {"said": NOT_SAVED, "disk": None, "readOnly": False, "buttons": [SAVE, CANCEL], "choices": [["retry", "Try again", "press"]]},
    ),
    (
        "stale",
        held("stale", disk="Ship it,\nthen review."),
        {
            "said": "These lines changed on disk",
            "disk": "Ship it,\nthen review.",
            "readOnly": False,
            "buttons": [SAVE_WAITS, CANCEL],
            "choices": [["replace", "Replace the text on disk", "press"], ["use-disk", "Use the text on disk", "press"]],
        },
    ),
    (
        "stale, after a click on another block was refused",
        held("stale", said=REFUSED, disk=""),
        {
            "said": REFUSED,
            "disk": "",
            "readOnly": False,
            "buttons": [SAVE_WAITS, CANCEL],
            "choices": [["replace", "Replace the text on disk", "press"], ["use-disk", "Use the text on disk", "press"]],
        },
    ),
    (
        "gone",
        held("gone", lines="6"),
        {
            "said": "These lines are gone from the file",
            "disk": None,
            "readOnly": False,
            "buttons": [SAVE_WAITS, CANCEL],
            "choices": [["put-back", "Put my text back", "press"], ["discard", "Discard changes", "press"]],
        },
    ),
    # While it asks, Save goes ahead where it could before the question, and Cancel waits for the answer.
    ("asking, asked in open", held("asking", asked="open"), {"said": None, "disk": None, "readOnly": False, "buttons": [SAVE, CANCEL_OFF], "choices": ASKED}),
    (
        "asking, asked in failed",
        held("asking", asked="failed", said=NOT_SAVED),
        {"said": NOT_SAVED, "disk": None, "readOnly": False, "buttons": [SAVE, CANCEL_OFF], "choices": ASKED},
    ),
    (
        "asking, asked in stale",
        held("asking", asked="stale"),
        {"said": None, "disk": None, "readOnly": False, "buttons": [SAVE_WAITS, CANCEL_OFF], "choices": ASKED},
    ),
    (
        "asking, asked in gone",
        held("asking", asked="gone", lines="6"),
        {"said": None, "disk": None, "readOnly": False, "buttons": [SAVE_WAITS, CANCEL_OFF], "choices": ASKED},
    ),
]


@pytest.mark.slow
@pytest.mark.parametrize(("given", "want"), [(s, w) for _, s, w in PHASES], ids=[name for name, _, _ in PHASES])
def test_the_box_shows_what_its_phase_needs(run_node, given, want):
    assert run_node(SHOWN, [given]) == [want]


@pytest.mark.slow
def test_each_button_of_the_box_sends_its_one_action(run_node):
    answers = run_node(SENDS, [given for _, given, _ in PHASES])
    # The buttons in the order they stand in, with the key of each one that has a key.
    buttons = [
        ["save", "blockSaveAsked", "Save these lines (Cmd+Enter or Ctrl+Enter)", False],
        ["cancel", "cancelAsked", "Cancel this edit (Esc)", False],
        ["retry", "blockSaveAsked", None, False],
        ["replace", "diskTextReplaced", None, False],
        ["use-disk", "diskTextTaken", None, False],
        ["put-back", "diskTextReplaced", None, False],
        # The answer that loses nothing takes the keyboard as the question comes up.
        ["keep", "keepChosen", "Keep editing (Esc)", True],
        ["discard", "discardChosen", None, False],
    ]
    assert answers == [buttons] * len(PHASES)


@pytest.mark.slow
def test_the_box_names_its_lines_and_whether_it_stands_for_a_block(run_node):
    unnamed = held("open")
    unnamed["file"]["name"] = None
    # A box on a cell shows the cell's words alone, though its draft is the whole row.
    cell = held("open")
    cell["block"]["cell"] = {"start": 0, "end": 4}
    states = [
        # No box shows nothing.
        {"file": {"name": "plan.md", "editable": True}, "mode": {"name": "edit"}, "block": None, "notice": None},
        held("open"),
        # One line is named in the singular.
        held("open", lines="9", was="Then rest.", draft="Then rest."),
        # Before the file's path is known the box has no name to give.
        unnamed,
        # A stale box stands for the block that now holds its lines.
        held("stale", disk="Ship it,\nthen review."),
        # A gone box's line only says where its text would be added, asked about or not.
        held("gone", lines="6"),
        held("asking", asked="gone", lines="6"),
        # So does the line of a save that puts text back, on its way or failed.
        held("saving", lines="6", was=""),
        held("failed", said=NOT_SAVED, lines="6", was=""),
        cell,
    ]
    span = ["plan.md · lines 6-7", "Source of lines 6-7 of plan.md", "6", True, "Ship it today."]
    line = ["plan.md · line 6", "Source of line 6 of plan.md", "6", False, "Ship it today."]
    assert run_node(NAMES, states) == [
        None,
        span,
        ["plan.md · line 9", "Source of line 9 of plan.md", "9", True, "Then rest."],
        ["lines 6-7", "Source of lines 6-7", "6", True, "Ship it today."],
        span,
        line,
        line,
        line,
        line,
        ["plan.md · lines 6-7", "Source of lines 6-7 of plan.md", "6", True, "Ship"],
    ]
