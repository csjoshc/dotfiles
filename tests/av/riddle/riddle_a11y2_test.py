"""Where the keys go on a riddle note's page, in a real Chrome, wide and narrow: Tab reaches every
control once in the page's order and back, a control that has the keys shows it and stands clear of
the page's two fixed parts, and the menu of calls, Export's menu and the help each keep to the
pattern a keyboard expects of a toolbar, a menu and a dialog."""

import pytest
from browser_support import AGENT_BROWSER
from quality_support import audit, every_kind, long_note, passage, tree, walk

pytest_plugins = ("browser_support",)  # the fixtures: the built client, the server, the note in a browser
pytestmark = [pytest.mark.e2e, pytest.mark.skipif(not AGENT_BROWSER, reason="missing: agent-browser")]

# A wide window and a narrow one. The narrow one is short too, so the note is taller than it.
WINDOWS = {1280: 900, 375: 700}
WIDTHS = list(WINDOWS)
FOCUSED = "document.activeElement.textContent"
EXPANDED = '[...document.querySelectorAll("#rd-setup button")].map((button) => button.getAttribute("aria-expanded"))'
MENU = 'document.querySelector("[role=menu]")'
DIALOG = 'document.querySelector("[role=dialog]")'
TOOLBAR = 'document.querySelector("#rd-menu [role=toolbar]")'
TAB_STOPS = '[...document.querySelectorAll("#rd-menu [role=toolbar] button")].map((button) => button.tabIndex)'
# What a walk found, by the window's width.
WALKED: dict[int, dict] = {}
UNDER_AT_375 = (
    "bug: in a window 375 px wide and 700 high, Tab onto the note scrolls the note's top under the setup header, so"
    " its first block (the front matter, the next tab stop) has the keys with its top under the header, and on the"
    " way back with Shift+Tab a Next button of card 1's sketches has them wholly under it; a control that has the"
    " keys should be in view between the header and the bar"
)
NOT_CLEARED = (
    "bug: with the page scrolled so that a card's first button is 4 px inside the window's top, Tab gives it the"
    " keys and leaves it under the setup header; the page should scroll it clear, as it does for the message bar"
    " (the root has a scroll-padding-bottom for the bar and no scroll-padding-top for the header)"
)


def walk_page(riddle, width):
    """One walk of the page with Tab and one back with Shift+Tab, from the page's top: the controls
    Tab should reach, each stop of the two walks as it was while it had the keys, and how every
    control met looks with the keys nowhere."""
    every_kind(riddle, width, WINDOWS[width])
    controls = [found for found in riddle.js("rq.all()") if found["stop"] and not found["disabled"]]
    forth = walk(riddle)
    back = walk(riddle, "Shift+Tab")
    return {"controls": controls, "forth": forth, "back": back, "looks": riddle.js("(document.activeElement.blur(), rq.looks())")}


@pytest.fixture()
def walked(request):
    """walked(width): what `walk_page` found at that width. The page is opened by the first test that asks."""

    def at(width):
        if width not in WALKED:
            WALKED[width] = walk_page(request.getfixturevalue("riddle"), width)
        return WALKED[width]

    return at


@pytest.mark.parametrize("width", WIDTHS)
def test_tab_reaches_every_control_once_in_the_order_of_the_page(walked, width):
    read = walked(width)
    stops = [stop["id"] for stop in read["forth"]]
    assert len(set(stops)) == len(stops), [stop["what"] for stop in read["forth"]]
    missed = [found["what"] for found in read["controls"] if found["id"] not in stops]
    assert not missed, "\n".join(missed)
    # The setup, the note, the cards, the bar: each part once, and no control of one among another's.
    parts = [stop["where"] for stop in read["forth"]]
    assert [part for at, part in enumerate(parts) if at == 0 or parts[at - 1] != part] == ["setup", "note", "margin", "bar"]
    assert [stop["name"] for stop in read["forth"][:3]] == ["Export", "Switch theme", "How to use this page"]
    assert [stop["name"] for stop in read["forth"][-3:]] == ["Message", "Add", "Send"]
    # Down the margin: every control of a card before any of the card under it, and the dismissed list last.
    margin = [stop for stop in read["forth"] if stop["where"] == "margin"]
    cards = {stop["card"]: stop["cardTop"] for stop in margin if stop["card"]}
    assert len(cards) == 4 and list(cards.values()) == sorted(cards.values())
    assert [stop["card"] for stop in margin] == sorted((stop["card"] for stop in margin if stop["card"]), key=list(cards).index) + [None]
    assert margin[-1]["name"] == "1 dismissed"


@pytest.mark.parametrize("width", WIDTHS)
def test_shift_tab_walks_the_same_controls_back(walked, width):
    read = walked(width)
    assert [stop["what"] for stop in read["back"]] == [stop["what"] for stop in reversed(read["forth"])]
    assert [stop["id"] for stop in read["back"]] == [stop["id"] for stop in reversed(read["forth"])]


