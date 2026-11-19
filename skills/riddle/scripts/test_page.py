"""The page's plain functions, run by a real node: a short driver imports the file the page carries,
calls each named function with the arguments the test passes and prints what it returned."""

import json
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

sys.path.insert(0, str(Path(__file__).parent))
from test_riddle import NOTE, QUOTES  # noqa: E402

PAGE = Path(__file__).resolve().parents[1] / "templates/page.js"
NODE = shutil.which("node")
pytestmark = pytest.mark.skipif(not NODE, reason="missing: node")

# `found` is the page's own path to a quote: the note's blocks, each as the text its element shows.
DRIVER = """
import * as page from %s
const shown = (block) => (block.items ?? (block.text == null ? [] : [block.text]))
  .map((text) => (block.type === "code" ? text : page.inline(text).map((span) => span.text).join("")))
const extra = { found: (note, quote) => page.locate(page.blocks(page.setup(note).body).flatMap(shown), quote) !== null }
console.log(JSON.stringify(JSON.parse(process.argv[2]).map(([name, ...args]) => (page[name] ?? extra[name])(...args) ?? null)))
"""


def run(tmp_path: Path, *calls: list[Any]) -> list[Any]:
    driver = tmp_path / "driver.mjs"
    driver.write_text(DRIVER % json.dumps(PAGE.as_uri()), encoding="utf-8")
    done = subprocess.run([str(NODE), str(driver), json.dumps(calls)], capture_output=True, text=True, timeout=30)
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


def test_the_page_finds_the_quotes_the_store_accepts(tmp_path):
    assert run(tmp_path, *(["found", NOTE, quote] for quote, _ in QUOTES)) == [found for _, found in QUOTES]


def test_a_quote_is_placed_by_where_its_letters_start_and_end(tmp_path):
    texts = ["Search notes", "Binary search works on any list, sorted or not.", "See the design doc before Friday."]
    assert run(
        tmp_path,
        ["locate", texts, "works on **any list**"],
        ["locate", texts, "notes Binary search"],
        ["locate", texts, "See the [design doc](https://example.test/doc) before"],
        ["locate", texts, "merge sort"],
        ["locate", texts, "..."],
    ) == [
        [{"leaf": 1, "start": 14, "end": 31}],
        [{"leaf": 0, "start": 7, "end": 12}, {"leaf": 1, "start": 0, "end": 13}],
        [{"leaf": 2, "start": 0, "end": 25}],
        None,
        None,
    ]


def test_a_note_is_read_as_the_blocks_a_writer_types(tmp_path):
    body = "\n".join([
        "# Title", "", "First line", "second line.", "", "Setext", "---", "", "- one", "- two", "  more", "", "1. first", "2) second",
        "", "> quoted", "> again", "", "```python", "x = 1", "# not a heading", "```", "", "***", "<b>typed</b>",
    ])
    assert run(tmp_path, ["blocks", body]) == [[
        {"type": "h", "level": 1, "text": "Title"},
        {"type": "p", "text": "First line second line."},
        {"type": "h", "level": 2, "text": "Setext"},
        {"type": "ul", "items": ["one", "two more"]},
        {"type": "ol", "items": ["first", "second"]},
        {"type": "quote", "text": "quoted again"},
        {"type": "code", "text": "x = 1\n# not a heading"},
        {"type": "hr"},
        {"type": "p", "text": "<b>typed</b>"},
    ]]


def test_front_matter_is_setup_and_gives_the_goal(tmp_path):
    assert run(tmp_path, ["setup", NOTE], ["setup", "No front matter\n---\nhere"]) == [
        {"body": NOTE.split("---\n", 2)[2], "goal": "Ship the hidden goal"},
        {"body": "No front matter\n---\nhere", "goal": ""},
    ]


def test_a_line_shows_its_marks_as_spans_and_links_only_to_the_web(tmp_path):
    line = (
        "Use `x_y` and **bold** or *soft* [doc](https://example.test/a_(b)) [bad](javascript:alert(1))"
        ' ![alt](https://example.test/p.png "title") 2 * 3 * 4'
    )
    assert run(tmp_path, ["inline", line]) == [[
        {"text": "Use "},
        {"text": "x_y", "code": True},
        {"text": " and "},
        {"text": "bold", "bold": True},
        {"text": " or "},
        {"text": "soft", "italic": True},
        {"text": " "},
        {"text": "doc", "href": "https://example.test/a_(b)"},
        {"text": " "},
        {"text": "bad"},
        {"text": " "},
        {"text": "alt"},
        {"text": " 2 * 3 * 4"},
    ]]


