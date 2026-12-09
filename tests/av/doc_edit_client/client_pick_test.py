"""`blockOf` says which element of a click's chain opens, and `caretAt` where its caret goes. Chains
are `{tag, sourcepos}` objects from the clicked element up to the doc's root, the root left out:
here as literals, and read out of a real cmark-gfm render with the standard library's HTML parser."""

import shutil
from html.parser import HTMLParser

import pytest
from avlib import render

PICK = """
const { blockOf, caretAt, cellRange } = await load("lib/pick.js");
return given.map(([name, arg]) =>
  name === "caret" ? caretAt(...arg) : name === "cell" ? cellRange(...arg) : blockOf(arg));
"""


def test_the_caret_goes_to_the_clicked_word_only_when_it_stands_once_in_the_lines(run_node):
    caret = run_node(
        PICK,
        [
            ["caret", ["world", "hello world today"]],
            ["caret", ["b", "a\nb\nc"]],
            # Inside another word it still counts where it stands.
            ["caret", ["flow", "overflow"]],
            # Twice, not at all and empty all go to the start.
            ["caret", ["two", "one two two"]],
            ["caret", ["gone", "a b c"]],
            ["caret", ["", "a b c"]],
            ["caret", ["line", "line\nline"]],
        ],
    )
    assert caret == [6, 2, 4, 0, 0, 0, 0]


def test_a_cell_names_its_words_between_the_padding_and_in_utf16_units(run_node):
    # The columns count UTF-8 bytes; the offsets count the row's own units, as the field does.
    ranges = run_node(
        PICK,
        [
            ["cell", ["| one | two |", {"first": 2, "last": 6}]],
            ["cell", ["| éé | b |", {"first": 2, "last": 7}]],
            ["cell", ["|   | b |", {"first": 2, "last": 4}]],
            # A row that changed under the cell: the columns are read as far as it goes.
            ["cell", ["ab", {"first": 2, "last": 9}]],
        ],
    )
    assert ranges == [
        {"start": 2, "end": 5},
        {"start": 2, "end": 4},
        {"start": 4, "end": 4},
        {"start": 1, "end": 2},
    ]


def test_the_block_of_a_click_is_the_innermost_with_source_lines_and_a_table_cell_alone(run_node):
    def element(tag, sourcepos=None):
        return {"tag": tag, "sourcepos": sourcepos}

    cases = [
        # Inline text of a paragraph: the paragraph opens.
        ([element("em"), element("p", "3:1-3:10")], {"index": 1, "lines": "3"}),
        # A setext heading's place ends at column 0, so its last line is the line before.
        ([element("h2", "7:1-9:0")], {"index": 0, "lines": "7-8"}),
        # A click inside the deepest item of a tight list opens that item alone.
        (
            [
                element("li", "14:5-15:0"),
                element("ul", "14:5-15:0"),
                element("li", "13:3-15:0"),
                element("ul", "13:3-15:0"),
                element("li", "12:1-15:0"),
                element("ul", "12:1-15:0"),
            ],
            {"index": 0, "lines": "14"},
        ),
        # A code block opens with its fences.
        ([element("code"), element("pre", "16:1-20:4")], {"index": 1, "lines": "16-20"}),
        # A block quote's paragraph opens, not the quote.
        (
            [element("p", "28:3-29:13"), element("blockquote", "28:1-29:13")],
            {"index": 0, "lines": "28-29"},
        ),
        # Front matter renders as a fenced block that keeps its lines.
        ([element("pre", "1:1-3:3")], {"index": 0, "lines": "1-3"}),
        ([element("hr", "31:1-32:0")], {"index": 0, "lines": "31"}),
        # A footnote's paragraph has lines; its list item has none.
        (
            [element("p", "35:10-36:19"), element("li"), element("ol"), element("section")],
            {"index": 0, "lines": "35-36"},
        ),
        # A click inside a table opens the cell alone; a row opens the table.
        (
            [
                element("td", "40:2-40:7"),
                element("tr", "40:1-40:17"),
                element("tbody"),
                element("table", "38:1-40:17"),
            ],
            {"index": 0, "lines": "40", "cell": {"first": 2, "last": 7}},
        ),
        ([element("tr", "40:1-40:17"), element("tbody"), element("table", "38:1-40:17")], {"index": 2, "lines": "38-40"}),
        # A task-list box has no lines; its item does.
        (
            [element("input"), element("li", "42:1-42:12"), element("ul", "42:1-44:0")],
            {"index": 1, "lines": "42"},
        ),
        # An image opens its paragraph.
        ([element("img"), element("p", "45:1-45:20")], {"index": 1, "lines": "45"}),
        # A link opens the block that holds it.
        (
            [element("a"), element("sup"), element("p", "33:1-33:35")],
            {"index": 2, "lines": "33"},
        ),
        # A table without lines leaves the cell's lines to open.
        ([element("td", "40:2-40:7"), element("table")], {"index": 0, "lines": "40", "cell": {"first": 2, "last": 7}}),
        # No source lines anywhere opens nothing.
        ([element("em"), element("div")], None),
        ([element("p", "not-a-sourcepos")], None),
        ([], None),
    ]
    blocks = run_node(PICK, [["block", chain] for chain, _ in cases])
    assert blocks == [answer for _, answer in cases]



