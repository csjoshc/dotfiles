"""The refusal and the four small checks every module of the package words its refusals with.

Each check answers the value it was handed, or raises Refused with the one sentence the owner or
the agent reads. The sentence names what was checked ("an answer"), never the caller.
"""

from __future__ import annotations

import math
from typing import Any

from avlib import core

# What a refusal is about: the kinds a caller branches on.
INVALID = "invalid"  # what was sent or stored breaks a rule
STALE = "stale"  # the file is not at the revision the caller read
ANSWERED = "answered"  # the request named was answered before
NEWER = "newer"  # the thoughts file was written by a newer av
FOREIGN = "foreign"  # the thoughts file is not one av wrote
MISSING = "missing"  # the note is not there
SYSTEM = "system"  # the system under the act would not go on (riddle_refusal words its OSError)
KINDS = (INVALID, STALE, ANSWERED, NEWER, FOREIGN, MISSING, SYSTEM)


class Refused(core.Refused):
    """An act that changed nothing. str() of it is the sentence the owner or the agent reads.

    `kind` is what a caller branches on, so that nobody reads a sentence to tell two refusals apart.
    """

    def __init__(self, sentence: str, kind: str = INVALID) -> None:
        if kind not in KINDS:  # the caller's mistake, which no route should answer as a refusal
            raise TypeError(f"{kind!r} is not a kind of refusal")
        # The kind rides in the one refusal body's extra fields, so a caller still branches on it.
        super().__init__(sentence, kind=kind)
        self.kind = kind


def keys(given: Any, what: str, needs: tuple[str, ...], takes: tuple[str, ...] = ()) -> dict[str, Any]:
    """`given` has every key of `needs` and no key outside `needs + takes`."""
    if not isinstance(given, dict):
        raise Refused(f"{what} must be an object")
    for key in needs:
        if key not in given:
            raise Refused(f"{what} needs {key}")
    for key in given:
        if key not in needs + takes:
            raise Refused(f"{what} does not take {key}")
    return given


def text(value: Any, what: str, longest: int | None = None) -> str:
    """`value` is a string with something other than white space in it; it is returned unchanged.

    With `longest`, it also has at most that many characters.
    """
    if not isinstance(value, str) or not value.strip():
        raise Refused(f"{what} must be text")
    if longest is not None and len(value) > longest:
        raise Refused(f"{what} holds at most {longest} characters")
    return value


def listed(value: Any, what: str, least: int, most: int) -> list[Any]:
    """`value` is a list of `least` to `most` items."""
    if not isinstance(value, list) or not least <= len(value) <= most:
        raise Refused(f"{what} must list {least} to {most}")
    return value


def number(value: Any, what: str) -> float:
    """`value` is an int or a float, finite, and not a bool."""
    try:
        finite = not isinstance(value, bool) and isinstance(value, (int, float)) and math.isfinite(value)
    except OverflowError:  # a whole number too large to be a float, which isfinite makes first
        finite = False
    if not finite:
        raise Refused(f"{what} must be a finite number")
    return value
