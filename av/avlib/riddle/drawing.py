"""A drawing: which SVG the agent wrote is safe, and one image a step.

A drawing is built up in steps and reaches the page as images, one a step, so nothing of it runs
there and it cannot read the page's colours. `check` answers the SVG that may be kept, or raises
Refused with the sentence that names the broken rule; `frames` makes the images, in the inks the
caller hands it. Neither reads a file or starts a process.
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from collections.abc import Mapping
from dataclasses import dataclass

from avlib.riddle import checks

# The colours a drawing may name, each as var(--ink) and in no other form: an image cannot ask the
# page for a colour, so `frames` writes each one in, and any other var( would be left unanswered.
INKS = ("ink", "graphite", "faint", "rule", "wash")
VAR = re.compile(rf"var\(--({'|'.join(INKS)})\)")
# What a caller may hand as an ink. It is written into the image, so nothing but a colour may pass.
COLOUR = re.compile(r"#[0-9a-fA-F]{6}")
# What says when a part shows. A frame is one step as drawn and carries none of them: with a hidden
# step gone, the numbers left would not run from 1, and the frame would not pass `check` itself.
STAGING = ("data-step", "data-caption", "data-dim", "data-hide")
# How strongly a step still shows once a later one dims it.
DIMMED = "0.25"
# How deep a drawing may nest. ElementTree writes a tree by recursion, so one about a thousand deep
# would end in RecursionError, which is no refusal. A drawing by hand is a few levels deep.
DEEPEST = 32
# Shapes and text only: nothing that runs or loads may pass.
TAGS = frozenset(
    "svg g path line polyline polygon rect circle ellipse text tspan title desc defs marker use".split()
)
# A value that could reach outside the drawing: a CSS escape (it can spell url( or //), an absolute
# or protocol-relative address, a script address, or a url() that is not a #fragment.
LOADS = re.compile(r"\\|//|javascript:|url\((?!#)")
SVG = "http://www.w3.org/2000/svg"
XLINK = "http://www.w3.org/1999/xlink"
# A drawing is written back as it was written: <svg xmlns=...>, not <ns0:svg xmlns:ns0=...>.
ET.register_namespace("", SVG)
ET.register_namespace("xlink", XLINK)


@dataclass(frozen=True)
class Frame:
    """One image of a drawing: a whole SVG document, and the sentence that goes with it."""

    svg: str
    caption: str


def _local(name: str) -> str:
    return name.rsplit("}", 1)[-1]


def _steps(value: str, what: str) -> list[int]:
    try:
        return [int(part) for part in value.split(",") if part.strip()]
    except ValueError as err:
        raise checks.Refused(f"{what} must be whole numbers, got {value!r}") from err


def _safe(element: ET.Element) -> None:
    tag = _local(element.tag)
    # TAGS names SVG's elements. The same name in another namespace is another element, and one in
    # no namespace would be written back as SVG's.
    if element.tag != f"{{{SVG}}}{tag}":
        raise checks.Refused(f"<{tag}> is not an SVG element")
    if tag not in TAGS:
        raise checks.Refused(f"<{tag}> is not allowed: shapes and text only")
    for name, value in element.attrib.items():
        # A prefix for the SVG namespace is written back as none, so `s:data-step` would come back
        # as a step no rule saw. Only href may be in a namespace, the way SVG 1.1 wrote it.
        if name.startswith("{") and name != f"{{{XLINK}}}href":
            raise checks.Refused(f"an attribute must not be in a namespace, got {name}")
        attr = _local(name).lower()
        if attr.startswith("on"):
            raise checks.Refused(f"event handler {attr} is not allowed")
        if value.lower().count("var(") != len(VAR.findall(value)):
            raise checks.Refused(f"a colour must be one of {', '.join(f'var(--{ink})' for ink in INKS)}")
        if attr.startswith("data-"):
            continue  # read as text, never as style or an address
        if attr == "href" and not value.startswith("#"):
            raise checks.Refused(f"href must point inside the drawing, got {value!r}")
        if LOADS.search("".join(value.lower().split()).replace("'", "").replace('"', "")):
            raise checks.Refused(f"{attr} must not load anything from outside the drawing")


def _parse(svg: str) -> ET.Element:
    if "<!DOCTYPE" in svg.upper() or "<!ENTITY" in svg.upper():
        raise checks.Refused("a DOCTYPE or entity declaration is not allowed")
    try:
        root = ET.fromstring(svg)
    # The parser takes its text as UTF-8, and a lone surrogate has no form there or in any file.
    except (ET.ParseError, UnicodeEncodeError) as err:
        raise checks.Refused(f"not well-formed XML: {err}") from err
    if root.tag != f"{{{SVG}}}svg" or "viewBox" not in root.attrib:
        raise checks.Refused('the root must be <svg xmlns="http://www.w3.org/2000/svg"> with a viewBox')
    return root


def _shallow(root: ET.Element) -> None:
    """Refuses a drawing nested deeper than DEEPEST.

    It walks a level at a time in a loop: the drawing it is there to refuse is the one that would
    overflow the stack of a walk by recursion.
    """
    level = [root]
    for _ in range(DEEPEST):
        level = [child for element in level for child in element]
        if not level:
            return
    raise checks.Refused(f"a drawing nests at most {DEEPEST} deep")


def _step(element: ET.Element) -> int:
    """The element's step number, once its fades are known to name earlier steps."""
    raw = element.attrib["data-step"]
    try:
        step = int(raw)
    except ValueError as err:
        raise checks.Refused(f"data-step must be a whole number, got {raw!r}") from err
    for key in ("data-dim", "data-hide"):
        if any(not 1 <= earlier < step for earlier in _steps(element.attrib.get(key, ""), key)):
            raise checks.Refused(f"{key} on step {step} must name earlier steps")
    return step