# The element tree of a rendered doc: each element's tag, data-sourcepos, other attributes and the
# chain from it to the fragment's top (the doc's root is left out, as a page's chain leaves it out).
class Doc(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.stack = []
        self.elements = []

    def _record(self, tag, attrs):
        attrs = dict(attrs)
        element = {"tag": tag, "sourcepos": attrs.pop("data-sourcepos", None), "attrs": attrs}
        chain = [{"tag": el["tag"], "sourcepos": el["sourcepos"]} for el in [element, *reversed(self.stack)]]
        self.elements.append({"element": element, "chain": chain})
        return element

    def handle_starttag(self, tag, attrs):
        self.stack.append(self._record(tag, attrs))

    def handle_startendtag(self, tag, attrs):
        self._record(tag, attrs)

    def handle_endtag(self, tag):
        for i in range(len(self.stack) - 1, -1, -1):
            if self.stack[i]["tag"] == tag:
                del self.stack[i]
                return


def rendered(tmp_path, text):
    doc = tmp_path / "doc.md"
    doc.write_text(text)
    parser = Doc()
    parser.feed(render.render_markdown(doc))
    return parser.elements


def opened(run_node, elements):
    """blockOf's answer for every element's chain, in the same order."""
    return run_node(PICK, [["block", e["chain"]] for e in elements])


DOC = """\
---
tags: [a]
---

# ATX heading

Setext heading
--------------

A paragraph of words.

- outer item
  - nested item
    - deepest item

````markdown
```
inner fence
```
````

- item with fence

  ```
  fenced in list
  ```

> A paragraph inside a quote.
> More of it.

---

A paragraph with a footnote.[^note]

[^note]: The footnote's paragraph
    continued here.

| Head | Second |
|------|--------|
| cell | cell2  |

- [ ] a task
- [x] a done task

![alt text](pic.png)

<div class="raw">raw html</div>

[ref]: https://example.com "title"

A link to [ref].
"""


def test_each_kind_of_block_names_the_lines_of_the_file_it_is_written_on(run_node, tmp_path):
    if not shutil.which("cmark-gfm"):
        pytest.skip("missing: cmark-gfm")
    elements = rendered(tmp_path, DOC)
    answers = opened(run_node, elements)

    def at(tag, sourcepos=None, **attrs):
        """blockOf's answer for the one element with this tag, sourcepos and other attributes.
        An attribute given as None requires the element not to carry it."""
        matches = [
            answer
            for e, answer in zip(elements, answers, strict=True)
            if e["element"]["tag"] == tag
            and (sourcepos is None or e["element"]["sourcepos"] == sourcepos)
            and all(e["element"]["attrs"].get(name) == value for name, value in attrs.items())
        ]
        assert len(matches) == 1, (tag, sourcepos, attrs)
        return matches[0]

    # Front matter keeps its lines, and an inline element inside it opens the block.
    assert at("pre", "1:1-3:3") == {"index": 0, "lines": "1-3"}
    assert at("code", None, **{"class": "language-yaml"}) == {"index": 1, "lines": "1-3"}
    assert at("h1") == {"index": 0, "lines": "5"}
    # A setext heading's place ends at column 0: its last line is the line before.
    assert at("h2") == {"index": 0, "lines": "7-8"}
    assert at("p", "10:1-10:21") == {"index": 0, "lines": "10"}
    # A list item opens with its nested items; a click in the deepest item opens it alone.
    # A place ending at column 0 ends with the line before, so "12:1-15:0" names lines 12-14.
    assert at("li", "12:1-15:0") == {"index": 0, "lines": "12-14"}
    assert at("li", "14:5-15:0") == {"index": 0, "lines": "14"}
    # A fence of four backticks holding three opens with its fences.
    assert at("pre", "16:1-20:4") == {"index": 0, "lines": "16-20"}
    # A loose item's own text is a paragraph with lines of its own; its fence opens alone.
    assert at("p", "22:3-22:17") == {"index": 0, "lines": "22"}
    assert at("pre", "24:3-26:5") == {"index": 0, "lines": "24-26"}
    # A block quote's paragraph opens.
    assert at("p", "28:3-29:13") == {"index": 0, "lines": "28-29"}
    assert at("hr") == {"index": 0, "lines": "31"}
    assert at("p", "33:1-33:35") == {"index": 0, "lines": "33"}
    # The footnote's paragraph opens; its list item carries no lines.
    assert at("p", "35:10-36:19") == {"index": 0, "lines": "35-36"}
    assert at("li", id="fn-note") is None  # the footnote's list item carries no lines
    # A cell opens alone, with the columns of its words; a row names the whole table.
    assert at("td", "40:2-40:7") == {"index": 0, "lines": "40", "cell": {"first": 2, "last": 7}}
    assert at("th", "38:2-38:7") == {"index": 0, "lines": "38", "cell": {"first": 2, "last": 7}}
    assert at("tr", "40:1-40:17") == {"index": 2, "lines": "38-40"}
    # A task-list box opens its item.
    assert at("input", checked=None) == {"index": 1, "lines": "42"}
    assert at("input", checked="") == {"index": 1, "lines": "43"}
    # An image opens its paragraph, a link the block that holds it.
    assert at("img") == {"index": 1, "lines": "45"}
    assert at("a", href="https://example.com") == {"index": 1, "lines": "51"}
    assert at("a", href="#fn-note") == {"index": 2, "lines": "33"}
    assert at("a", **{"class": "footnote-backref"}) == {"index": 1, "lines": "35-36"}

    # Raw HTML and a link definition render no block: nothing stands on their lines.
    def covers(element, line):
        place = element["sourcepos"] or ""
        start = int(place.split(":")[0])
        endline, endcol = (int(n) for n in place.split("-")[1].split(":"))
        return start <= line <= endline - (endcol == 0)

    assert not any(e["element"]["sourcepos"] and covers(e["element"], line) for e in elements for line in (47, 49))
    assert not any(e["element"]["tag"] == "div" for e in elements)



def utf16(text, start, end):
    """The slice of `text` that UTF-16 offsets name, as the field counts them."""
    raw = text.encode("utf-16-le")
    return raw[start * 2:end * 2].decode("utf-16-le")


def test_a_multibyte_cell_is_read_from_cmark_columns_to_its_whole_words(run_node, tmp_path):
    if not shutil.which("cmark-gfm"):
        pytest.skip("missing: cmark-gfm")
    row = "| é𝄞 | b |"
    elements = rendered(tmp_path, f"{row}\n| --- | --- |\n| x | y |\n")
    th = next(e for e in elements if e["element"]["tag"] == "th")
    # The columns are cmark's own byte counts; the range is counted back into the row's units.
    [opened] = run_node(PICK, [["block", th["chain"]]])
    [range_] = run_node(PICK, [["cell", [row, opened["cell"]]]])
    assert utf16(row, range_["start"], range_["end"]) == "é𝄞"


def test_front_matter_with_backticks_or_alone_names_lines_to_its_close(run_node, tmp_path):
    if not shutil.which("cmark-gfm"):
        pytest.skip("missing: cmark-gfm")
    # The fence render.py wraps the front matter in is longer than the run of backticks inside it.
    with_backticks = rendered(tmp_path, "---\nx: ```\ny: 1\n---\n\ntail\n")
    alone = rendered(tmp_path, "---\nonly: fm\n---\n")
    # Folded under its disclosure (render.py), which names no lines.
    assert [e["element"]["tag"] for e in alone] == ["details", "summary", "pre", "code"]
    answers = opened(run_node, [*with_backticks, *alone])
    pres = [a for e, a in zip([*with_backticks, *alone], answers, strict=True) if e["element"]["tag"] == "pre"]
    assert pres == [{"index": 0, "lines": "1-4"}, {"index": 0, "lines": "1-3"}]

