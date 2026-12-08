"""riddle/checks.py: the refusal and the four small checks every module of the package
words its refusals with. Pure."""


import math

import pytest
from avlib.riddle import acts, checks, thoughts

pytestmark = pytest.mark.pure


def test_keys_names_what_is_missing_or_not_taken():
    with pytest.raises(checks.Refused, match="^an answer must be an object$"):
        checks.keys(["text"], "an answer", ("text",))
    with pytest.raises(checks.Refused, match="^an answer needs text$"):
        checks.keys({"size": 2}, "an answer", ("text",), ("size",))
    with pytest.raises(checks.Refused, match="^an answer does not take colour$"):
        checks.keys({"text": "hi", "colour": "red"}, "an answer", ("text",))
    given = {"text": "hi", "size": 2}
    assert checks.keys(given, "an answer", ("text",), ("size",)) is given


def test_text_refuses_what_is_not_text():
    for bad in ("", "  \n\t  ", 12, None):
        with pytest.raises(checks.Refused, match="^a label must be text$"):
            checks.text(bad, "a label")
    assert checks.text("p50 ", "a label") == "p50 "



def test_listed_holds_a_list_to_its_bounds():
    for bad in ("two steps", ["one"], [1, 2, 3, 4]):
        with pytest.raises(checks.Refused, match="^steps must list 2 to 3$"):
            checks.listed(bad, "steps", 2, 3)
    assert checks.listed([1, 2], "steps", 2, 3) == [1, 2]



def test_number_takes_only_finite_numbers():
    for bad in (True, "3", math.nan, math.inf):
        with pytest.raises(checks.Refused, match="^a value must be a finite number$"):
            checks.number(bad, "a value")
    assert checks.number(3, "a value") == 3
    assert checks.number(2.5, "a value") == 2.5



def test_a_whole_number_past_a_floats_range_is_refused():
    for bad in (10**400, -(10**400)):
        with pytest.raises(checks.Refused, match="^a value must be a finite number$"):
            checks.number(bad, "a value")
    assert checks.number(10**300, "a value") == 10**300



def test_a_refusal_is_its_sentence():
    with pytest.raises(ValueError) as refusal:
        checks.text("", "a label")
    assert isinstance(refusal.value, checks.Refused)
    assert str(refusal.value) == "a label must be text"



def test_a_refusal_has_a_kind_and_invalid_is_the_default():
    with pytest.raises(ValueError) as raised:
        raise checks.Refused("report.md is not there")
    assert type(raised.value) is checks.Refused
    assert str(raised.value) == "report.md is not there"
    assert raised.value.kind == "invalid"
    with pytest.raises(checks.Refused) as checked:  # a check's own refusals take the default
        checks.number("3", "a value")
    assert checked.value.kind == "invalid"



def test_each_kind_is_carried_by_the_one_refusal_class():
    named = (checks.INVALID, checks.STALE, checks.ANSWERED, checks.NEWER, checks.FOREIGN, checks.MISSING, checks.SYSTEM)
    assert named == ("invalid", "stale", "answered", "newer", "foreign", "missing", "system")
    assert isinstance(checks.KINDS, tuple)
    assert sorted(checks.KINDS) == sorted(named)
    for kind in named:
        for refusal in (checks.Refused("report.md changed", kind), checks.Refused("report.md changed", kind=kind)):
            assert type(refusal) is checks.Refused
            assert refusal.kind == kind
            assert str(refusal) == "report.md changed"



def test_a_kind_that_is_not_one_is_the_callers_mistake():
    for bad in ("gone", "Stale", "stale ", ""):
        with pytest.raises(TypeError) as mistake:
            checks.Refused("report.md changed", bad)
        assert not isinstance(mistake.value, ValueError)  # so no caller takes it for a refusal
        with pytest.raises(TypeError):
            checks.Refused("report.md changed", kind=bad)



def test_check_mode_refuses_without_filing():
    """--check runs the same checks as a say, on what is held, and keeps nothing."""
    held = {"version": 1, "thoughts": []}
    not_there = {"text": "Why?", "quote": "words the note does not hold"}

    # One answer is refused by the same check a say does, and keeps nothing.
    with pytest.raises(checks.Refused, match="^the quote is not in the note"):
        thoughts.say(held, not_there, None)
    assert held == {"version": 1, "thoughts": []}

    # A draft that would refuse leaves the file as it was, and the drafts after it are still checked.
    data, results = acts.preview(held, [{"text": "And the tail?"}, not_there, {"text": "Again"}], [None] * 3)
    assert results == [
        {"ok": True, "thought": 1},
        {"ok": False, "kind": checks.INVALID, "said": "the quote is not in the note: copy the words from the note"},
        {"ok": True, "thought": 2},
    ]
    assert [one["id"] for one in data["thoughts"]] == [1, 2]
    # Nothing was filed: what it was handed is as it was.
    assert held == {"version": 1, "thoughts": []}


def test_text_holds_a_string_to_its_longest_length():
    assert checks.text("Tails", "a title", 5) == "Tails"
    assert checks.text("Tails", "a title", longest=5) == "Tails"
    with pytest.raises(checks.Refused, match="^a title holds at most 5 characters$") as refusal:
        checks.text("Tails!", "a title", 5)
    assert refusal.value.kind == "invalid"
    assert checks.text("Tails!" * 5000, "a title") == "Tails!" * 5000
    with pytest.raises(checks.Refused, match="^a title must be text$"):  # white space is no text at any length
        checks.text("      ", "a title", 5)

