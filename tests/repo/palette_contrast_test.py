"""av's text reaches WCAG AA (4.5:1) on every ground av's pages put text on, in Night and in Day.

Day's own colours run 2.3 to 4.0:1 on a sunk panel, so each role a page uses as text is darker here
than in Tokyo Night Day: the same hue, less lightness. Night's muted and faint ran 2.2 to 4.3:1 on its
hover fill, so they are lighter at their own hue. Day's hover fill is lighter than Day's, so every Day
role reads on it too. Day's body text is a neutral ink, not Day's blue, so blue on a page means a link.
No group outside Tokyo Night changed for it.
"""

import colorsys
import hashlib
import json
from pathlib import Path

import pytest

pytestmark = pytest.mark.pure

PALETTE = json.loads((Path(__file__).resolve().parents[2] / "theme/palette.json").read_text(encoding="utf-8"))
GROUPS = {
    group: {role: colour for role, colour in PALETTE[group].items() if not role.startswith("_")}
    for group in ("tokyo_night", "tokyo_night_day")
}
# What text lies on: the page, the panels sunk into it and raised over it, a hover or selected row,
# and the tint of an error or a notice.
GROUNDS = ("bg", "bg_sunk", "bg_raised", "bg_hi", "error_tint", "info_tint")
# What a field's or a control's edge lies on: WCAG's 3:1 for the edge of a control.
EDGE_GROUNDS = ("bg", "bg_sunk", "bg_raised")
# The roles a page shows as text (pages.colour_variables): body, soft and muted text, a link's accent
# (blue), ok (green), error (red), warning (yellow) and each task state's colour, which the board
# writes the state's word in. Each with the hue of Tokyo Night's own value, in HSL degrees.
# A new role goes here or into FILLS.
TEXT_HUES = {
    "tokyo_night": {
        "blue": 221, "cyan": 202, "faint": 229, "fg": 229, "fg_soft": 229, "green": 89, "magenta": 261,
        "muted": 231, "orange": 22, "red": 349, "teal": 168, "yellow": 36,
    },
    "tokyo_night_day": {
        "blue": 215, "cyan": 195, "faint": 230, "fg": 222, "fg_soft": 227, "green": 89, "magenta": 266,
        "muted": 227, "orange": 31, "red": 350, "teal": 168, "yellow": 35,
    },
}
# Day's body text left Day's blue for a grey, so a page's blue is only ever a link: its hue is free,
# and its saturation (HSL) at most this.
NEUTRAL = {("tokyo_night_day", "fg"): 0.2}
# Grounds, borders and hover fills: never a text colour, so free of the 4.5:1.
FILLS = {"bg", "bg_hi", "bg_raised", "bg_sunk", "error_tint", "field_edge", "info_tint", "line", "line_strong"}
# The colours of every other group as they were before av's text was adjusted: sha256, 16 digits.
UNCHANGED = {
    "agent_status": "c2b91f64c90346ff",
    "catppuccin_latte": "a96c3d27e9249bc7",
    "catppuccin_mocha": "5af53ea5f1ff0510",
    "latte_ink": "5ea28a03b2506ea0",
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


def below(group: str, roles, grounds, floor: float) -> dict[str, float]:
    colours = GROUPS[group]
    return {
        f"{group}: {role} on {ground}": round(contrast(colours[role], colours[ground]), 2)
        for role in roles
        for ground in grounds
        if contrast(colours[role], colours[ground]) < floor
    }


def test_the_formula():
    # Pairs whose ratio is known: black on white, and the lightest grey that is AA on white.
    assert round(contrast("#000000", "#ffffff"), 2) == 21.0
    assert round(contrast("#767676", "#ffffff"), 2) == 4.54


@pytest.mark.parametrize("group", GROUPS)
def test_text_roles_reach_aa_on_every_ground(group):
    assert set(TEXT_HUES[group]) | FILLS == set(GROUPS[group]), "say whether a new role is text or a fill"
    assert below(group, TEXT_HUES[group], GROUNDS, 4.5) == {}


@pytest.mark.parametrize("group", GROUPS)
def test_a_fields_edge_reaches_three_to_one(group):
    assert below(group, ["field_edge"], EDGE_GROUNDS, 3.0) == {}


def test_the_exact_ratios_the_pages_were_tuned_to():
    # The tightest pairs, pinned: Night's faint on its hover fill, and Day's roles on its lightened one.
    night, day = GROUPS["tokyo_night"], GROUPS["tokyo_night_day"]
    assert round(contrast(night["muted"], night["bg_hi"]), 2) == 5.21
    assert round(contrast(night["faint"], night["bg_hi"]), 2) == 4.56
    assert round(contrast(day["fg"], day["bg_hi"]), 2) == 7.71
    assert round(contrast(day["blue"], day["bg_hi"]), 2) == 4.56
    assert round(contrast(night["field_edge"], night["bg_raised"]), 2) == 3.07
    assert round(contrast(day["field_edge"], day["bg_sunk"]), 2) == 3.07


def hue(colour: str) -> float:
    return colorsys.rgb_to_hls(*channels(colour))[0] * 360


@pytest.mark.parametrize("group", GROUPS)
def test_roles_keep_their_hue(group):
    # red-first: exempt preservation: Tokyo Night's own values have these hues, so it passed before.
    def apart(one: float, other: float) -> float:
        return min(abs(one - other), 360 - abs(one - other))

    colours = GROUPS[group]
    moved = {
        role: round(hue(colours[role]))
        for role, was in TEXT_HUES[group].items()
        if (group, role) not in NEUTRAL and apart(hue(colours[role]), was) > 10
    }
    assert moved == {}


def test_days_body_text_is_neutral():
    for (group, role), most in NEUTRAL.items():
        assert colorsys.rgb_to_hls(*channels(GROUPS[group][role]))[2] <= most, f"{group}.{role} reads as a colour"


def test_only_the_tokyo_groups_changed():
    # red-first: exempt preservation: the digests are of the groups as the change found them.
    def digest(group: dict) -> str:
        colours = {name: value for name, value in group.items() if not name.startswith("_")}
        return hashlib.sha256(json.dumps(colours, sort_keys=True).encode()).hexdigest()[:16]

    assert {name: digest(PALETTE[name]) for name in UNCHANGED} == UNCHANGED
