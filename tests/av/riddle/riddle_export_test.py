"""riddle/export.py: a note and its thoughts as Markdown, for the owner to take out of av. Pure."""


import pytest
from avlib.riddle import export

pytestmark = pytest.mark.pure

NOTE = "# Search rewrite\n\nThe new search is faster.\n"

THOUGHTS = [
    {
        "id": 1,
        "quote": "The new search is faster",
        "lines": "3",
        "state": "open",
        "messages": [
            {"by": "you", "text": "Riddle this", "request": "7a56", "call": "challenge"},
            {"by": "riddle", "text": "Faster at the middle or at the tail?", "request": "7a56"},
        ],
    },
    {
        "id": 2,
        "quote": "Search rewrite",
        "lines": "1",
        "state": "open",
        "messages": [
            {"by": "riddle", "text": "Rewrite of what, for whom?", "request": "9b01"},
        ],
    },
]


def test_without_thoughts_the_export_is_the_note():
    assert export.markdown(NOTE, THOUGHTS, False) == NOTE
    assert export.markdown("no line end", THOUGHTS, False) == "no line end"


EXPORTED = (
    "# Search rewrite\n\nThe new search is faster.\n\n---\n\n"
    "> The new search is faster\n\n"
    "**You:** Riddle this\n\n"
    "**riddle:** Faster at the middle or at the tail?\n\n"
    "> Search rewrite\n\n"
    "**riddle:** Rewrite of what, for whom?\n"
)


# def test_with_thoughts_each_quote_and_its_messages_follow_a_rule():
#     assert export.markdown(NOTE, THOUGHTS, True) == EXPORTED


# def test_the_note_itself_is_exported_as_it_is():
#     # red-first: exempt the note went out as it is before a thought's text was escaped, and still must
#     note = ("---\ntitle: a *note*\n---\n\n# Heading\n\n- [x] done & <b>dusted</b>\n1. `code`, ~~gone~~\n\n"
#             "> [a link](https://host/?q=1) \\* ![x](y.png)\n")
#     assert export.markdown(note, THOUGHTS, True).startswith(f"{note}\n---\n\n> The new search is faster\n\n")
#     assert export.markdown(note, THOUGHTS, False) == note


# @pytest.mark.parametrize(("text", "written"), [
#     pytest.param("*slanted*, **bold** and _so_", r"\*slanted\*, \*\*bold\*\* and \_so\_", id="emphasis"),
#     pytest.param("`code`", r"\`code\`", id="code span"),
#     pytest.param("```sh", r"\`\`\`sh", id="fence"),
#     pytest.param("~~~", r"\~\~\~", id="fence of tildes"),
#     pytest.param("[the plan](plan.md)", r"\[the plan\](plan.md)", id="link"),
#     pytest.param("![x](y.png)", r"!\[x\](y.png)", id="image"),
#     pytest.param("<script>alert(1)</script>", r"\<script>alert(1)\</script>", id="raw HTML"),
#     pytest.param("&amp; &#35;", r"\&amp; \&#35;", id="entity"),
#     pytest.param("# Heading", r"\# Heading", id="heading"),
#     pytest.param("> quote", r"\> quote", id="block quote"),
#     pytest.param("- item", r"\- item", id="list of dashes"),
#     pytest.param("+ item", r"\+ item", id="list of pluses"),
#     pytest.param("* item", r"\* item", id="list of stars"),
#     pytest.param("1. item", r"1\. item", id="numbered list"),
#     pytest.param("2) item", r"2\) item", id="numbered list with a bracket"),
#     pytest.param("---", r"\---", id="rule"),
#     pytest.param("***", r"\*\*\*", id="rule of stars"),
#     pytest.param("===", r"\===", id="setext underline"),
#     pytest.param("| a | b |", r"\| a \| b \|", id="table row"),
#     pytest.param(":-:", r"\:-:", id="second row of a table"),
#     pytest.param("~~gone~~", r"\~\~gone\~\~", id="strikethrough"),
#     pytest.param(r"a \* b", r"a \\\* b", id="backslash"),
#     # cmark-gfm links these two from the source and would show a backslash inside one, so neither stays a link.
#     pytest.param("https://host/a_b", r"https\://host/a\_b", id="address"),
#     pytest.param("www.host.test, WWW.HOST.TEST", r"www\.host.test, WWW\.HOST.TEST", id="address with no scheme"),
#     pytest.param("    code", "&#32;   code", id="indented"),
#     pytest.param("\tcode", "&#9;code", id="indented by a tab"),
#     # cmark-gfm takes these two for blanks before the second row of a table.
#     pytest.param("\v-", "&#11;-", id="behind a vertical tab"),
#     pytest.param("\f:-:", "&#12;:-:", id="behind a form feed"),
#     pytest.param("one\ntwo", "one\\\ntwo", id="two lines"),
#     pytest.param("one\r\n\r\n \n# two\n", "one\\\n\\# two", id="a run of line ends"),
#     pytest.param('3.5 ms - or 40% (about) - at a+b=c: "more"; yes!',
#                  '3.5 ms - or 40% (about) - at a+b=c: "more"; yes!', id="no mark"),
# ])
# def test_each_mark_is_written_so_it_shows_as_text(text: str, written: str) -> None:
#     thoughts = [{"id": 1, "quote": None, "lines": "", "state": "open",
#                  "messages": [{"by": "you", "text": text}, {"by": "riddle", "text": text}]}]
#     assert export.markdown("the note\n", thoughts, True) == (
#         f"the note\n\n---\n\n**You:** {written}\n\n**riddle:** {written}\n"
#     )


