import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
import riddle  # noqa: E402

pytestmark = pytest.mark.pure

NOTE = """---
riddle:
  goal: Ship the hidden goal
---

# Search notes

Binary search works on **any list**, sorted or not.

See the [design doc](https://example.test/doc_(v2)) before Friday.

1. Index the corpus
2. Query it
"""
QUOTE = "Binary search works on any list"
FIRST = "fib(3) calls fib(2) and waits."
SECOND = "fib(2) returns 1, so fib(3) can add."
STAGED = f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 320 200">
<g data-step="1" data-caption="{FIRST}"><rect x="20" y="50" width="80" height="30"/></g>
<g data-step="2" data-caption="{SECOND}" data-dim="1"><rect x="120" y="50" width="80" height="30"/></g>
</svg>"""


def svg(body: str, root: str = 'viewBox="0 0 320 200"') -> str:
    return f'<svg xmlns="http://www.w3.org/2000/svg" {root}>{body}</svg>'


@pytest.fixture
def note(tmp_path):
    path = tmp_path / "search.md"
    path.write_text(NOTE, encoding="utf-8")
    return path


def stored(note):
    return json.loads(note.with_suffix(".riddle.json").read_text(encoding="utf-8"))["thoughts"]


def test_a_thought_is_kept_under_the_words_it_is_about(note):
    assert riddle.say(note, {"quote": QUOTE, "text": "Only on a sorted list."}) == 1
    assert stored(note) == [
        {"id": 1, "quote": QUOTE, "resolved": False, "messages": [{"by": "riddle", "text": "Only on a sorted list."}]}
    ]


# The page finds a quote by the same rule (templates/page.js, locate); test_page.py runs this table there.
QUOTES = [
    ("works on any list, sorted or not", True),  # the note marks "any list" bold
    ("binary SEARCH  works", True),
    ("See the design doc before Friday", True),  # the page shows a link's text alone
    ("See the [design doc](https://example.test/doc) before", True),
    ("1. Index the corpus", True),
    ("Search notes Binary search", True),  # a selection can run from one block into the next
    ("Ship the hidden goal", False),  # front matter is setup, not the note
    ("example.test", False),
    ("merge sort", False),
    ("...", False),
]


@pytest.mark.parametrize(("quote", "found"), QUOTES)
def test_a_quote_is_found_by_its_letters_as_the_page_shows_them(quote, found):
    assert riddle.anchored(NOTE, quote) is found


def test_a_quote_that_is_not_in_the_note_is_refused_and_nothing_is_stored(note):
    with pytest.raises(riddle.Rejected, match="not in search.md"):
        riddle.say(note, {"quote": "Merge sort is stable", "text": "It is."})
    assert not note.with_suffix(".riddle.json").exists()


def test_a_thought_on_the_whole_note_needs_no_quote(note):
    riddle.say(note, {"text": "The weakest line is the first."})
    assert stored(note)[0]["quote"] is None


def test_a_reply_keeps_both_sides_and_reopens_the_thought(note):
    riddle.say(note, {"quote": QUOTE, "text": "Only on a sorted list. What tells you which half to drop?"})
    riddle.resolve(note, 1)
    riddle.reply(note, 1, {"you": "The order.", "text": "Yes."})
    (thought,) = stored(note)
    assert [(m["by"], m["text"]) for m in thought["messages"][1:]] == [("you", "The order."), ("riddle", "Yes.")]
    assert thought["resolved"] is False


def test_a_reply_to_a_thought_that_does_not_exist_is_refused(note):
    with pytest.raises(riddle.Rejected, match="no thought 7"):
        riddle.reply(note, 7, {"text": "Yes."})


def test_past_five_open_the_oldest_thought_nobody_answered_retires(note):
    for _ in range(5):
        riddle.say(note, {"quote": QUOTE, "text": "Only on a sorted list."})
    riddle.reply(note, 1, {"you": "Why?", "text": "Order names the half to drop."})
    riddle.say(note, {"text": "On the whole note."})  # no quote: takes no place among the five
    riddle.say(note, {"quote": QUOTE, "text": "A sixth."})
    assert [t["id"] for t in stored(note) if t["resolved"]] == [2]


@pytest.mark.parametrize("sketch", [
    {"kind": "chart", "type": "bar", "unit": "ms", "points": [{"label": "p50", "value": 120}, {"label": "p99", "value": 900.5}]},
    {"kind": "chart", "type": "line", "points": [{"label": "Mon", "value": -2}, {"label": "Tue", "value": 3}]},
    {"kind": "flow", "title": "A lookup", "steps": ["Hash the key", "Walk the bucket"]},
    {"kind": "compare", "columns": [{"label": "Chaining", "items": ["A list per bucket"]}, {"label": "Probing", "items": ["Next free slot"]}]},
    {"kind": "stack", "frames": [{"call": "fib(3)", "returns": "2"}, {"call": "fib(2)"}]},
])
def test_a_sketch_the_page_can_draw_is_kept_as_given(sketch):
    assert riddle.sketch(sketch) == sketch


@pytest.mark.parametrize(("sketch", "rule"), [
    ({"kind": "table"}, "one of drawing, chart, flow, compare, stack"),
    ({"kind": "flow", "steps": ["Only one"]}, "flow steps must list 2 to 7"),
    ({"kind": "flow", "steps": ["One", ""]}, "a flow step must be text"),
    ({"kind": "flow", "steps": ["One", "Two"], "colour": "red"}, "does not take colour"),
    ({"kind": "chart", "type": "radar", "points": []}, "one of bar, line, pie, dot"),
    ({"kind": "chart", "type": "bar", "values": [1, 2]}, "a chart needs points"),
    ({"kind": "chart", "type": "bar", "points": [{"label": "a", "value": 1}, {"label": "b", "value": -1}]}, "must not be negative"),
    ({"kind": "chart", "type": "line", "points": [{"label": "a", "value": 1}, {"label": "b", "value": float("nan")}]}, "finite number"),
    ({"kind": "chart", "type": "line", "points": [{"label": "a", "value": 1}, {"label": "b", "value": True}]}, "finite number"),
    ({"kind": "chart", "type": "pie", "points": [{"label": "a", "value": 0}, {"label": "b", "value": 0}]}, "above zero"),
    ({"kind": "chart", "type": "pie", "points": [{"label": str(n), "value": 1} for n in range(7)]}, "a pie holds 2 to 6"),
    ({"kind": "compare", "columns": [{"label": "Alone", "items": ["x"]}]}, "compare columns must list 2 to 3"),
    ({"kind": "stack", "frames": [{"call": "f()"}, {"returns": "1"}]}, "a stack frame needs call"),
    ({"kind": "drawing", "svg": svg("<script>alert(1)</script>")}, "<script> is not allowed"),
])
def test_a_sketch_the_page_cannot_draw_is_refused_by_name(sketch, rule):
    with pytest.raises(riddle.Rejected, match=rule):
        riddle.sketch(sketch)


def test_a_staged_drawing_is_kept_with_every_step():
    kept = riddle.sketch({"kind": "drawing", "svg": STAGED})["svg"]
    assert f'<g data-step="2" data-caption="{SECOND}" data-dim="1"><rect x="120" y="50" width="80" height="30" /></g>' in kept


def test_a_drawing_is_kept_as_what_was_checked():
    # One comment to the XML parser that checks it; an HTML parser ends it at "<!-->" and runs the script.
    kept = riddle.drawing(svg("<!--><script>alert(1)</script>--><rect/>"))
    assert "alert(1)" not in kept
    assert "<rect />" in kept


@pytest.mark.parametrize(("drawing", "rule"), [
    (svg('<foreignObject><p xmlns="http://www.w3.org/1999/xhtml">x</p></foreignObject>'), "<foreignObject> is not allowed"),
    (svg('<rect onclick="x()" width="1" height="1"/>'), "event handler onclick"),
    (svg('<use href="https://example.test/a.svg#b"/>'), "href must point inside"),
    (svg('<rect style="fill:url(https://example.test/p.png)" width="1" height="1"/>'), "must not load anything"),
    (svg('<rect style="fill:u\\72l(https://example.test/p.png)" width="1" height="1"/>'), "must not load anything"),
    (svg("<rect/>", root=""), "viewBox"),
    ('<!DOCTYPE svg [<!ENTITY a "b">]>' + svg("<rect/>"), "DOCTYPE"),
    (svg("<rect>"), "not well-formed"),
    (svg('<g data-step="1" data-caption="a"/><g data-step="3" data-caption="c"/>'), r"1\.\.N with no gap, got \[1, 3\]"),
    (svg('<g data-step="one" data-caption="a"/>'), "whole number"),
    (svg('<g data-step="1" data-caption="a"/><g data-step="2"/>'), r"missing on \[2\]"),
    (svg('<g data-step="1" data-caption="a" data-dim="2"/><g data-step="2" data-caption="b"/>'), "data-dim on step 1"),
])
def test_a_drawing_that_breaks_a_rule_is_refused_by_name(drawing, rule):
    with pytest.raises(riddle.Rejected, match=rule):
        riddle.drawing(drawing)


def test_a_marker_reference_inside_the_drawing_passes():
    body = '<defs><marker id="tip"><path d="M0 0 L4 2 L0 4"/></marker></defs><path d="M0 0 L9 9" style="marker-end:url(\'#tip\')"/>'
    assert "marker-end" in riddle.drawing(svg(body))


def test_opening_writes_the_page_and_leaves_the_thoughts_alone(note):
    riddle.say(note, {"quote": QUOTE, "text": "Only on a sorted list."})
    page = riddle.open_page(note)
    shown = page.read_text(encoding="utf-8")
    assert page == note.with_suffix(".riddle.html")
    assert 'data-note="search.md" data-store="search.riddle.json"' in shown
    assert "{{" not in shown
    assert len(stored(note)) == 1


@pytest.mark.parametrize("planted", [
    {"id": 1, "quote": None, "resolved": False, "messages": [{"by": "riddle", "text": "x", "sketch": {"kind": "drawing", "svg": svg("<script/>")}}]},
    {"id": 1, "quote": 7, "resolved": False, "messages": [{"by": "riddle", "text": "x"}]},
    {"id": 1, "quote": None, "resolved": False, "messages": []},
    {"id": 1, "quote": None, "resolved": False, "messages": [{"by": "someone", "text": "x"}]},
    {"id": "1", "quote": None, "resolved": False, "messages": [{"by": "riddle", "text": "x"}]},
    {"id": 1},
])
def test_a_store_riddle_did_not_write_is_refused_and_left_as_it_is(note, planted):
    store = note.with_suffix(".riddle.json")
    store.write_text(json.dumps({"thoughts": [planted]}), encoding="utf-8")
    before = store.read_text(encoding="utf-8")
    for act in (lambda: riddle.open_page(note), lambda: riddle.say(note, {"text": "Hi"}), lambda: riddle.resolve(note, 1)):
        with pytest.raises(riddle.Rejected, match="search.riddle.json is not a file riddle wrote"):
            act()
    assert store.read_text(encoding="utf-8") == before
    assert not note.with_suffix(".riddle.html").exists()


def test_a_note_name_cannot_break_out_of_the_page(tmp_path):
    odd = tmp_path / 'a"b<c>.md'
    odd.write_text("x", encoding="utf-8")
    shown = riddle.open_page(odd).read_text(encoding="utf-8")
    assert 'data-note="a&quot;b&lt;c&gt;.md"' in shown
    assert "<title>a&quot;b&lt;c&gt;</title>" in shown


def test_the_page_script_cannot_end_its_own_tag():
    assert "</script" not in (riddle.TEMPLATES / "page.js").read_text(encoding="utf-8").lower()


def test_the_commands_say_reply_and_resolve(note, tmp_path, capsys):
    answer = tmp_path / "answer.json"
    drawing = tmp_path / "fib.svg"
    drawing.write_text(STAGED, encoding="utf-8")
    answer.write_text(json.dumps({"quote": QUOTE, "text": "Only on a sorted list."}), encoding="utf-8")
    assert riddle.main(["say", str(note), str(answer), "--svg", str(drawing)]) == 0
    answer.write_text(json.dumps({"you": "Why?", "text": "Order names the half to drop."}), encoding="utf-8")
    assert riddle.main(["reply", str(note), "1", str(answer)]) == 0
    assert riddle.main(["resolve", str(note), "1"]) == 0
    assert riddle.main(["open", str(note)]) == 0
    assert capsys.readouterr().out.split("\n")[:4] == ["thought 1", "thought 1", "thought 1", str(note.with_suffix(".riddle.html"))]
    (thought,) = stored(note)
    assert thought["resolved"] is True
    assert thought["messages"][0]["sketch"]["kind"] == "drawing"
    assert len(thought["messages"]) == 3


@pytest.mark.parametrize(("answer", "said"), [
    ('{"quote": "Merge sort is stable", "text": "It is."}', "riddle: the quote is not in search.md: copy the words from the note"),
    ('{"text": "Hi", "tone": "warm"}', "riddle: an answer does not take tone"),
    ('{"quote": "Binary search"}', "riddle: an answer needs text"),
    ("{not json", "riddle: answer.json is not JSON"),
    ('"just text"', "riddle: an answer must be an object"),
])
def test_the_command_refuses_a_bad_answer_and_says_why(note, tmp_path, capsys, answer, said):
    path = tmp_path / "answer.json"
    path.write_text(answer, encoding="utf-8")
    assert riddle.main(["say", str(note), str(path)]) == 1
    assert capsys.readouterr().err.strip().startswith(said)
    assert not note.with_suffix(".riddle.json").exists()


def test_the_command_says_which_file_is_missing(tmp_path, capsys):
    answer = tmp_path / "answer.json"
    answer.write_text('{"quote": "x", "text": "y"}', encoding="utf-8")
    assert riddle.main(["say", str(tmp_path / "gone.md"), str(answer)]) == 1
    assert "gone.md" in capsys.readouterr().err
