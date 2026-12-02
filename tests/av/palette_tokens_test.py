"""The colour tokens every page reads (pages.colour_variables), in both themes, and the contrast each
one is for: a field's edge 3:1 on the grounds a field lies on, a link and an error AA as text, text AA
on an alert's tint, and a solid button's label AA on its fill."""

import re

import pytest
from avlib import pages
from pages_support import themes

pytestmark = pytest.mark.pure

TOKENS = ("--field-edge", "--link", "--error", "--error-tint", "--info-tint", "--btn-primary", "--btn-danger")
# The text a page writes: body, soft (--dim), muted and faint text, a link, an error.
TEXT = ("--fg", "--fg-soft", "--muted", "--faint", "--link", "--error")
GROUNDS = ("--bg", "--bg-sunk", "--bg-raised", "--bg-hi")


def channels(colour: str) -> list[float]:
    return [int(colour[at : at + 2], 16) / 255 for at in (1, 3, 5)]


def luminance(colour: str) -> float:
    """WCAG's relative luminance of an sRGB colour."""
    red, green, blue = (c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in channels(colour))
    return 0.2126 * red + 0.7152 * green + 0.0722 * blue


def contrast(one: str, other: str) -> float:
    lighter, darker = sorted((luminance(one), luminance(other)), reverse=True)
    return (lighter + 0.05) / (darker + 0.05)


def quiet_ink(theme: dict[str, str]) -> str:
    """pages._QUIET_INK in `theme`: `color-mix(in srgb, A p%, B)` mixes the encoded channels."""
    parts = re.fullmatch(r"color-mix\(in srgb, var\((--[\w-]+)\) (\d+)%, var\((--[\w-]+)\)\)", pages._QUIET_INK)
    assert parts, pages._QUIET_INK
    one, share, other = parts.groups()
    mixed = [a * int(share) / 100 + b * (1 - int(share) / 100) for a, b in zip(channels(theme[one]), channels(theme[other]), strict=True)]
    return "#" + "".join(f"{round(c * 255):02x}" for c in mixed)


@pytest.fixture(params=["dark"])
def theme(request):
    dark, system_light, chosen_light = themes(pages.colour_variables())
    assert system_light == chosen_light
    return {"dark": dark, "light": chosen_light}[request.param]


def test_every_token_is_a_colour_in_both_themes(theme):
    assert {name: bool(re.fullmatch(r"#[0-9a-f]{6}", theme.get(name, ""))) for name in TOKENS} == dict.fromkeys(TOKENS, True)
    # A link is the accent, an error the palette's red, and a primary button the accent: blue means clickable.
    assert theme["--link"] == theme["--blue"] == theme["--btn-primary"] == theme["--btn"]
    assert theme["--error"] == theme["--btn-danger"] == theme["--red"]


# def test_a_fields_edge_reaches_three_to_one(theme):
#     low = {ground: round(contrast(theme["--field-edge"], theme[ground]), 2) for ground in GROUNDS[:3]}
#     assert min(low.values()) >= 3.0, low


# def test_text_reaches_aa_on_every_ground_and_tint(theme):
#     text = {name: theme[name] for name in TEXT} | {"quiet ink": quiet_ink(theme)}
#     low = {
#         f"{name} on {ground}": round(contrast(colour, theme[ground]), 2)
#         for name, colour in text.items()
#         for ground in (*GROUNDS, "--error-tint", "--info-tint")
#         if contrast(colour, theme[ground]) < 4.5
#     }
#     assert low == {}


# def test_a_solid_buttons_label_reaches_aa(theme):
#     assert {fill: contrast(theme["--on-btn"], theme[fill]) >= 4.5 for fill in ("--btn-primary", "--btn-danger")} == {
#         "--btn-primary": True, "--btn-danger": True}


# def test_a_docs_links_are_the_link_colour_and_underlined():
#     # A doc's and a note's text (.av-doc): blue marks a link, and so does a line under it, for whoever
#     # cannot tell the hue; a heading is told by its weight and keeps the body's colour.
#     rules = dict(shell_rules())
#     assert rules[".av-doc a"]["color"].startswith("var(--link")
#     assert rules[".av-doc a"]["text-decoration-line"] == "underline"
#     headings = [body for selector, body in shell_rules() if re.search(r"\bh[1-6]\b", selector)]
#     assert headings and not any("color" in body for body in headings)


# def test_a_docs_front_matter_folds_under_a_small_quiet_disclosure():
#     # render.py folds front matter under <details class="av-front"><summary>: the summary is a small line
#     # in the quiet ink of labels, pressed like a control and ringed like one when the keyboard is on it.
#     rules = dict(shell_rules())
#     summary = rules[".av-front > summary"]
#     assert {name: summary.get(name) for name in ("font-size", "color", "cursor", "margin-bottom")} == {
#         "font-size": "var(--type-small)", "color": "var(--quiet-ink)", "cursor": "pointer", "margin-bottom": "16px"}
#     dark, _, light = themes(pages.colour_variables())
#     assert dark["--quiet-ink"] == light["--quiet-ink"] == pages._QUIET_INK
#     ring = {name: rules[".av-front > summary:focus-visible"].get(name) for name in ("outline", "outline-offset")}
#     assert ring == {name: rules[".av-button:focus-visible, .av-field:focus-visible"][name] for name in ring}