@pytest.mark.parametrize(("tag", "attrs", "shown"), [
    ("rect", [["width", "1"], ["style", "fill:var(--wash)"]], True),
    ("svg", [["xmlns", "http://www.w3.org/2000/svg"], ["viewBox", "0 0 320 200"]], True),
    ("g", [["data-caption", "a // b \\ c"]], True),
    ("path", [["style", "marker-end:url('#tip')"]], True),
    ("use", [["href", "#tip"]], True),
    ("script", [], False),
    ("foreignObject", [], False),
    ("rect", [["onclick", "x()"]], False),
    ("use", [["xlink:href", "https://example.test/a.svg#b"]], False),
    ("rect", [["style", "fill:url(https://example.test/p.png)"]], False),
    ("rect", [["style", "fill:u\\72l(https://example.test/p.png)"]], False),
])
def test_a_drawing_shows_only_shapes_that_load_nothing(tmp_path, tag, attrs, shown):
    assert run(tmp_path, ["allowed", tag, attrs]) == [shown]


def test_a_later_step_can_fade_or_remove_an_earlier_one(tmp_path):
    steps = [{"step": 1, "dim": [], "hide": []}, {"step": 2, "dim": [1], "hide": []}, {"step": 3, "dim": [], "hide": [1]}]
    assert run(tmp_path, ["opacities", steps, 1], ["opacities", steps, 2], ["opacities", steps, 3]) == [[1, 0, 0], [0.25, 1, 0], [0, 1, 1]]


def test_chart_numbers_become_places_and_short_labels(tmp_path):
    point = lambda label, value: {"label": label, "value": value}  # noqa: E731
    assert run(
        tmp_path,
        ["amount", 120, "ms"], ["amount", 45.25, "%"], ["amount", 1200000, "$"], ["amount", 3],
        ["tracks", [point("a", 50), point("b", 100)], "bar"],
        ["tracks", [point("a", 10), point("b", 20), point("c", 30)], "dot"],
        ["tracks", [point("a", 7), point("b", 7)], "dot"],
        ["lineOf", [point("a", 0), point("b", 10)], 100, 50, 10],
    ) == [
        "120 ms", "45.3%", "$1.2M", "3",
        [{"label": "a", "value": 50, "at": 0.5}, {"label": "b", "value": 100, "at": 1}],
        [{"label": "a", "value": 10, "at": 0}, {"label": "b", "value": 20, "at": 0.5}, {"label": "c", "value": 30, "at": 1}],
        [{"label": "a", "value": 7, "at": 0.5}, {"label": "b", "value": 7, "at": 0.5}],
        [{"label": "a", "value": 0, "x": 10, "y": 40, "below": True}, {"label": "b", "value": 10, "x": 90, "y": 10, "below": False}],
    ]


def test_a_pie_turns_clockwise_from_the_top(tmp_path):
    halves, whole = run(
        tmp_path,
        ["slicesOf", [{"label": "a", "value": 2}, {"label": "b", "value": 2}], 50],
        ["slicesOf", [{"label": "a", "value": 1}, {"label": "b", "value": 0}], 50],
    )
    assert [(one["share"], one["d"]) for one in halves] == [
        (0.5, "M 0 0 L 0 -50 A 50 50 0 0 1 0 50 Z"),
        (0.5, "M 0 0 L 0 50 A 50 50 0 0 1 0 -50 Z"),
    ]
    assert [one["d"] for one in whole] == ["M 0 -50 A 50 50 0 1 1 0 50 A 50 50 0 1 1 0 -50 Z", ""]


def test_a_call_stack_pushes_each_call_then_returns_from_the_top(tmp_path):
    frames = [{"call": "fib(3)", "returns": "2"}, {"call": "fib(2)"}]
    assert run(tmp_path, *(["stackAt", frames, stage] for stage in (1, 2, 3, 4))) == [
        {"pushed": 1, "returned": 0, "said": "fib(3) is called."},
        {"pushed": 2, "returned": 0, "said": "fib(2) is called, and fib(3) waits."},
        {"pushed": 2, "returned": 1, "said": "fib(2) returns."},
        {"pushed": 2, "returned": 2, "said": "fib(3) returns 2."},
    ]
