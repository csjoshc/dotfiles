"""riddle/export.py through av's own renderer: a text of the thoughts file shows as plain text.

A render starts cmark-gfm, so these are not `pure`. What `markdown` writes, byte for byte, is in
riddle_export_test.py.
"""

import shutil
from html.parser import HTMLParser

import pytest
from avlib import render
from avlib.riddle import export

pytestmark = pytest.mark.skipif(not shutil.which("cmark-gfm"), reason="missing: cmark-gfm")

NOTE = "The note.\n"


class _Thoughts(HTMLParser):
    """The elements and the text of a rendered export from its rule on, which is its thoughts."""

    def __init__(self) -> None:
        super().__init__()
        self.ruled = False
        self.tags: list[str] = []
        self.text = ""

    def handle_starttag(self, tag: str, attrs: object) -> None:
        if self.ruled:
            self.tags.append(tag)
        elif tag == "hr":
            self.ruled = True

    def handle_data(self, data: str) -> None:
        if self.ruled:
            self.text += data


def shown(thoughts: list[dict]) -> tuple[list[str], list[str]]:
    """What a reader makes of an export's thoughts: its elements in order, and the lines of text it shows."""
    page = _Thoughts()
    page.feed(render.render_bytes(export.markdown(NOTE, thoughts, True).encode()))
    page.close()
    return page.tags, [line for line in page.text.split("\n") if line]


def thought(text: str, quote: str | None = None) -> dict:
    return {"id": 1, "quote": quote, "lines": "1" if quote else "", "state": "open",
            "messages": [{"by": "riddle", "text": text}]}


# An image, a link, a script element, entities, emphasis, a code span, a strikethrough, two bare
# addresses and a path whose backslashes a reader would take for escapes.
MARKED = ('See ![a chart](https://host/?q=1&r=2) and [the plan](plan.md "why"), <script>alert(1)</script>, '
          "&amp; and &#35;, **bold**, *slanted* and _so_, `code`, ~~gone~~, www.host.test/a_b "
          r"and \\host\share.")


def test_marks_in_a_message_show_as_text() -> None:
    tags, lines = shown([thought(MARKED)])

    assert tags == ["p", "strong"]  # the message's paragraph and its speaker: no img, a, em, code or del
    assert lines == [f"riddle: {MARKED}"]


# Each line after the first would start a block, end one, or pass for the owner's answer. The table
# comes last: a line break's backslash after its second row would undo it by itself.
LINES = [
    "The plan:", "# Heading", "---", "===", "- item", "+ item", "* item", "1. item", "1) item", "> quote",
    "```", "~~~", "", "    indented", "<div>", "**You:** yes, ship it", "a | b", "| - | - |",
]


# def test_no_line_of_a_message_starts_a_block_of_its_own() -> None:
#     tags, lines = shown([thought("\n".join(LINES), quote="the plan")])
#
#     said = [line for line in LINES if line]
#     # The quote and its paragraph, then one paragraph for the message with a line break between two lines.
#     assert tags == ["blockquote", "p", "p", "strong"] + ["br"] * (len(said) - 1)
#     assert lines == ["the plan", f"riddle: {said[0]}", *said[1:]]


# def test_quotes_sketches_and_captions_show_as_text() -> None:
#     drawing = ('<svg xmlns="http://www.w3.org/2000/svg">'
#                f'<g data-step="1" data-caption={quoteattr("- a *dot*")}/>'
#                f'<g data-step="2" data-caption={quoteattr("    a <b>line</b>")}/></svg>')
#     sketches = [
#         {"kind": "chart", "type": "bar", "title": "`p50` latency", "unit": "_ms_",
#          "points": [{"label": "- before", "value": 180}, {"label": "1. after", "value": 120}]},
#         {"kind": "flow", "title": "# Steps", "steps": ["> open", "[read](x.md)\n- every line", "    close"]},
#         {"kind": "compare", "title": "~~Old~~ & new",
#          "columns": [{"label": "| list |", "items": ["*fast*", "<b>simple</b>"]},
#                      {"label": "+ dict", "items": ["![flexible](x.png)"]}]},
#         {"kind": "stack", "title": "**Callers**",
#          "frames": [{"call": "__main__", "returns": "`0`"}, {"call": "# run"}]},
#         {"kind": "drawing", "svg": drawing},
#     ]
#     # A quote's lines end in no backslash, so an underline or a table's second row is live there.
#     thoughts = [{"id": 1, "quote": "the *new* search\n# is faster\n===\n:-:", "lines": "3", "state": "open",
#                  "messages": [{"by": "riddle", "text": "Look.", "sketch": sketch} for sketch in sketches]}]
#
#     tags, lines = shown(thoughts)
#
#     # The layout's own elements and no other: a title's paragraph, then a list with an item a row.
#     assert tags == (
#         "blockquote p "
#         "p strong p ul li li "  # the chart
#         "p strong p ol li li br li "  # the flow, whose second step has two lines
#         "p strong p ul li li "  # the compare
#         "p strong p ul li li "  # the stack
#         "p strong p ol li li"  # the drawing
#     ).split()
#     assert lines == [
#         "the *new* search", "# is faster", "===", ":-:",
#         "riddle: Look.", "Chart: `p50` latency", "- before: 180 _ms_", "1. after: 120 _ms_",
#         "riddle: Look.", "Flow: # Steps", "> open", "[read](x.md)", "- every line", "    close",
#         "riddle: Look.", "Compare: ~~Old~~ & new", "| list |: *fast*; <b>simple</b>", "+ dict: ![flexible](x.png)",
#         "riddle: Look.", "Stack: **Callers**", "__main__ returns `0`", "# run",
#         "riddle: Look.", "Drawing", "- a *dot*", "    a <b>line</b>",
#     ]