def _staged(root: ET.Element) -> None:
    captioned: set[int] = set()
    seen: set[int] = set()
    for element in root.iter():
        _safe(element)
        if "data-step" not in element.attrib:
            continue
        step = _step(element)
        seen.add(step)
        if element.attrib.get("data-caption"):
            captioned.add(step)
    if seen != set(range(1, len(seen) + 1)):
        raise checks.Refused(f"steps must run 1..N with no gap, got {sorted(seen)}")
    if missing := sorted(seen - captioned):
        raise checks.Refused(f"each step needs a data-caption, missing on {missing}")


def _write(root: ET.Element) -> str:
    """The tree as text that a parser reads back as the same tree."""
    # ElementTree writes a carriage return in text as itself, which is read back as a line feed.
    # Only text can hold one: in an attribute value it is already written as &#13;.
    return ET.tostring(root, encoding="unicode").replace("\r", "&#13;")


def _kept(svg: str) -> str:
    """The drawing in `svg` written back from its parsed tree, once every rule holds for it."""
    root = _parse(svg)
    _shallow(root)
    _staged(root)
    return _write(root)


def check(svg: str) -> str:
    """The drawing as checked, or Refused naming the broken rule.

    Written back from the parsed tree: an HTML parser reads comments and CDATA unlike the XML
    parser that checked them, so the text as given could carry what the check never saw.
    """
    written = _kept(checks.text(svg, "a drawing's svg"))
    # `frames` and the next check read what is answered here, not what was given. So the rules are
    # held to it as well, and it must be written back as it is: checking it again changes nothing.
    if _kept(written) != written:
        raise checks.Refused("a drawing must read back as it is written")
    return written


def _at(element: ET.Element) -> int:
    """The step a checked element is in, 0 for one in no step."""
    return int(element.get("data-step", 0))


def _named(parts: list[ET.Element], key: str) -> set[int]:
    """The steps that `parts` name in `key`, which is data-dim or data-hide."""
    return {step for part in parts for step in _steps(part.get(key, ""), key)}


def _show(parent: ET.Element, reached: int, hidden: set[int], dimmed: set[int]) -> None:
    """Leaves under `parent` what the frame of step `reached` shows, the dimmed parts faded.

    It walks parents down, since an element does not know its parent.
    """
    kept = None
    for child in list(parent):
        step = _at(child)
        if step > reached or step in hidden:
            parent.remove(child)
            # The text after a part is its parent's, and stays.
            if kept is None:
                parent.text = (parent.text or "") + (child.tail or "")
            else:
                kept.tail = (kept.tail or "") + (child.tail or "")
            continue
        if step in dimmed:
            child.set("opacity", DIMMED)
        _show(child, reached, hidden, dimmed)
        kept = child


def _frame(checked: str, parts: list[ET.Element], reached: int, inks: Mapping[str, str]) -> Frame:
    """The image of step `reached`. `parts` are the drawing's elements that carry a step."""
    upto = [part for part in parts if _at(part) <= reached]
    captions = (part.get("data-caption") for part in upto if _at(part) == reached)
    root = ET.fromstring(checked)
    _show(root, reached, _named(upto, "data-hide"), _named(upto, "data-dim"))
    for element in root.iter():
        element.attrib = {
            name: VAR.sub(lambda named: inks[named[1]], value)
            for name, value in element.attrib.items()
            if name not in STAGING
        }
    return Frame(_write(root), next(filter(None, captions), ""))


def frames(svg: str, inks: Mapping[str, str]) -> list[Frame]:
    """One self-contained image for each step of the drawing, in the colours of `inks`.

    The drawing is checked first. The image of step k holds what is in no step and the parts of
    steps 1 to k, without the steps one of them hides and with the steps one of them dims faded,
    and each var(--ink) in it is that ink's colour. Its caption is the step's. The root is the
    document, so it is in every image. A drawing with no step is one image with everything in it
    and an empty caption.

    `inks` gives each name of INKS a colour as #rrggbb. Anything else is the caller's mistake: a
    ValueError that names the ink, not a refusal.
    """
    checked = check(svg)
    for name in INKS:
        colour = inks.get(name)
        if not isinstance(colour, str) or not COLOUR.fullmatch(colour):
            raise ValueError(f"the ink {name!r} must be a colour as #rrggbb, got {colour!r}")
    parts = [element for element in ET.fromstring(checked).iter() if "data-step" in element.attrib]
    last = max(map(_at, parts), default=0)
    # With no step there is one image, of step 0: every part is in it.
    return [_frame(checked, parts, reached, inks) for reached in range(1, last + 1) or (0,)]
