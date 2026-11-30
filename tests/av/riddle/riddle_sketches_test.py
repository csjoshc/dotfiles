"""riddle/sketches.py: a chart, a flow, a compare and a stack as checked data the page
draws. Pure."""

import copy
import math

import pytest
from avlib.riddle import checks, sketches

pytestmark = pytest.mark.pure


@pytest.mark.parametrize("sketch", [
    {"kind": "chart", "type": "bar", "unit": "ms", "title": "p50 in the beta",
     "points": [{"label": "before", "value": 180}, {"label": "after", "value": 120}]},
    {"kind": "chart", "type": "line",
     "points": [{"label": "Mon", "value": -2}, {"label": "Tue", "value": 3}]},
    {"kind": "chart", "type": "pie",
     "points": [{"label": "hit", "value": 3}, {"label": "miss", "value": 1}]},
    {"kind": "chart", "type": "dot",
     "points": [{"label": "a", "value": 1.5}, {"label": "b", "value": 2.5}]},
    {"kind": "flow", "title": "A two-word query",
     "steps": ["Look up each word's list", "Keep what is in both lists"]},
    {"kind": "compare",
     "columns": [{"label": "Per query", "items": ["One entry serves every user"]},
                 {"label": "Per user", "items": ["Ranking stays personal"]}]},
    {"kind": "stack",
     "frames": [{"call": "fib(3)", "returns": "2"}, {"call": "fib(2)", "returns": "1"}]},
])
def test_a_sketch_the_page_can_draw_is_kept_as_given(sketch):
    assert sketches.check(sketch) is sketch


@pytest.mark.parametrize(("sketch", "rule"), [
    ({"kind": "map"}, "a sketch's kind must be one of chart, flow, compare, stack"),
    ({"kind": "drawing"}, "a sketch's kind must be one of chart, flow, compare, stack"),
    ("not an object", "a sketch's kind must be one of chart, flow, compare, stack"),
    ({"kind": "chart", "type": "area",
      "points": [{"label": "a", "value": 1}, {"label": "b", "value": 2}]},
     "a chart's type must be one of bar, line, pie, dot"),
    ({"kind": "chart", "type": "bar", "points": [{"label": "a", "value": 1}]},
     "chart points must list 2 to 12"),
    ({"kind": "chart", "type": "bar",
      "points": [{"label": str(n), "value": n} for n in range(13)]},
     "chart points must list 2 to 12"),
    ({"kind": "chart", "type": "bar",
      "points": [{"label": "a", "value": 1}, {"label": "b", "value": -1}]},
     "a bar's values must not be negative"),
    ({"kind": "chart", "type": "pie",
      "points": [{"label": str(n), "value": 1} for n in range(7)]},
     "a pie holds 2 to 6 slices"),
    ({"kind": "chart", "type": "pie",
      "points": [{"label": "a", "value": 0}, {"label": "b", "value": 0}]},
     "a pie's values must add up to above zero"),
    ({"kind": "chart", "type": "line",
      "points": [{"label": "a", "value": 1}, {"label": "b", "value": math.nan}]},
     "a chart value must be a finite number"),
    ({"kind": "chart", "type": "line",
      "points": [{"label": "", "value": 1}, {"label": "b", "value": 2}]},
     "a chart point's label must be text"),
    ({"kind": "flow", "steps": ["Only one"]}, "flow steps must list 2 to 7"),
    ({"kind": "flow", "steps": [str(n) for n in range(8)]}, "flow steps must list 2 to 7"),
    ({"kind": "compare", "columns": [{"label": "Alone", "items": ["x"]}]},
     "compare columns must list 2 to 3"),
    ({"kind": "compare",
      "columns": [{"label": str(n), "items": ["x"]} for n in range(4)]},
     "compare columns must list 2 to 3"),
    ({"kind": "compare",
      "columns": [{"label": "a", "items": []}, {"label": "b", "items": ["x"]}]},
     "a compare column's items must list 1 to 6"),
    ({"kind": "compare",
      "columns": [{"label": "a", "items": [str(n) for n in range(7)]},
                  {"label": "b", "items": ["x"]}]},
     "a compare column's items must list 1 to 6"),
    ({"kind": "stack", "frames": [{"call": "f()"}]}, "stack frames must list 2 to 7"),
    ({"kind": "stack", "frames": [{"call": f"f{n}()"} for n in range(8)]},
     "stack frames must list 2 to 7"),
    ({"kind": "flow", "steps": ["One", "Two"], "colour": "red"},
     "a flow does not take colour"),
])
def test_a_sketch_the_page_cannot_draw_is_refused_by_name(sketch, rule):
    with pytest.raises(checks.Refused, match=rule):
        sketches.check(sketch)


