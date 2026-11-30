"""A sketch is a picture as checked data the page draws: a chart, a flow, a compare or a
stack.

`check` answers the sketch as the page will draw it, which is the object handed in, unchanged,
or raises Refused naming the broken rule. A drawing is not this module's: `drawing.py` owns it,
and `thoughts.py` sends each kind to its checker.
"""

from __future__ import annotations

import math
from typing import Any

from avlib.riddle.checks import Refused, keys, listed, number, text

KINDS = ("chart", "flow", "compare", "stack")

CHARTS = ("bar", "line", "pie", "dot")
# How many characters a string of a sketch may hold. Each is a label in a picture, and the
# thoughts file keeps every one of them.
LONGEST = 200


def check(given: Any) -> dict[str, Any]:
    """The sketch as the page will draw it, or Refused naming the broken rule."""
    if not isinstance(given, dict) or given.get("kind") not in KINDS:
        raise Refused(f"a sketch's kind must be one of {', '.join(KINDS)}")
    return _CHECKS[given["kind"]](given)


def _titled(given: dict[str, Any], what: str) -> None:
    if "title" in given:
        text(given["title"], f"{what}'s title", LONGEST)


def _sum_is_finite(values: list[float]) -> bool:
    """The values add up to a number a float can hold."""
    try:
        return math.isfinite(sum(values))
    except OverflowError:
        # Whole numbers that add up past a float: `sum` raises when a float follows them, `isfinite` when none does.
        return False


def _chart(given: Any) -> dict[str, Any]:
    keys(given, "a chart", ("kind", "type", "points"), ("unit", "title"))
    kind = given["type"]
    if kind not in CHARTS:
        raise Refused(f"a chart's type must be one of {', '.join(CHARTS)}")
    values = []
    for point in listed(given["points"], "chart points", 2, 12):
        text(keys(point, "a chart point", ("label", "value"))["label"], "a chart point's label", LONGEST)
        values.append(number(point["value"], "a chart value"))
    if kind in ("bar", "pie") and min(values) < 0:
        raise Refused(f"a {kind}'s values must not be negative")
    if kind == "pie" and not 2 <= len(values) <= 6:
        raise Refused("a pie holds 2 to 6 slices")
    if kind == "pie" and not _sum_is_finite(values):
        raise Refused("a pie's values must add up to a finite number")
    if kind == "pie" and sum(values) <= 0:
        raise Refused("a pie's values must add up to above zero")
    if "unit" in given:
        text(given["unit"], "a chart's unit", LONGEST)
    _titled(given, "a chart")
    return given


def _flow(given: Any) -> dict[str, Any]:
    keys(given, "a flow", ("kind", "steps"), ("title",))
    for step in listed(given["steps"], "flow steps", 2, 7):
        text(step, "a flow step", LONGEST)
    _titled(given, "a flow")
    return given


def _compare(given: Any) -> dict[str, Any]:
    keys(given, "a compare", ("kind", "columns"), ("title",))
    for column in listed(given["columns"], "compare columns", 2, 3):
        text(keys(column, "a compare column", ("label", "items"))["label"], "a compare column's label", LONGEST)
        for item in listed(column["items"], "a compare column's items", 1, 6):
            text(item, "a compare item", LONGEST)
    _titled(given, "a compare")
    return given


def _stack(given: Any) -> dict[str, Any]:
    keys(given, "a stack", ("kind", "frames"), ("title",))
    for frame in listed(given["frames"], "stack frames", 2, 7):
        text(keys(frame, "a stack frame", ("call",), ("returns",))["call"], "a stack frame's call", LONGEST)
        if "returns" in frame:
            text(frame["returns"], "what a stack frame returns", LONGEST)
    _titled(given, "a stack")
    return given


_CHECKS = {
    "chart": _chart,
    "flow": _flow,
    "compare": _compare,
    "stack": _stack,
}