# def test_the_text_that_stood_before_a_quote_is_not_exported():
#     # A thought keeps it to tell two places of the same words apart on the page: it is no word of the thought.
#     with_it = [{**THOUGHTS[0], "prefix": "<b>Before</b> the words, "}, THOUGHTS[1]]
#     assert export.markdown(NOTE, with_it, True) == export.markdown(NOTE, THOUGHTS, True)
#     assert "Before" not in export.markdown(NOTE, with_it, True)


# def test_a_dismissed_thought_is_left_out():
#     thoughts: list[dict] = [
#         {"id": 1, "quote": "old words", "lines": "1", "state": "dismissed",
#          "messages": [{"by": "you", "text": "not shown"}]},
#         {"id": 2, "quote": "settled words", "lines": "2", "state": "resolved",
#          "messages": [{"by": "riddle", "text": "resolved stays"}]},
#         {"id": 3, "quote": None, "lines": "", "state": "open",
#          "messages": [{"by": "you", "text": "about it all\nover two lines"},
#                       {"by": "riddle", "text": "the whole note"}]},
#     ]
#     assert export.markdown("the note\n", thoughts, True) == (
#         "the note\n\n---\n\n"
#         "> settled words\n\n"
#         "**riddle:** resolved stays\n\n"
#         "**You:** about it all\\\nover two lines\n\n"
#         "**riddle:** the whole note\n"
#     )