@pytest.mark.parametrize("width", WIDTHS)
def test_a_control_that_has_the_keys_looks_unlike_one_that_has_not(walked, width):
    read = walked(width)
    same = [stop["what"] for stop in read["forth"] + read["back"] if stop["look"] == read["looks"][str(stop["id"])]]
    assert not same, "\n".join(same)


@pytest.mark.parametrize("width", [1280, pytest.param(375, marks=pytest.mark.xfail(strict=True, reason=UNDER_AT_375))])
def test_no_control_the_keys_walk_to_is_under_the_header_or_the_bar(walked, width):
    read = walked(width)
    covered = [
        f"{press}: {stop['what']} is under {stop['under']}, its box {round(stop['top'])} to {round(stop['bottom'])}"
        for press, stops in (("Tab", read["forth"]), ("Shift+Tab", read["back"])) for stop in stops if stop["under"]
    ]
    assert not covered, "\n".join(covered)


@pytest.mark.parametrize("width", WIDTHS)
@pytest.mark.parametrize("part", [pytest.param("the setup header", marks=pytest.mark.xfail(strict=True, reason=NOT_CLEARED)), "the message bar"])
def test_a_control_that_takes_the_keys_behind_a_fixed_part_is_scrolled_clear_of_it(riddle, width, part):
    riddle.note.write_text(long_note(30))
    for number in range(2, 21, 2):
        riddle.say({"text": "Has anyone measured it?", "quote": passage(number)})
    riddle.page("set", "media", "light")
    riddle.open(width, WINDOWS[width])
    riddle.wait('document.querySelectorAll("#rd-margin .rd-card").length === 10 && !!document.querySelector("#rd-setup button")', "the ten cards")
    audit(riddle)
    margin = [found for found in riddle.js("rq.all()") if found["where"] == "margin"]
    furthest = riddle.js("document.documentElement.scrollHeight - innerHeight")

    def scrolled_to(after):
        """How far the page is scrolled when a control is just inside the window, behind the part."""
        return after["pageTop"] - 4 if part == "the setup header" else after["pageTop"] + after["height"] + 4 - WINDOWS[width]

    # The last control of one card and the first of the next, at the first place the page scrolls that far.
    held, after = next(
        (held, after) for held, after in zip(margin, margin[1:], strict=False)
        if held["card"] != after["card"] and 0 <= scrolled_to(after) <= furthest
    )
    # The owner reads on with the wheel, then goes on with the keys from the control that had them.
    assert riddle.js(f"rq.hand({held['id']})") is True
    riddle.js(f"(scrollTo(0, {scrolled_to(after)}), true)")
    riddle.wait(f"Math.abs(scrollY - {scrolled_to(after)}) < 1", "the page to be scrolled there")
    assert riddle.js(f"rq.all().find((found) => found.id === {after['id']}).under") == part

    riddle.page("press", "Tab")
    riddle.wait(f"rq.focused()?.id === {after['id']}", "Tab to reach the next card's first control")
    now = riddle.js("rq.focused()")
    assert now["under"] is None, f"{now['what']} has the keys under {now['under']}: its box is {round(now['top'])} to {round(now['bottom'])}"


def test_the_calls_of_a_passage_are_a_toolbar_with_one_tab_stop(riddle):
    riddle.open(1280, 900)
    riddle.wait('!!document.querySelector("#rd-setup button")', "the page to be drawn")
    riddle.js('(document.querySelector(".av-doc").focus(), true)')
    riddle.page("press", "ArrowDown")
    riddle.page("press", "ArrowDown")
    riddle.page("press", "Enter")
    riddle.wait(f'{FOCUSED} === "Riddle this"', "the keys on the first call")
    # The toolbar says which passage its calls are on, and that the arrows to use are left and right.
    assert riddle.js(f'{TOOLBAR}.getAttribute("aria-label")').startswith("On: “The new search is faster because p50 latency")
    assert riddle.js(f'{TOOLBAR}.getAttribute("aria-orientation")') == "horizontal"
    assert riddle.js(TAB_STOPS) == [0, -1, -1]
    # The arrows go round the three calls, and the one tab stop goes with them.
    for arrow, call, stops in (
        ("ArrowRight", "Ask", [-1, 0, -1]), ("ArrowRight", "Draw", [-1, -1, 0]), ("ArrowRight", "Riddle this", [0, -1, -1]),
        ("ArrowLeft", "Draw", [-1, -1, 0]), ("ArrowLeft", "Ask", [-1, 0, -1]),
    ):
        riddle.page("press", arrow)
        riddle.wait(f'{FOCUSED} === "{call}"', f"{arrow} to reach {call}")
        assert riddle.js(TAB_STOPS) == stops
    # Tab leaves the toolbar in one press, for the control after it, and Shift+Tab comes back to the call it left.
    riddle.page("press", "Tab")
    riddle.wait('document.activeElement.id === "rd-field"', "Tab to leave the toolbar for the bar's field")
    riddle.page("press", "Shift+Tab")
    riddle.wait(f'{FOCUSED} === "Ask"', "Shift+Tab to come back to the call that had the keys")
    riddle.page("press", "Escape")
    riddle.wait(f"!{TOOLBAR}", "Esc to close the menu")
    assert riddle.js('document.activeElement === document.querySelector(".av-doc")') is True