@pytest.mark.parametrize("sketch", [
    {"kind": "chart", "type": "bar",
     "points": [{"label": "a", "value": 1}, {"label": "b", "value": 2}]},
    {"kind": "flow", "steps": ["One", "Two"]},
    {"kind": "compare",
     "columns": [{"label": "a", "items": ["x"]}, {"label": "b", "items": ["y"]}]},
    {"kind": "stack", "frames": [{"call": "f()"}, {"call": "g()"}]},
])
def test_a_title_must_be_text(sketch):
    sketch["title"] = ""
    with pytest.raises(checks.Refused, match=f"^a {sketch['kind']}'s title must be text$"):
        sketches.check(sketch)


@pytest.mark.parametrize(("what", "sketch"), [
    ("a chart's title", lambda long: {"kind": "chart", "type": "bar", "title": long, "points": [
        {"label": "a", "value": 1}, {"label": "b", "value": 2}]}),
    ("a chart's unit", lambda long: {"kind": "chart", "type": "bar", "unit": long, "points": [
        {"label": "a", "value": 1}, {"label": "b", "value": 2}]}),
    ("a chart point's label", lambda long: {"kind": "chart", "type": "bar", "points": [
        {"label": "a", "value": 1}, {"label": long, "value": 2}]}),
    ("a flow's title", lambda long: {"kind": "flow", "title": long, "steps": ["One", "Two"]}),
    ("a flow step", lambda long: {"kind": "flow", "steps": ["One", long]}),
    ("a compare's title", lambda long: {"kind": "compare", "title": long, "columns": [
        {"label": "a", "items": ["x"]}, {"label": "b", "items": ["y"]}]}),
    ("a compare column's label", lambda long: {"kind": "compare", "columns": [
        {"label": "a", "items": ["x"]}, {"label": long, "items": ["y"]}]}),
    ("a compare item", lambda long: {"kind": "compare", "columns": [
        {"label": "a", "items": ["x"]}, {"label": "b", "items": ["y", long]}]}),
    ("a stack's title", lambda long: {"kind": "stack", "title": long, "frames": [{"call": "f()"}, {"call": "g()"}]}),
    ("a stack frame's call", lambda long: {"kind": "stack", "frames": [{"call": "f()"}, {"call": long}]}),
    ("what a stack frame returns", lambda long: {"kind": "stack", "frames": [
        {"call": "f()"}, {"call": "g()", "returns": long}]}),
])
def test_each_string_of_a_sketch_has_a_longest_length(what, sketch):
    longest = sketch("x" * 200)
    assert sketches.check(longest) is longest
    with pytest.raises(checks.Refused) as refused:
        sketches.check(sketch("x" * 201))
    assert str(refused.value) == f"{what} holds at most 200 characters"


def test_a_boolean_is_not_a_chart_value():
    sketch = {"kind": "chart", "type": "line",
              "points": [{"label": "a", "value": 1}, {"label": "b", "value": True}]}
    with pytest.raises(checks.Refused, match="^a chart value must be a finite number$"):
        sketches.check(sketch)


def test_a_pie_must_add_up_to_a_finite_number():
    big = 17 * 10**307  # a whole number a float can hold; two of them add up to one it cannot

    def pie(*values):
        return {"kind": "chart", "type": "pie",
                "points": [{"label": str(at), "value": value} for at, value in enumerate(values)]}

    # Whole numbers that add up past a float with a float after them, floats that add up to
    # infinity, and whole numbers alone that add up past a float.
    for values in ((big, big, 0.5), (1e308, 1e308), (big, big)):
        with pytest.raises(checks.Refused) as refused:
            sketches.check(pie(*values))
        assert str(refused.value) == "a pie's values must add up to a finite number"

    kept = pie(1, 1)
    assert sketches.check(kept) is kept


def test_a_check_changes_nothing():
    sketch = {"kind": "chart", "type": "bar", "unit": "ms", "title": "p50",
              "points": [{"label": "before", "value": 180}, {"label": "after", "value": 120}]}
    before = copy.deepcopy(sketch)
    assert sketches.check(sketch) is sketch
    assert sketch == before


