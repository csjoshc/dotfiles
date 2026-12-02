"""The `mode` slice: one of "none", "comment" and "edit". Edit turns on only for a file the page
may edit, and a file that stops being editable turns it off; Comment comes only from the shell's
mirror, and a stored Comment is never restored. Actions of other slices are literals here."""

MODE = """
const { actions, reducer } = await load("state/mode.js");
return given.map(({ state, call }) => {
  const action = call[0] === "raw" ? call[1] : actions[call[0]](call[1]);
  const next = reducer(state, action);
  return { same: next === state.mode, mode: next };
});
"""


def state(file=None, mode="none", block=None, notice=None):
    """A literal of the four slices: `file` is an editable file the page has drawn, `mode` a name."""
    return {
        "file": {
            "path": "/tmp/plan.md",
            "name": "plan.md",
            "text": "a\nb\n",
            "rev": "r1",
            "drawn": "r1",
            "editable": True,
            "why": "",
            **(file or {}),
        },
        "mode": {"name": mode},
        "block": block,
        "notice": notice,
    }


def arrival(**fields):
    """A `fileArrived` action literal, as `state/file.js` makes it: an editable new revision."""
    return [
        "raw",
        {"type": "fileArrived", "text": "a\nb\nc\n", "rev": "r2", "editable": True, "why": "", "drawn": "r2", **fields},
    ]


def test_comment_and_edit_are_never_on_together(run_node):
    answers = run_node(
        MODE,
        [
            # Edit chosen on a file that may be edited: Edit is on.
            {"state": state(), "call": ["modeChosen", True]},
            # The shell says Comment is on: the mode is Comment, so Edit is off.
            {"state": state(mode="edit"), "call": ["modeMirrored", True]},
            # Edit chosen over Comment: Edit, not Comment.
            {"state": state(mode="comment"), "call": ["modeChosen", True]},
            # The shell says Comment is off: it goes and nothing else comes on...
            {"state": state(mode="comment"), "call": ["modeMirrored", False]},
            # ...while Edit answers the same word by staying on.
            {"state": state(mode="edit"), "call": ["modeMirrored", False]},
            # Edit chosen off.
            {"state": state(mode="edit"), "call": ["modeChosen", False]},
            # A stored Edit comes back on a file that may be edited; a stored Comment never does.
            {"state": state(), "call": ["raw", {"type": "restored", "mode": {"name": "edit"}, "block": None}]},
            {"state": state(), "call": ["raw", {"type": "restored", "mode": {"name": "comment"}, "block": None}]},
        ],
    )
    assert answers == [
        {"same": False, "mode": {"name": "edit"}},
        {"same": False, "mode": {"name": "comment"}},
        {"same": False, "mode": {"name": "edit"}},
        {"same": False, "mode": {"name": "none"}},
        {"same": True, "mode": {"name": "edit"}},
        {"same": False, "mode": {"name": "none"}},
        {"same": False, "mode": {"name": "edit"}},
        {"same": True, "mode": {"name": "none"}},
    ]


# def test_a_mode_chosen_or_mirrored_again_is_the_same_object(run_node):
#     answers = run_node(
#         MODE,
#         [
#             {"state": state(mode="edit"), "call": ["modeChosen", True]},
#             {"state": state(mode="comment"), "call": ["modeMirrored", True]},
#         ],
#     )
#     assert answers == [
#         {"same": True, "mode": {"name": "edit"}},
#         {"same": True, "mode": {"name": "comment"}},
#     ]


# def test_edit_does_not_turn_on_for_a_file_that_is_not_editable(run_node):
#     answers = run_node(
#         MODE,
#         [
#             # The file is gone.
#             {"state": state(file={"text": None, "editable": False, "why": "gone from disk"}), "call": ["modeChosen", True]},
#             # The file is read-only, and Comment being on makes no difference.
#             {"state": state(file={"editable": False, "why": "read-only on disk"}, mode="comment"), "call": ["modeChosen", True]},
#             # A file of white space alone.
#             {
#                 "state": state(file={"text": " \n", "editable": False, "why": "This file is empty: there is no block to edit."}),
#                 "call": ["modeChosen", True],
#             },
#             # Nor does a stored Edit come back on it.
#             {
#                 "state": state(file={"editable": False, "why": "gone from disk"}),
#                 "call": ["raw", {"type": "restored", "mode": {"name": "edit"}, "block": None}],
#             },
#         ],
#     )
#     assert answers == [
#         {"same": True, "mode": {"name": "none"}},
#         {"same": True, "mode": {"name": "comment"}},
#         {"same": True, "mode": {"name": "none"}},
#         {"same": True, "mode": {"name": "none"}},
#     ]


# def test_a_file_that_stops_being_editable_turns_edit_off(run_node):
#     answers = run_node(
#         MODE,
#         [
#             # The file is now read-only.
#             {"state": state(mode="edit"), "call": arrival(editable=False, why="read-only on disk")},
#             # The page is behind the file.
#             {"state": state(mode="edit"), "call": arrival(drawn="r1")},
#             # The file became white space alone.
#             {"state": state(mode="edit"), "call": arrival(text=" \n\t\n")},
#             # Still editable: Edit stays.
#             {"state": state(mode="edit"), "call": arrival()},
#             # The revision the page already holds is no arrival.
#             {"state": state(mode="edit"), "call": arrival(rev="r1")},
#             # Only Edit goes: Comment and none keep out of it.
#             {"state": state(mode="comment"), "call": arrival(editable=False, why="read-only on disk")},
#             {"state": state(), "call": arrival(editable=False, why="read-only on disk")},
#         ],
#     )
#     assert answers == [
#         {"same": False, "mode": {"name": "none"}},
#         {"same": False, "mode": {"name": "none"}},
#         {"same": False, "mode": {"name": "none"}},
#         {"same": True, "mode": {"name": "edit"}},
#         {"same": True, "mode": {"name": "edit"}},
#         {"same": True, "mode": {"name": "comment"}},
#         {"same": True, "mode": {"name": "none"}},
#     ]