def test_export_says_when_its_menu_is_open_and_tab_closes_it(riddle):
    riddle.open(1280, 900)
    riddle.wait('!!document.querySelector("#rd-setup button")', "the setup bar")
    assert riddle.js('[...document.querySelectorAll("#rd-setup button")].map((button) => button.getAttribute("aria-haspopup"))') == ["menu", None, "dialog"]
    assert riddle.js(EXPANDED) == ["false", None, "false"]
    riddle.page("press", "Tab")  # the page's first control
    assert riddle.js(FOCUSED) == "Export"
    for opens in ("Enter", "Space", "ArrowDown"):
        riddle.page("press", opens)
        riddle.wait('document.activeElement.getAttribute("role") === "menuitem"', f"{opens} to open the menu and move the keys into it")
        assert riddle.js(FOCUSED) == "Copy as Markdown"
        assert riddle.js(EXPANDED) == ["true", None, "false"]
        # The menu is called by its button's name, and the button says which menu it opened.
        assert riddle.js(f'document.getElementById({MENU}.getAttribute("aria-labelledby")).textContent') == "Export"
        assert riddle.js(f'document.querySelector("#rd-setup button").getAttribute("aria-controls") === {MENU}.id') is True
        riddle.page("press", "Escape")
        riddle.wait(f"!{MENU}", "Esc to close the menu")
        riddle.wait(f'{FOCUSED} === "Export"', "the keys back on Export")
        assert riddle.js(EXPANDED) == ["false", None, "false"]
    # A menu is no place Tab walks through: Tab closes it and goes on to the control after its button.
    riddle.page("press", "Enter")
    riddle.wait('document.activeElement.getAttribute("role") === "menuitem"', "the menu to open again")
    riddle.page("press", "Tab")
    riddle.wait(f"!{MENU}", "Tab to close the menu")
    riddle.wait(f'{FOCUSED} === "Theme"', "the keys on the control after Export")
    assert riddle.js(EXPANDED) == ["false", None, "false"]


def help_opened(riddle):
    """The page with one card, and the help's dialog opened from the keys."""
    riddle.say({"text": "Only on a sorted list.", "quote": "Binary search works on any list"})
    riddle.open(1280, 900)
    riddle.wait('!!document.querySelector("#rd-setup button") && !!document.querySelector(".rd-card")', "the page")
    for _ in range(3):
        riddle.page("press", "Tab")
    assert riddle.js('document.activeElement.getAttribute("aria-label")') == "How to use this page"
    riddle.page("press", "Enter")
    riddle.wait(f"!!{DIALOG}", "the dialog")
    riddle.wait(f"{DIALOG}.contains(document.activeElement)", "the keys inside the dialog")


def test_the_help_says_when_it_is_open_and_keeps_the_keys_until_it_closes(riddle):
    help_opened(riddle)
    assert riddle.js(FOCUSED) == "Close" and riddle.js(EXPANDED) == ["false", None, "true"]
    assert riddle.js(f'document.querySelector("#rd-setup button:last-of-type").getAttribute("aria-controls") === {DIALOG}.id') is True
    for press in ("Tab", "Tab", "Shift+Tab", "Shift+Tab", "Shift+Tab"):
        riddle.page("press", press)
        # The keys pass over a guard at the dialog's edge on their way round: where they rest is what counts.
        riddle.wait(f"{DIALOG}.contains(document.activeElement)", f"{press} to leave the keys in the dialog")
        assert riddle.js(FOCUSED) == "Close"
    riddle.page("press", "Escape")
    riddle.wait(f"!{DIALOG}", "Esc to close the dialog")
    riddle.wait('document.activeElement.getAttribute("aria-label") === "How to use this page"', "the keys back on the help button")
    assert riddle.js(EXPANDED) == ["false", None, "false"]


def test_while_the_help_is_open_a_reader_is_given_the_dialog_alone(riddle):
    help_opened(riddle)
    # What is behind a dialog that holds the keys is not in the tree a reader's software reads from: no
    # card, no control, no word of the note. The thoughts' region stays, empty, for what it says aloud.
    held = tree(riddle)
    assert [name for role, name in held if role == "button"] == ["Close"]
    assert [name for role, name in held if role == "heading"] == ["How to use this page", "Calls", "Thoughts", "Setup", "Drawings", "Export", "Keys"]
    behind = [found for found in held if found[0] not in ("button", "heading")]
    assert behind == [("complementary", "Thoughts")]
    assert riddle.js('[...document.querySelectorAll("#rd-setup, .av-doc, #rd-margin .rd-cards, #rd-bar")].map((part) => part.inert || part.getAttribute("aria-hidden"))') == ["true"] * 4
    riddle.page("press", "Escape")
    riddle.wait(f"!{DIALOG}", "Esc to close the dialog")
    assert ("article", "About “Binary search works on any list”") in tree(riddle)
