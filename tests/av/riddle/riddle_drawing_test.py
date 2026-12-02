"""riddle/drawing.py: which SVG the agent wrote is safe, and one image a step in the inks it is
handed. Pure."""

import xml.etree.ElementTree as ET

import pytest
from avlib.riddle import checks, drawing

pytestmark = pytest.mark.pure

FIRST = "fib(3) calls fib(2) and waits."
SECOND = "fib(2) returns 1, so fib(3) can add."
STAGED = f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 320 200">
<g data-step="1" data-caption="{FIRST}"><rect x="20" y="50" width="80" height="30"/></g>
<g data-step="2" data-caption="{SECOND}" data-dim="1"><rect x="120" y="50" width="80" height="30"/></g>
</svg>"""
INKS = {"ink": "#111111", "graphite": "#222222", "faint": "#333333", "rule": "#444444", "wash": "#555555"}


def svg(body: str, root: str = 'viewBox="0 0 320 200"') -> str:
    return f'<svg xmlns="http://www.w3.org/2000/svg" {root}>{body}</svg>'


# Step 2 dims step 1 and step 3 hides it; the ground is in no step.
THREE = svg(
    '<rect id="ground" width="320" height="200" style="fill: var(--wash)"/>'
    '<g id="one" data-step="1" data-caption="One."><rect/></g>'
    '<g id="two" data-step="2" data-caption="Two." data-dim="1"><rect/></g>'
    '<g id="three" data-step="3" data-caption="Three." data-hide="1"><rect/></g>'
)
# Drawings that pass: one with no step, one whose arrowhead is one use of a shape, one with every ink.
PLAIN = svg('<rect x="1"/><g><circle r="2"/><text>words</text></g>')
ARROWED = svg(
    '<defs><path id="tip" d="M0 0 L4 2 L0 4"/></defs>'
    '<line x1="0" y1="0" x2="9" y2="9"/>'
    '<use href="#tip" x="9" y="9"/>'
)
INKED = svg(
    '<rect style="fill: var(--wash); stroke: var(--rule)"/>'
    '<g data-step="1" data-caption="One."><text fill="var(--ink)" stroke="var(--graphite)">a</text></g>'
    '<g data-step="2" data-caption="Two."><path d="M0 0" stroke="var(--faint)"/></g>',
    root='viewBox="0 0 320 200" style="color: var(--ink)"',
)
# A root that binds a prefix of its own to the SVG namespace, and one that binds xlink.
PREFIXED = 'xmlns:s="http://www.w3.org/2000/svg" viewBox="0 0 320 200"'
LINKED = 'xmlns:xlink="http://www.w3.org/1999/xlink" viewBox="0 0 320 200"'


def nested(deep: int) -> str:
    """A drawing `deep` elements deep, the root among them."""
    return svg("<g>" * (deep - 1) + "</g>" * (deep - 1))


def shapes(document: str) -> list[tuple[str, dict[str, str]]]:
    """Each element in document order: its tag without the namespace, and its attributes."""
    return [(el.tag.rsplit("}", 1)[-1], dict(el.attrib)) for el in ET.fromstring(document).iter()]


def opacities(frame: drawing.Frame) -> dict[str | None, str | None]:
    """The opacity of each part of a frame that has an id."""
    return {el.get("id"): el.get("opacity") for el in ET.fromstring(frame.svg).iter() if el.get("id")}


def refused_with(given: str) -> str:
    """The sentence `check` refuses the drawing with, which `frames` refuses it with as well."""
    said = []
    for refuses in (drawing.check, lambda given: drawing.frames(given, INKS)):
        with pytest.raises(checks.Refused) as refusal:
            refuses(given)
        said.append(str(refusal.value))
    assert said[0] == said[1]
    return said[0]


def test_a_drawing_is_kept_as_what_was_checked():
    # One comment to the XML parser that checks it; an HTML parser ends it at "<!-->" and runs the script.
    given = STAGED.replace("</svg>", "<!--><script>alert(1)</script>--><text><![CDATA[a < b]]></text></svg>")
    kept = drawing.check(given)
    assert shapes(kept) == shapes(given)
    second = '<rect x="120" y="50" width="80" height="30" />'
    assert f'<g data-step="2" data-caption="{SECOND}" data-dim="1">{second}</g>' in kept
    assert "<!--" not in kept and "alert(1)" not in kept
    assert "<![CDATA[" not in kept and "<text>a &lt; b</text>" in kept


# @pytest.mark.parametrize(("given", "rule"), [
#     (svg("<script>alert(1)</script>"), "^<script> is not allowed: shapes and text only$"),
#     (svg('<foreignObject><p xmlns="http://www.w3.org/1999/xhtml">x</p></foreignObject>'), "^<foreignObject> is not allowed"),
#     (svg('<rect onclick="x()" width="1" height="1"/>'), "^event handler onclick is not allowed$"),
#     # The name of an attribute is read in lower case.
#     (svg('<rect ONCLICK="x()"/>'), "^event handler onclick is not allowed$"),
#     (svg('<use href="https://example.test/a.svg#b"/>'), "^href must point inside the drawing, got 'https://example.test/a.svg#b'$"),
#     (svg('<rect style="fill:url(https://example.test/p.png)"/>'), "^style must not load anything from outside the drawing$"),
#     (svg('<rect style="fill:u\\72l(https://example.test/p.png)"/>'), "^style must not load anything from outside the drawing$"),
#     # Each breaks one rule of loading and no other: a CSS escape, a script address, an address that
#     # starts with two slashes, and a url( that is seen once the value is read in lower case.
#     (svg('<rect style="fill:u\\72l(p.png)"/>'), "^style must not load anything from outside the drawing$"),
#     (svg('<rect fill="javascript:x()"/>'), "^fill must not load anything from outside the drawing$"),
#     (svg("<rect style=\"background:image-set('//example.test/p.png' 1x)\"/>"), "^style must not load anything from outside the drawing$"),
#     (svg('<rect style="fill:URL(p.png)"/>'), "^style must not load anything from outside the drawing$"),
#     ("<!DOCTYPE svg>" + svg("<rect/>"), "^a DOCTYPE or entity declaration is not allowed$"),
#     (svg('<!ENTITY a "b"><rect/>'), "^a DOCTYPE or entity declaration is not allowed$"),
#     (svg("<rect>"), "^not well-formed XML: "),
#     (svg("<rect/>", root=""), '^the root must be <svg xmlns="http://www.w3.org/2000/svg"> with a viewBox$'),
#     ('<g xmlns="http://www.w3.org/2000/svg" viewBox="0 0 320 200"/>', "^the root must be <svg xmlns="),
#     ('<svg viewBox="0 0 320 200"/>', "^the root must be <svg xmlns="),
#     (svg('<g data-step="1" data-caption="a"/><g data-step="3" data-caption="c"/>'), r"^steps must run 1\.\.N with no gap, got \[1, 3\]$"),
#     (svg('<g data-step="1" data-caption="a"/><g data-step="2"/>'), r"^each step needs a data-caption, missing on \[2\]$"),
#     (svg('<g data-step="1" data-caption="a" data-dim="2"/><g data-step="2" data-caption="b"/>'), "^data-dim on step 1 must name earlier steps$"),
#     (svg('<g data-step="one" data-caption="a"/>'), "^data-step must be a whole number, got 'one'$"),
#     (svg('<g data-step="1" data-caption="a" data-hide="one"/>'), "^data-hide must be whole numbers, got 'one'$"),
#     # Written back without the prefix, both would be fill.
#     (svg('<rect fill="red" s:fill="blue"/>', root=PREFIXED), r"^an attribute must not be in a namespace, got \{http://www\.w3\.org/2000/svg\}fill$"),
#     (None, "^a drawing's svg must be text$"),
# ])
# def test_a_drawing_that_breaks_a_rule_is_refused_by_name(given, rule):
#     with pytest.raises(checks.Refused, match=rule):
#         drawing.check(given)


# @pytest.mark.parametrize(("name", "element"), [
#     ("style", "<style>rect{fill:red}</style>"),
#     ("image", '<image href="#a"/>'),
#     ("a", '<a href="#a"><rect/></a>'),
#     ("animate", '<animate attributeName="x" to="1"/>'),
#     ("set", '<set attributeName="x" to="1"/>'),
# ])
# def test_an_element_that_loads_or_runs_is_no_shape(name, element):
#     # red-first: exempt the list of elements already keeps these out; no attribute rule would, and nothing held the list
#     with pytest.raises(checks.Refused, match=f"^<{name}> is not allowed"):
#         drawing.check(svg(element))


# def test_a_colour_variable_must_be_an_ink():
#     for style in ("fill: var(--accent)", "fill: var(--ink, red)", "fill: VAR(--accent)"):
#         with pytest.raises(checks.Refused) as refusal:
#             drawing.check(svg(f'<rect style="{style}"/>'))
#         assert str(refusal.value) == (
#             "a colour must be one of var(--ink), var(--graphite), var(--faint), var(--rule), var(--wash)"
#         )
#     kept = drawing.check(svg('<rect style="fill: var(--ink); stroke: var(--rule)"/>'))
#     assert '<rect style="fill: var(--ink); stroke: var(--rule)" />' in kept


# def test_each_frame_holds_the_steps_reached():
#     first, second, third = drawing.frames(THREE, INKS)
#     assert opacities(first) == {"ground": None, "one": None}
#     assert opacities(second) == {"ground": None, "one": "0.25", "two": None}
#     assert opacities(third) == {"ground": None, "two": None, "three": None}
#     assert [len(shapes(frame.svg)) for frame in (first, second, third)] == [4, 6, 6]
#     assert [frame.caption for frame in (first, second, third)] == ["One.", "Two.", "Three."]
#     # A fade lasts past the step that asks for it, and a step's caption is the first it has.
#     lasting = drawing.frames(svg(
#         '<g id="one" data-step="1" data-caption="a"/><rect data-step="2"/>'
#         '<g data-step="2" data-caption="b" data-dim="1"/><g data-step="3" data-caption="c"/>'
#     ), INKS)
#     assert [opacities(frame) for frame in lasting] == [{"one": None}, {"one": "0.25"}, {"one": "0.25"}]
#     assert [frame.caption for frame in lasting] == ["a", "b", "c"]
#     # The words after a part that is left out are its parent's, and stay.
#     label = (
#         '<text>fib(3)<tspan data-step="1" data-caption="a"> waits</tspan> here'
#         '<tspan data-step="2" data-caption="b" data-hide="1"> for fib(2)</tspan>.</text>'
#     )
#     words = ["".join(ET.fromstring(frame.svg).itertext()) for frame in drawing.frames(svg(label), INKS)]
#     assert words == ["fib(3) waits here.", "fib(3) here for fib(2)."]


# def test_a_frame_names_no_variable():
#     first, second = drawing.frames(INKED, INKS)
#     for frame in (first, second):
#         assert '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 320 200" style="color: #111111">' in frame.svg
#         assert '<rect style="fill: #555555; stroke: #444444" />' in frame.svg
#         assert '<text fill="#111111" stroke="#222222">a</text>' in frame.svg
#         assert "var(" not in frame.svg
#     assert '<path d="M0 0" stroke="#333333" />' in second.svg


# def test_a_drawing_without_steps_is_one_frame():
#     (only,) = drawing.frames(PLAIN, INKS)
#     assert shapes(only.svg)[1:] == [("rect", {"x": "1"}), ("g", {}), ("circle", {"r": "2"}), ("text", {})]
#     assert "<text>words</text>" in only.svg
#     assert only.caption == ""


# def test_a_drawing_has_a_longest_size():
#     def sized(size: int, letter: str = "a") -> str:
#         """A drawing of `size` bytes, most of them `letter`, as `check` writes one back."""
#         wide = len(letter.encode())
#         room = size - len(svg("<text></text>"))
#         return svg(f"<text>{'a' * (room % wide)}{letter * (room // wide)}</text>")
#
#     for full in (sized(65536), sized(65536, "é")):
#         assert len(full.encode()) == 65536
#         assert drawing.check(full) == full
#         assert len(drawing.frames(full, INKS)) == 1
#     for over in (
#         sized(65537),
#         # The size is in bytes: this one has about half the characters of the largest that is kept.
#         sized(65537, "é"),
#         # Refused before it is parsed: this one is not well-formed.
#         sized(65537).replace("<text>", "<rect>"),
#         # What is kept is the drawing as written back, and <rect/> is written a byte longer.
#         sized(65536 - len("<rect/>")).replace("</svg>", "<rect/></svg>"),
#     ):
#         assert refused_with(over) == "a drawing holds at most 65536 bytes"


# def test_a_drawing_has_at_most_twelve_steps():
#     def stepped(count: int) -> str:
#         # Two parts a step: what is counted is the steps, not the parts that carry one.
#         return svg("".join(
#             f'<g data-step="{step}" data-caption="Step {step}."/><rect data-step="{step}"/>'
#             for step in range(1, count + 1)
#         ))
#
#     assert shapes(drawing.check(stepped(12))) == shapes(stepped(12))
#     captions = [frame.caption for frame in drawing.frames(stepped(12), INKS)]
#     assert captions == [f"Step {step}." for step in range(1, 13)]
#     assert refused_with(stepped(13)) == "a drawing has at most 12 steps"


# def test_a_frame_is_a_drawing_of_its_own():
#     # The second drawing has a carriage return in its text, which a frame keeps as check does.
#     returned = svg('<text data-step="1" data-caption="a">one&#13;two</text>')
#     for frame in drawing.frames(THREE, INKS) + drawing.frames(returned, INKS):
#         assert drawing.check(frame.svg) == frame.svg
#         root = ET.fromstring(frame.svg)
#         assert root.tag == "{http://www.w3.org/2000/svg}svg"
#         assert root.get("viewBox") == "0 0 320 200"
#         # One finished image: what said when a part shows is gone, and the caption is the frame's.
#         assert not {"data-step", "data-caption", "data-dim", "data-hide"} & {
#             name for _, attributes in shapes(frame.svg) for name in attributes
#         }


# def test_an_ink_must_be_a_six_digit_colour():
#     def refused(inks: dict[str, str]) -> str:
#         with pytest.raises(ValueError) as error:
#             drawing.frames(STAGED, inks)
#         # The caller's mistake, not the drawing's: it is no sentence for the agent.
#         assert not isinstance(error.value, checks.Refused)
#         return str(error.value)
#
#     without = {name: colour for name, colour in INKS.items() if name != "wash"}
#     assert refused(without) == "the ink 'wash' must be a colour as #rrggbb, got None"
#     for bad in ("red", "#fff", '#112233" onload="x', "#112233\n"):
#         assert refused(INKS | {"ink": bad}) == f"the ink 'ink' must be a colour as #rrggbb, got {bad!r}"


# def test_frames_checks_the_drawing_first():
#     bad = svg('<g data-step="1" data-caption="One."><rect onclick="x()"/></g>')
#     for inks in (INKS, {}):
#         with pytest.raises(checks.Refused, match="^event handler onclick is not allowed$"):
#             drawing.frames(bad, inks)


# def test_an_arrowhead_is_a_shape_or_one_use_of_one():
#     # red-first: exempt preservation; refusing a marker must not refuse what draws an arrowhead without one
#     for given in (
#         svg('<line x1="0" y1="0" x2="9" y2="9"/><path d="M9 9 L5 8 L8 5 Z"/>'),
#         ARROWED,
#         # A marker property names a marker to draw, and a drawing has none for it to name.
#         svg(
#             '<path d="M0 0 L9 9" marker-end="url(#gone)"/>'
#             "<path d=\"M0 0 L9 9\" style=\"marker-end:url('#gone')\"/>"
#         ),
#     ):
#         assert shapes(drawing.check(given)) == shapes(given)
#         (only,) = drawing.frames(given, INKS)
#         assert shapes(only.svg) == shapes(given)


# def test_a_drawing_holds_no_marker():
#     tip = '<marker id="tip"><path d="M0 0 L4 2 L0 4"/></marker>'
#     arrow = '<line x1="0" y1="0" x2="9" y2="9" marker-end="url(#tip)"/>'
#     # A browser draws a marker at each point of a path that names it, so eight that each name the
#     # next multiply as uses of uses do: with ten points between a path's ends, the eighth is drawn
#     # ten million times.
#     points = "M0 0 " + " ".join(f"L{x} 0" for x in range(1, 12))
#     chain = "".join(
#         f'<marker id="m{level}"><path d="{points}" marker-mid="url(#m{level + 1})"/></marker>'
#         for level in range(1, 9)
#     )
#     for body in (
#         tip + arrow,
#         chain + '<path d="M10 10 L20 20 L30 10" marker-mid="url(#m1)"/>',
#         f"<defs>{tip}</defs>{arrow}",
#     ):
#         assert refused_with(svg(body)) == "<marker> is not allowed: shapes and text only"


# def test_a_use_points_at_no_part_that_holds_a_use():
#     dot = '<defs><circle id="dot" r="2"/></defs>'
#     pair = '<g id="pair"><use href="#dot"/><use href="#dot" x="9"/></g>'
#     for body in (
#         pair + '<use href="#pair"/>',
#         # A use is such a part itself.
#         '<use id="twin" href="#dot"/><use href="#twin"/>',
#         # One inside the part it points at, which would draw itself.
#         '<g id="loop"><rect/><use href="#loop"/></g>',
#         # The use that a part holds may lie two levels down in it: in a part another use points at,
#         # and in the part it points at itself.
#         '<g id="far"><g><use href="#dot"/></g></g><use href="#far"/>',
#         '<g id="far"><g><rect/><use href="#far"/></g></g>',
#         # href as SVG 1.1 wrote it.
#         pair + '<use xlink:href="#pair"/>',
#         # With both on one use, a browser of SVG 2 reads href and an older one xlink:href.
#         pair + '<use href="#pair" xlink:href="#dot"/>',
#         pair + '<use href="#dot" xlink:href="#pair"/>',
#         # Chrome reads an href as an address, so each of these points at pair too: %70 is p, the
#         # space at the end is dropped, and so are a tab, a carriage return and a line feed.
#         pair + '<use href="#%70air"/>',
#         pair + '<use href="#pair "/>',
#         pair + '<use href="#pa&#9;ir"/>',
#         pair + '<use href="#pa&#13;ir"/>',
#         pair + '<use href="#pa&#10;ir"/>',
#         # There %xx is a byte of UTF-8 or, where the bytes are not UTF-8, of Latin-1.
#         '<g id="é"><use href="#dot"/></g><use href="#%C3%A9"/>',
#         '<g id="é"><use href="#dot"/></g><use href="#%E9"/>',
#         # A browser that takes an href as it is written finds this part.
#         '<g id="a%20b"><use href="#dot"/></g><use href="#a%20b"/>',
#         # Two parts of one id, of which a browser takes the first.
#         pair + '<g id="pair"><rect/></g><use href="#pair"/>',
#         # The second counts as well: a frame that leaves the first out has it alone.
#         '<g id="pair"><rect/></g>' + pair + '<use href="#pair"/>',
#     ):
#         assert refused_with(svg(dot + body, root=LINKED)) == "a use must not point at a part that holds a use"
#     for body in (
#         '<g id="pair"><circle r="2"/><rect/></g><use href="#pair"/><use href="#pair" x="9"/>',
#         '<use href="#nowhere"/>',
#         # A part beside a use holds none.
#         '<g><use href="#dot"/><g id="beside"><rect/></g></g><use href="#beside"/>',
#     ):
#         given = svg(dot + body)
#         assert shapes(drawing.check(given)) == shapes(given)


# def test_an_attribute_in_a_namespace_is_refused():
#     for body, name in (
#         # Written back without its prefix, a step that no rule had seen.
#         ('<g s:data-step="3"/>', "{http://www.w3.org/2000/svg}data-step"),
#         # Written back as xmlns, it would take the part out of the SVG namespace.
#         ('<g s:xmlns="urn:x"><rect/></g>', "{http://www.w3.org/2000/svg}xmlns"),
#         ('<rect x:onclick="x()" xmlns:x="urn:x"/>', "{urn:x}onclick"),
#         # The xml prefix is bound with no declaration.
#         ('<g xml:base="elsewhere/"><use href="#dot"/></g>', "{http://www.w3.org/XML/1998/namespace}base"),
#         ('<use xlink:show="new" xmlns:xlink="http://www.w3.org/1999/xlink"/>', "{http://www.w3.org/1999/xlink}show"),
#     ):
#         with pytest.raises(checks.Refused) as refusal:
#             drawing.check(svg(body, root=PREFIXED))
#         assert str(refusal.value) == f"an attribute must not be in a namespace, got {name}"
#     # The one that may be: href as SVG 1.1 wrote it, which must point inside like any href.
#     dot = '<defs><circle id="dot" r="2"/></defs>'
#     assert '<use xlink:href="#dot" />' in drawing.check(svg(dot + '<use xlink:href="#dot"/>', root=LINKED))
#     with pytest.raises(checks.Refused, match="^href must point inside the drawing, got 'a.svg#dot'$"):
#         drawing.check(svg('<use xlink:href="a.svg#dot"/>', root=LINKED))


# def test_what_check_answers_checks_the_same():
#     for given in (
#         STAGED, THREE, PLAIN, ARROWED, INKED, nested(32),
#         svg('<use xlink:href="#dot"/>', root=LINKED),
#         # Every element under a prefix, which is written back without it.
#         '<s:svg xmlns:s="http://www.w3.org/2000/svg" viewBox="0 0 320 200"><s:rect/></s:svg>',
#         # A carriage return in text: written as itself, it would be read back as a line feed.
#         svg("<text>one&#13;two</text>\r\n<rect/>&#13;"),
#         # A stylesheet for a document to load, which is no part of the tree and is not written back.
#         '<?xml-stylesheet href="https://example.test/a.css"?>' + PLAIN,
#     ):
#         kept = drawing.check(given)
#         assert drawing.check(kept) == kept
#         assert shapes(kept) == shapes(given)
#         assert "".join(ET.fromstring(kept).itertext()) == "".join(ET.fromstring(given).itertext())
#         assert kept.startswith('<svg xmlns="http://www.w3.org/2000/svg"') and "<?" not in kept


# def test_text_that_cannot_be_written_and_deep_nesting_are_refused():
#     for given, rule in (
#         # A lone surrogate is half a character: no file and no reply can hold it.
#         (svg("<text>a\ud800b</text>"), "^not well-formed XML: "),
#         (nested(33), "^a drawing nests at most 32 deep$"),
#         # The deep part is not the first in its parent.
#         (nested(33).replace("<g>", "<rect/><g>"), "^a drawing nests at most 32 deep$"),
#         (nested(5000), "^a drawing nests at most 32 deep$"),
#     ):
#         for refuses in (drawing.check, lambda given: drawing.frames(given, INKS)):
#             with pytest.raises(checks.Refused, match=rule) as refusal:
#                 refuses(given)
#             assert str(refusal.value).encode(), "the sentence can be written"
#     assert shapes(drawing.check(nested(32))) == [("svg", {"viewBox": "0 0 320 200"})] + [("g", {})] * 31
#     assert len(drawing.frames(nested(32), INKS)) == 1


# @pytest.mark.parametrize(("given", "name"), [
#     (svg('<title xmlns="http://www.w3.org/1999/xhtml">x</title>'), "title"),
#     # Whatever its name: as an SVG element this one is refused as no shape.
#     (svg('<x:script xmlns:x="urn:x">alert(1)</x:script>'), "script"),
#     (svg('<rect xmlns=""/>'), "rect"),
#     (svg('<rect xmlns="http://www.w3.org/2000/svg/"/>'), "rect"),
#     # Under a root with a prefix, a plain name is in no namespace; written back, it would be SVG.
#     ('<s:svg xmlns:s="http://www.w3.org/2000/svg" viewBox="0 0 320 200"><rect/></s:svg>', "rect"),
# ])
# def test_an_element_outside_svg_is_refused(given, name):
#     with pytest.raises(checks.Refused, match=f"^<{name}> is not an SVG element$"):
#         drawing.check(given)


# @pytest.mark.parametrize("step", ["x", "900000000"])
# def test_frames_never_sees_a_step_check_did_not(step):
#     # Written back without the prefix, x is a step that is no number, and 900000000 a step with
#     # that many frames before it.
#     given = svg(f'<g s:data-step="{step}" data-caption="a"/>', root=PREFIXED)
#     rule = "an attribute must not be in a namespace, got {http://www.w3.org/2000/svg}data-step"
#     for refuses in (drawing.check, lambda given: drawing.frames(given, INKS)):
#         with pytest.raises(checks.Refused) as refusal:
#             refuses(given)
#         assert str(refusal.value) == rule