# def test_a_sketch_exports_as_its_title_and_data():
#     thoughts: list[dict] = [{"id": 1, "quote": None, "lines": "", "state": "open", "messages": [
#         {"by": "riddle", "text": "Here is the data.",
#          "sketch": {"kind": "chart", "type": "bar", "title": "Latency", "unit": "ms",
#                     "points": [{"label": "before", "value": 180}, {"label": "after", "value": 120}]}},
#         {"by": "riddle", "text": "And a bare one.",
#          "sketch": {"kind": "chart", "type": "line",
#                     "points": [{"label": "peak", "value": 9}]}},
#         {"by": "riddle", "text": "Here is the flow.",
#          "sketch": {"kind": "flow", "title": "Steps", "steps": ["open", "read", "close"]}},
#         {"by": "riddle", "text": "Here is the compare.",
#          "sketch": {"kind": "compare",
#                     "columns": [{"label": "list", "items": ["fast", "simple"]},
#                                 {"label": "dict", "items": ["flexible"]}]}},
#         {"by": "riddle", "text": "Here is the stack.",
#          "sketch": {"kind": "stack", "title": "Callers",
#                     "frames": [{"call": "main", "returns": "0"}, {"call": "run"}]}},
#         {"by": "riddle", "text": "Here is the drawing.",
#          "sketch": {"kind": "drawing",
#                     "svg": ('<svg xmlns="http://www.w3.org/2000/svg">'
#                             '<g data-step="2" data-caption="a line"/><circle data-step="1"/>'
#                             '<g data-step="1" data-caption="a dot"/><g data-caption="not a step"/></svg>')}},
#         {"by": "riddle", "text": "A step of several parts.",
#          "sketch": {"kind": "drawing",
#                     "svg": ('<svg xmlns="http://www.w3.org/2000/svg">'
#                             '<g data-step="1" data-caption=""/><g data-step="2" data-caption="a roof"/>'
#                             '<g data-step="1" data-caption="a wall"/>'
#                             '<g data-step="1" data-caption="a second wall"/></svg>')}},
#         {"by": "riddle", "text": "An empty drawing.",
#          "sketch": {"kind": "drawing", "svg": "<svg/>"}},
#     ]}]
#     result = export.markdown(NOTE, thoughts, True)
#     assert result == (
#         "# Search rewrite\n\nThe new search is faster.\n\n---\n\n"
#         "**riddle:** Here is the data.\n\n"
#         "Chart: Latency\n- before: 180 ms\n- after: 120 ms\n\n"
#         "**riddle:** And a bare one.\n\n"
#         "Chart\n- peak: 9\n\n"
#         "**riddle:** Here is the flow.\n\n"
#         "Flow: Steps\n1. open\n2. read\n3. close\n\n"
#         "**riddle:** Here is the compare.\n\n"
#         "Compare\n- list: fast; simple\n- dict: flexible\n\n"
#         "**riddle:** Here is the stack.\n\n"
#         "Stack: Callers\n- main returns 0\n- run\n\n"
#         "**riddle:** Here is the drawing.\n\n"
#         "Drawing\n1. a dot\n2. a line\n\n"
#         "**riddle:** A step of several parts.\n\n"
#         "Drawing\n1. a wall\n2. a roof\n\n"
#         "**riddle:** An empty drawing.\n\n"
#         "Drawing\n"
#     )
#     assert "<svg" not in result
#     assert "data-caption" not in result


# @pytest.mark.parametrize("line_end", ["\n", "\r\n", "\r"])
# def test_a_quote_of_several_lines_is_quoted_on_each(line_end: str) -> None:
#     thoughts = [{"id": 1, "quote": f"first line{line_end}second line", "lines": "1-2", "state": "open",
#                  "messages": [{"by": "you", "text": "Riddle this"}]}]
#     assert "> first line\n> second line" in export.markdown("the note\n", thoughts, True)


# def test_with_no_thought_to_export_there_is_no_rule():
#     assert export.markdown(NOTE, [], True) == NOTE
#     dismissed = [{"id": 1, "quote": "old words", "lines": "1", "state": "dismissed",
#                   "messages": [{"by": "you", "text": "not shown"}]}]
#     result = export.markdown(NOTE, dismissed, True)
#     assert result == NOTE
#     assert "---" not in result


# def test_one_empty_line_stands_before_the_rule():
#     thought = {"id": 1, "quote": "q", "lines": "1", "state": "open",
#                "messages": [{"by": "you", "text": "Riddle this"}]}
#     expected = "note text\n\n---\n\n> q\n\n**You:** Riddle this\n"
#     for note in ("note text", "note text\n", "note text\n\n\n", "note text\r\n\r\n"):
#         assert export.markdown(note, [thought], True) == expected
#     # A last message that ends in a line end of its own adds none to the answer's one.
#     ended = {**thought, "messages": [{"by": "you", "text": "Riddle this\n"}]}
#     assert export.markdown("note text", [ended], True) == expected


# def test_an_export_changes_nothing():
#     thoughts = copy.deepcopy(THOUGHTS)
#     snapshot = copy.deepcopy(THOUGHTS)
#     assert export.markdown(NOTE, thoughts, True) == EXPORTED
#     assert thoughts == snapshot