@pytest.mark.parametrize(("sketch", "rule"), [
    ({"kind": "flow", "steps": ["One", ""]}, "a flow step must be text"),
    ({"kind": "chart", "type": "bar", "values": [1, 2]}, "a chart needs points"),
    ({"kind": "stack", "frames": [{"call": "f()"}, {"returns": "1"}]}, "a stack frame needs call"),
])
def test_a_part_that_is_missing_or_empty_is_refused(sketch, rule):
    with pytest.raises(checks.Refused) as refused:
        sketches.check(sketch)
    assert str(refused.value) == rule


@pytest.mark.parametrize(("sketch", "rule"), [
    ({"kind": "chart", "type": "line", "points": ["a", {"label": "b", "value": 2}]},
     "a chart point must be an object"),
    ({"kind": "chart", "type": "line",
      "points": [{"label": "a", "value": 1, "colour": "red"}, {"label": "b", "value": 2}]},
     "a chart point does not take colour"),
    ({"kind": "chart", "type": "pie",
      "points": [{"label": "a", "value": 3}, {"label": "b", "value": -1}]},
     "a pie's values must not be negative"),
    ({"kind": "chart", "type": "bar", "unit": "",
      "points": [{"label": "a", "value": 1}, {"label": "b", "value": 2}]},
     "a chart's unit must be text"),
    ({"kind": "chart", "type": "bar", "colour": "red",
      "points": [{"label": "a", "value": 1}, {"label": "b", "value": 2}]},
     "a chart does not take colour"),
    ({"kind": "compare", "colour": "red",
      "columns": [{"label": "a", "items": ["x"]}, {"label": "b", "items": ["y"]}]},
     "a compare does not take colour"),
    ({"kind": "stack", "colour": "red", "frames": [{"call": "f()"}, {"call": "g()"}]},
     "a stack does not take colour"),
    ({"kind": "compare",
      "columns": [{"label": "a", "items": ["x"], "colour": "red"}, {"label": "b", "items": ["y"]}]},
     "a compare column does not take colour"),
    ({"kind": "compare", "columns": [{"items": ["x"]}, {"label": "b", "items": ["y"]}]},
     "a compare column needs label"),
    ({"kind": "compare", "columns": [{"label": "", "items": ["x"]}, {"label": "b", "items": ["y"]}]},
     "a compare column's label must be text"),
    ({"kind": "compare", "columns": [{"label": "a", "items": [1]}, {"label": "b", "items": ["y"]}]},
     "a compare item must be text"),
    ({"kind": "stack", "frames": [{"call": "f()", "line": 3}, {"call": "g()"}]},
     "a stack frame does not take line"),
    ({"kind": "stack", "frames": [{"call": ""}, {"call": "g()"}]},
     "a stack frame's call must be text"),
    ({"kind": "stack", "frames": [{"call": "f()", "returns": ""}, {"call": "g()"}]},
     "what a stack frame returns must be text"),
    # A key each shape needs: without that rule a missing key raises KeyError, which is no refusal.
    ({"kind": "chart", "points": [{"label": "a", "value": 1}, {"label": "b", "value": 2}]},
     "a chart needs type"),
    ({"kind": "chart", "type": "line", "points": [{"value": 1}, {"label": "b", "value": 2}]},
     "a chart point needs label"),
    ({"kind": "chart", "type": "line", "points": [{"label": "a"}, {"label": "b", "value": 2}]},
     "a chart point needs value"),
    ({"kind": "flow", "title": "A lookup"}, "a flow needs steps"),
    ({"kind": "compare", "title": "Two ways"}, "a compare needs columns"),
    ({"kind": "compare", "columns": [{"label": "a"}, {"label": "b", "items": ["y"]}]},
     "a compare column needs items"),
    ({"kind": "stack", "title": "fib"}, "a stack needs frames"),
])
def test_every_rule_refuses_its_case(sketch, rule):
    with pytest.raises(checks.Refused) as refused:
        sketches.check(sketch)
    assert str(refused.value) == rule


def test_a_frame_without_returns_is_kept():
    sketch = {"kind": "stack", "frames": [{"call": "fib(3)", "returns": "2"}, {"call": "fib(2)"}]}
    before = copy.deepcopy(sketch)
    assert sketches.check(sketch) is sketch
    assert sketch == before
