"""`place` says where a block's old text stands in a new text: at its lines, at a moved span, at the
one other place it stands, or stale/gone by what is left of the box's span. Every case is one line
of the rule, the text the page held beside the file's new text."""

BODY = """
const { place } = await load("lib/place.js");
return given.map(([text, box, before]) => place(text, box, before));
"""


def test_a_block_is_placed_in_a_new_text_by_its_old_text_and_the_text_the_page_held(run_node):
    before = "a\nb\nc\nd\ne\n"
    placed = run_node(
        BODY,
        [
            # The old text still stands at the box's lines.
            ["a\nb\nX\nd\ne\n", {"lines": "2", "was": "b", "draft": "b"}, before],
            # A line inserted above moves the span; the old text stands at it.
            ["a\nb\nX\nc\nd\ne\n", {"lines": "3", "was": "c", "draft": "c"}, before],
            ["a\nb\nX\nc\nd\ne\n", {"lines": "3-4", "was": "c\nd", "draft": "c\nd"}, before],
            # A line deleted above moves the span back.
            ["a\nc\nd\ne\n", {"lines": "4", "was": "d", "draft": "d"}, before],
            # The old text moved away and stands at exactly one other place.
            ["a\nc\nd\nb\ne\n", {"lines": "2", "was": "b", "draft": "b"}, before],
            # Its own lines changed: stale at what is left of the span.
            ["a\nb\nX\nd\ne\n", {"lines": "3", "was": "c", "draft": "c"}, before],
            ["a\nb\nc\nX\nY\ne\n", {"lines": "3-4", "was": "c\nd", "draft": "c\nd"}, before],
            # Its lines are deleted: gone at the line the text would be added before.
            ["a\nb\nd\ne\n", {"lines": "3", "was": "c", "draft": "c"}, before],
            # It stands twice, and its own lines changed: stale at the moved span.
            ["a\nx\nc\nb\nb\n", {"lines": "2", "was": "b", "draft": "b"}, "a\nb\nc\nb\nd\n"],
            # An empty old text is an insert point: at the line its line moved to.
            ["x\ny\n", {"lines": "2", "was": "", "draft": ""}, "a\nx\ny\n"],
        ],
    )
    assert placed == [
        {"placed": "at", "lines": "2"},
        {"placed": "at", "lines": "4"},
        {"placed": "at", "lines": "4-5"},
        {"placed": "at", "lines": "3"},
        {"placed": "at", "lines": "4"},
        {"placed": "stale", "lines": "3"},
        {"placed": "stale", "lines": "3-5"},
        {"placed": "gone", "lines": "3"},
        {"placed": "stale", "lines": "2-5"},
        {"placed": "at", "lines": "1"},
    ]


# def test_a_line_past_the_end_stays_past_the_end(run_node):
#     before = "a\nb\n"
#     placed = run_node(
#         BODY,
#         [
#             # An insert point one past the last line moves with the lines above it.
#             ["X\na\nb\n", {"lines": "3", "was": "", "draft": ""}, before],
#             # A box already gone at one past the last line keeps that place.
#             ["X\na\nb\n", {"lines": "3", "was": "c", "draft": "c"}, before],
#         ],
#     )
#     assert placed == [
#         {"placed": "at", "lines": "4"},
#         {"placed": "stale", "lines": "4"},
#     ]


# def test_a_line_past_the_end_follows_a_shorter_text(run_node):
#     # red-first: exempt the old numbers reach these lines through p + 1; the cases pin the
#     # boundary a fix that sends the line anywhere but old + d would move.
#     before = "a\nb\nc\n"
#     placed = run_node(
#         BODY,
#         [
#             # A shorter text: one past the old end moves to one past the new end.
#             ["a\n", {"lines": "4", "was": "", "draft": ""}, before],
#             # An unchanged text keeps the line where it was.
#             ["a\nb\nc\n", {"lines": "4", "was": "", "draft": ""}, before],
#         ],
#     )
#     assert placed == [
#         {"placed": "at", "lines": "2"},
#         {"placed": "at", "lines": "4"},
#     ]


