"""Tokyo Night Day's text reaches WCAG AA (4.5:1) on the grounds av's pages put text on.

Day's own colours run 2.3 to 4.0:1 on a sunk panel, so each role a page uses as text is darker here
than in Tokyo Night Day: the same hue, less lightness. Fills and borders keep Day's values, and no
other group changed for it.
"""

import colorsys
import hashlib
import json
from pathlib import Path

import pytest

pytestmark = pytest.mark.pure

PALETTE = json.loads((Path(__file__).resolve().parents[2] / "theme/palette.json").read_text(encoding="utf-8"))
DAY = {role: colour for role, colour in PALETTE["tokyo_night_day"].items() if not role.startswith("_")}
# What text lies on: the page, and the panels sunk into it.
GROUNDS = ("bg", "bg_sunk")
# The roles a page shows as text (pages.colour_variables): body, soft and muted text, a link's accent
# (blue), ok (green), error (red), warning (yellow) and each task state's colour, which the board
# writes the state's word in. Each with the hue of Tokyo Night Day's own value, in HSL degrees.
# A new role goes here or into FILLS.
TEXT_HUES = {
    "blue": 215,
    "cyan": 195,
    "faint": 230,
    "fg": 222,
    "fg_soft": 227,
    "green": 89,
    "magenta": 266,
    "muted": 227,
    "orange": 31,
    "red": 350,
    "teal": 168,
    "yellow": 35,
}
# Grounds, borders and hover fills: never a text colour, so free of the 4.5:1.
FILLS = {
    "bg",
    "bg_hi",
    "bg_raised",
    "bg_sunk",
    "line",
    "line_strong",
}
# The colours of every other group as they were before Day's text was darkened: sha256, 16 digits.
UNCHANGED = {
    "agent_status": "c2b91f64c90346ff",
    "catppuccin_latte": "a96c3d27e9249bc7",
    "catppuccin_mocha": "5af53ea5f1ff0510",
    "latte_ink": "5ea28a03b2506ea0",
    "tokyo_night": "94115e62bbad020c",
}


def channels(colour: str) -> tuple[float, float, float]:
    return int(colour[1:3], 16) / 255, int(colour[3:5], 16) / 255, int(colour[5:7], 16) / 255


def luminance(colour: str) -> float:
    """WCAG's relative luminance of an sRGB colour."""
    red, green, blue = (c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in channels(colour))
    return 0.2126 * red + 0.7152 * green + 0.0722 * blue


def contrast(one: str, other: str) -> float:
    lighter, darker = sorted((luminance(one), luminance(other)), reverse=True)
    return (lighter + 0.05) / (darker + 0.05)


def test_day_text_roles_reach_aa():
    # The formula, on pairs whose ratio is known: black on white, and the lightest grey that is AA on white.
    assert round(contrast("#000000", "#ffffff"), 2) == 21.0
    assert round(contrast("#767676", "#ffffff"), 2) == 4.54
    assert set(TEXT_HUES) | FILLS == set(DAY), "say whether a new Day role is text or a fill"
    low = {
        f"{role} on {ground}": round(contrast(DAY[role], DAY[ground]), 2)
        for role in TEXT_HUES
        for ground in GROUNDS
        if contrast(DAY[role], DAY[ground]) < 4.5
    }
    assert low == {}


def test_day_roles_keep_their_hue():
    # red-first: exempt preservation: Day's own values have these hues, so it passes before the darkening too.
    def hue(colour: str) -> float:
        return colorsys.rgb_to_hls(*channels(colour))[0] * 360

    def apart(one: float, other: float) -> float:
        return min(abs(one - other), 360 - abs(one - other))

    moved = {role: round(hue(DAY[role])) for role, was in TEXT_HUES.items() if apart(hue(DAY[role]), was) > 10}
    assert moved == {}


def test_only_the_day_group_changed():
    # red-first: exempt preservation: the digests are of the groups as the darkening found them.
    def digest(group: dict) -> str:
        colours = {name: value for name, value in group.items() if not name.startswith("_")}
        return hashlib.sha256(json.dumps(colours, sort_keys=True).encode()).hexdigest()[:16]

    assert {name: digest(PALETTE[name]) for name in UNCHANGED} == UNCHANGED