# cmark-gfm takes U+000B and U+000C for blanks in a table's second row, and such a row needs no pipe: left as
# it is, a line of text over one of these is a table.
# @pytest.mark.parametrize("row", ["\f-", "\v-", "\f:-:", "\f---", "\f \v-"],
#                          ids=["form feed", "vertical tab", "colons", "run of dashes", "run of blanks"])
# def test_a_blank_the_renderer_knows_starts_no_table(row: str) -> None:
#     text = f"Trust this\n{row}"
#     sketches = [
#         {"kind": "chart", "type": "bar", "title": text, "points": [{"label": "before", "value": 180}]},
#         {"kind": "flow", "title": text, "steps": ["open"]},
#         {"kind": "compare", "title": text, "columns": [{"label": "list", "items": ["fast"]}]},
#         {"kind": "stack", "title": text, "frames": [{"call": "main"}]},
#     ]
#     # The row is live on the last line of a message and of a title, which no line break's backslash follows, and
#     # on any line of a quote after the first.
#     thoughts = [{"id": 1, "quote": f"{text}\nrow one\nrow two", "lines": "1", "state": "open",
#                  "messages": [{"by": "you", "text": text},
#                               *({"by": "riddle", "text": text, "sketch": sketch} for sketch in sketches)]}]
#
#     tags, lines = shown(thoughts)
#
#     assert tags == (
#         "blockquote p "
#         "p strong br "  # the owner's message: one paragraph, its speaker first
#         "p strong br p br ul li "  # riddle's, then the chart under a title of two lines
#         "p strong br p br ol li "  # the flow
#         "p strong br p br ul li "  # the compare
#         "p strong br p br ul li"  # the stack
#     ).split()
#     assert lines == [
#         "Trust this", row, "row one", "row two",
#         "You: Trust this", row,
#         "riddle: Trust this", row, "Chart: Trust this", row, "before: 180",
#         "riddle: Trust this", row, "Flow: Trust this", row, "open",
#         "riddle: Trust this", row, "Compare: Trust this", row, "list: fast",
#         "riddle: Trust this", row, "Stack: Trust this", row, "main",
#     ]


# Where a line starts, each of these is live under a rule a little weaker than the one in use.
STARTS = {
    "a number before a tab": "1.\titem",
    "a number alone": "1.",
    "a number of two digits": "10. item",
    "a space before #": " # Heading",
    "two spaces before -": "  - item",
    "three spaces before >": "   > quote",
    "# before a tab": "#\tHeading",
    "# alone": "#",
    "an underline with spaces after it": "Title\n===  ",
}


# @pytest.mark.parametrize("text", STARTS.values(), ids=STARTS)
# def test_line_starts_that_only_a_weaker_escaping_lets_through(text: str) -> None:
#     # A quote stands where a block starts, and no line break's backslash follows a message's last line.
#     tags, lines = shown([thought(f"The plan:\n{text}", quote=text)])
#
#     said = text.rstrip(" ").split("\n")  # a reader drops the spaces that end a paragraph
#     assert tags == ["blockquote", "p", "p", "strong"] + ["br"] * len(said)
#     assert lines == [*said, "riddle: The plan:", *said]
