"""riddle/checks.py: the refusal and the four small checks every module of the package
words its refusals with. Pure."""

import math

import pytest
from avlib.riddle import checks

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