# def test_after_a_reload_a_block_is_placed_by_its_old_text_and_its_line_numbers(run_node):
#     placed = run_node(
#         BODY,
#         [
#             # The old text still stands at the box's lines.
#             ["a\nb\nc\n", {"lines": "2", "was": "b", "draft": "b"}],
#             # It stands at exactly one other place.
#             ["a\nb\nc\n", {"lines": "3", "was": "b", "draft": "b"}, None],
#             # The file ends inside the span: stale at the line numbers cut to the file.
#             ["a\nb\nc\nd\n", {"lines": "4-5", "was": "d\ne", "draft": "d\ne"}],
#             ["a\nb\nc\nd\n", {"lines": "2-3", "was": "x\ny", "draft": "x\ny"}],
#             # The file ends before the box's lines: gone at one past the last line.
#             ["a\nb\n", {"lines": "6-7", "was": "f\ng", "draft": "f\ng"}, None],
#             ["", {"lines": "3", "was": "x", "draft": "x"}],
#             # An insert point is at its line cut to one past the last line.
#             ["x\ny\n", {"lines": "5", "was": "", "draft": ""}],
#         ],
#     )
#     assert placed == [
#         {"placed": "at", "lines": "2"},
#         {"placed": "at", "lines": "2"},
#         {"placed": "stale", "lines": "4"},
#         {"placed": "stale", "lines": "2-3"},
#         {"placed": "gone", "lines": "3"},
#         {"placed": "gone", "lines": "1"},
#         {"placed": "at", "lines": "3"},
#     ]


# def test_a_block_whose_lines_hold_its_draft_is_placed_as_saved(run_node):
#     before = "a\nb\nc\n"
#     placed = run_node(
#         BODY,
#         [
#             # The draft differs from the old text and stands at the box's first line.
#             ["a\nB\nc\n", {"lines": "2", "was": "b", "draft": "B"}, before],
#             ["a\nX\nY\nc\n", {"lines": "2-3", "was": "b\nc", "draft": "X\nY\nc"}, before],
#             # An empty draft whose lines are deleted is a removal that landed.
#             ["a\nc\n", {"lines": "2", "was": "b", "draft": ""}, before],
#             # A draft equal to the old text is never saved: it stays at its lines,
#             # and deleted lines are gone, not saved.
#             ["a\nb\nc\n", {"lines": "2", "was": "b", "draft": "b"}, before],
#             ["a\nc\n", {"lines": "2", "was": "b", "draft": "b"}, before],
#             # A draft that stands anywhere but the first line does not save.
#             ["a\nb\nz\n", {"lines": "2", "was": "b", "draft": "z"}, before],
#             # A draft that drops the block's last lines landed: it stood at its first line in the
#             # text the page held too, but the block's old text no longer stands.
#             [
#                 "intro\n\na\n\nend\n",
#                 {"lines": "3-4", "was": "a\nb", "draft": "a"},
#                 "intro\n\na\nb\n\nend\n",
#             ],
#         ],
#     )
#     assert placed == [
#         {"placed": "saved", "lines": None},
#         {"placed": "saved", "lines": None},
#         {"placed": "saved", "lines": None},
#         {"placed": "at", "lines": "2"},
#         {"placed": "gone", "lines": "2"},
#         {"placed": "at", "lines": "2"},
#         {"placed": "saved", "lines": None},
#     ]


# def test_a_draft_that_stood_at_its_lines_before_the_change_is_not_saved_by_it(run_node):
#     # A draft that adds the line already below its block stands at the box's first line in the
#     # text the page held: a change elsewhere in the file is not that save landing.
#     before = "intro\n\nb\nx\n"
#     placed = run_node(
#         BODY,
#         [
#             ["Intro edited\n\nb\nx\n", {"lines": "3", "was": "b", "draft": "b\nx"}, before],
#             # The same draft does land when the change is its own.
#             ["intro\n\nb\nx\nx\n", {"lines": "3", "was": "b", "draft": "b\nx"}, "intro\n\nb\ny\n"],
#             # A shortened draft stood there too: a change to the line it drops is someone
#             # else's edit, not that save landing, so the block is stale, not saved.
#             [
#                 "intro\n\na\nc\n\nend\n",
#                 {"lines": "3-4", "was": "a\nb", "draft": "a"},
#                 "intro\n\na\nb\n\nend\n",
#             ],
#             # A box whose old text is gone, with a one-line draft that already stood at its line:
#             # a change elsewhere neither saves it nor drops the draft.
#             ["Intro edited\n\nq\n", {"lines": "3", "was": "b", "draft": "q"}, "intro\n\nq\n"],
#             # The same for an insert point whose draft already stood at its line.
#             ["Intro edited\n\nq\n", {"lines": "3", "was": "", "draft": "q"}, "intro\n\nq\n"],
#         ],
#     )
#     assert placed == [
#         {"placed": "at", "lines": "3"},
#         {"placed": "saved", "lines": None},
#         {"placed": "stale", "lines": "3-4"},
#         {"placed": "stale", "lines": "3"},
#         {"placed": "at", "lines": "3"},
#     ]
