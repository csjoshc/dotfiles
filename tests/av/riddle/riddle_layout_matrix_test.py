"""Where everything on a riddle note's page stands, in a real Chrome, at eight window widths and in
both themes: a note of 40 paragraphs with 8 thoughts, three of them folded and four with a sketch.

The page is opened once a width and measured in each theme (`measure`); a test then asks one question
of the measurements. A length is in CSS pixels, down the page unless it says the window."""

import json

import pytest
from browser_support import AGENT_BROWSER, wait_for
from quality_support import CHART, COMPARE, FLOW, SKETCHES, STACK, audit, long_note, passage

pytest_plugins = ("browser_support",)  # the fixtures: the built client, the server, the note in a browser
pytestmark = [pytest.mark.e2e, pytest.mark.skipif(not AGENT_BROWSER, reason="missing: agent-browser")]

WIDTHS = [320, 375, 768, 999, 1000, 1024, 1280, 1920]
THEMES = ("light", "dark")
HEIGHT = 800
# From this width the thoughts stand beside the note; under it they follow it.
WIDE = 1000
# The paragraphs the thoughts are on, in the order riddle says them: with more than five open, the
# oldest three are folded. Two pairs are on neighbouring paragraphs, and the last three end the note.
SAID = {2: None, 9: None, 14: None, 3: None, 15: COMPARE, 38: CHART, 39: FLOW, 40: STACK}
IN_ORDER = [passage(number) for number in sorted(SAID)]
EDGES = ("left", "right", "top", "bottom")
MENU = 'document.querySelector("#rd-menu [role=toolbar]")'
# What was measured, by the window's width and then by theme.
MEASURED: dict[int, dict[str, dict]] = {}

# Where the cards and their passages stand, and what reaches past the window's sides.
STANDING = r"""(() => {
  const doc = document.querySelector(".av-doc");
  const startOf = (quote) => {
    const walk = document.createTreeWalker(doc, NodeFilter.SHOW_TEXT);
    while (walk.nextNode()) {
      const at = walk.currentNode.data.indexOf(quote);
      if (at < 0) continue;
      const range = document.createRange();
      range.setStart(walk.currentNode, at);
      range.setEnd(walk.currentNode, at + quote.length);
      return range.getClientRects()[0].top + scrollY;
    }
    return null;
  };
  const quotes = new Map(riddlePage.store.get().thoughts.map((thought) => [String(thought.id), thought.quote]));
  const blocks = [...doc.querySelectorAll("[data-sourcepos]")];
  return {
    theme: getComputedStyle(document.documentElement).colorScheme,
    window: innerWidth, page: document.documentElement.scrollWidth, body: document.body.scrollWidth, outside: rq.outside(),
    note: { right: doc.getBoundingClientRect().right, end: blocks.at(-1).getBoundingClientRect().bottom + scrollY },
    cards: [...document.querySelectorAll("#rd-margin .rd-card")].map((card) => {
      const box = card.getBoundingClientRect();
      const quote = quotes.get(card.dataset.thought);
      return { quote, left: box.left, right: box.right, top: box.top + scrollY, bottom: box.bottom + scrollY, passage: startOf(quote) };
    }),
  };
})()"""
# The page scrolled to its end: where the note's last block, the last card and the two fixed parts are in the window.
AT_THE_END = r"""(async () => {
  scrollTo(0, document.documentElement.scrollHeight);
  await new Promise(requestAnimationFrame);
  const bottom = (el) => el.getBoundingClientRect().bottom;
  const head = document.querySelector("#rd-setup").getBoundingClientRect();
  return {
    reached: Math.abs(scrollY + innerHeight - document.documentElement.scrollHeight) < 2,
    block: bottom([...document.querySelectorAll(".av-doc [data-sourcepos]")].at(-1)),
    card: Math.max(...[...document.querySelectorAll("#rd-margin .rd-card")].map(bottom)),
    bar: document.querySelector("#rd-bar").getBoundingClientRect().top, header: [head.top, head.bottom],
  };
})()"""
# Each control of the margin in turn is brought just inside the window, behind a fixed part, and is
# then given the keys, which scrolls the page for it by the rule Tab scrolls it by. Answers those
# that are still under the part with the keys.
KEYS_BEHIND = r"""(async (part) => {
  const controls = [...document.querySelectorAll("#rd-margin button:not(:disabled), #rd-margin summary")].filter(rq.shown);
  const furthest = document.documentElement.scrollHeight - innerHeight;
  const covered = [];
  let tried = 0;
  for (const control of controls) {
    document.activeElement.blur();
    const box = control.getBoundingClientRect();
    const to = part === "the setup header" ? box.top + scrollY - 4 : box.bottom + scrollY + 4 - innerHeight;
    if (to < 0 || to > furthest) continue;
    scrollTo(0, to);
    await new Promise(requestAnimationFrame);
    if (rq.about(control).under !== part) continue;
    tried += 1;
    control.focus();
    await new Promise(requestAnimationFrame);
    if (rq.about(control).under) covered.push(rq.what(control));
  }
  return { tried, covered };
})"""
# Selects a word of the note by one edge of the window, as a drag over it ends: the first or the last
# word of a line for the sides, and for the top and the bottom a word of the line that is just clear
# of the setup header or of the bar.
SELECT_BY = r"""((edge) => {
  const paragraph = [...document.querySelectorAll(".av-doc p")][20];
  const head = document.querySelector("#rd-setup").getBoundingClientRect().bottom;
  const bar = document.querySelector("#rd-bar").getBoundingClientRect().top;
  const box = paragraph.getBoundingClientRect();
  scrollBy(0, edge === "top" ? box.top - head - 2 : edge === "bottom" ? box.bottom - bar + 2 : box.top - innerHeight / 2);
  const text = paragraph.firstChild;
  const words = [...text.data.matchAll(/\S+/g)].map((found) => {
    const range = document.createRange();
    range.setStart(text, found.index);
    range.setEnd(text, found.index + found[0].length);
    return range;
  });
  const side = (range) => range.getBoundingClientRect()[edge === "right" ? "right" : "left"];
  const by = { left: (one, other) => side(one) - side(other), right: (one, other) => side(other) - side(one) };
  const word = edge === "top" ? words[0] : edge === "bottom" ? words.at(-1) : words.toSorted(by[edge])[0];
  getSelection().removeAllRanges();
  getSelection().addRange(word);
  paragraph.dispatchEvent(new MouseEvent("mouseup", { bubbles: true }));
  const at = word.getBoundingClientRect();
  return { left: at.left, right: at.right, top: at.top, bottom: at.bottom };
})"""
# Where the menu is in the window, the window's size, and whether the menu is what a press at its middle meets.
BOX = f"""(() => {{
  const box = {MENU}.getBoundingClientRect();
  const met = document.elementFromPoint((box.left + box.right) / 2, (box.top + box.bottom) / 2);
  return {{ left: box.left, right: box.right, top: box.top, bottom: box.bottom, wide: document.documentElement.clientWidth, high: innerHeight, met: {MENU}.contains(met) }};
}})()"""
# What the page holds when a selection opened no menu, for the failure to say.
NO_MENU = """({ selected: getSelection().toString(), anchor: getSelection().anchorNode?.parentElement?.localName ?? null,
  loads: performance.getEntriesByType("navigation").map((load) => load.type), audited: typeof rq, status: riddlePage.store.get().status,
  drawn: riddlePage.store.get().drawn, keys: document.activeElement.localName, scrolled: Math.round(scrollY), errors: window.thrown ?? null,
  alerts: [...document.querySelectorAll("[role=alert]")].map((alert) => alert.textContent) })"""
COVERED = (
    "bug: a control of a card that takes the keys while it is just inside the window's top stays under the setup"
    " header at every width; the page should scroll it clear, as it does under the message bar (the root has a"
    " scroll-padding-bottom for the bar and no scroll-padding-top for the header)"
)
HEADER_LEAVES = (
    "bug: on a wide window, beside a note shorter than its column of cards, the setup header scrolls out of the"
    " window once the page is scrolled past the note's end (it is sticky inside the body, which ends where the note"
    " ends, while the cards are positioned past it); it should stay at the window's top"
)


def selected(riddle, edge, media):
    """A word by one edge of the window, selected, with its menu open: where the word is in the window.

    Once in some two hundred selections a script made here, no menu opened, and what was in the way was
    not found. So the words are selected a second time, as an owner would, and only a second miss
    fails, saying what the page held."""
    for _ in range(2):
        word = riddle.js(f"{SELECT_BY}({json.dumps(edge)})")
        if wait_for(lambda: riddle.js(f"!!{MENU}"), "the menu", seconds=5, fail=False):
            return word
        held = riddle.js(NO_MENU)
        riddle.js("(getSelection().removeAllRanges(), true)")
    raise AssertionError(f"twice no menu opened for a selection by the window's {edge} in the {media} theme: {held}")


def measure(riddle, width):
    """The page at one width, measured in each theme: `standing` and `end` as the scripts above answer
    them, `keys` by fixed part, and `menus` by the edge of the window the selection was made at."""
    riddle.note.write_text(long_note(40))
    for number, sketch in SAID.items():
        riddle.say({"text": f"Has anyone measured {passage(number)}?", "quote": passage(number), **({"sketch": sketch} if sketch else {})})
    measured: dict[str, dict] = {}
    for media in THEMES:
        riddle.page("set", "media", media)
        if not measured:
            riddle.open(width, HEIGHT)
            riddle.wait('document.querySelectorAll("#rd-margin .rd-card").length === 8 && !!document.querySelector("#rd-setup button")', "the eight cards")
            audit(riddle)
            riddle.js('(window.thrown = [], addEventListener("error", (failed) => window.thrown.push(String(failed.message))), true)')
        riddle.wait(f'matchMedia("(prefers-color-scheme: {media})").matches', f"the {media} theme")
        riddle.js("(scrollTo(0, 0), getSelection().removeAllRanges(), true)")
        found = {"standing": riddle.js(STANDING), "end": riddle.js(AT_THE_END), "menus": {}}
        found["keys"] = {part: riddle.js(f"{KEYS_BEHIND}({json.dumps(part)})") for part in ("the setup header", "the message bar")}
        for edge in EDGES:
            found["menus"][edge] = {"word": selected(riddle, edge, media), "menu": riddle.js(BOX)}
            riddle.js("(getSelection().removeAllRanges(), true)")
            riddle.wait(f"!{MENU}", "the menu to close")
        measured[media] = found
    return measured


@pytest.fixture()
def measured(request):
    """measured(width, media): what `measure` found. The page is opened by the first test that asks for a width."""

    def at(width, media):
        if width not in MEASURED:
            MEASURED[width] = measure(request.getfixturevalue("riddle"), width)
        return MEASURED[width][media]

    return at


matrix = pytest.mark.parametrize(("width", "media"), [(width, media) for width in WIDTHS for media in THEMES])


@matrix
def test_nothing_is_wider_than_the_window(measured, width, media):
    standing = measured(width, media)["standing"]
    assert standing["theme"] == media and standing["window"] == width
    assert (standing["page"], standing["body"]) == (width, width)
    assert standing["outside"] == []


@matrix
def test_no_two_cards_overlap(measured, width, media):
    cards = measured(width, media)["standing"]["cards"]
    assert len(cards) == 8
    for at, one in enumerate(cards):
        for other in cards[at + 1:]:
            apart = one["bottom"] <= other["top"] or other["bottom"] <= one["top"] or one["right"] <= other["left"] or other["right"] <= one["left"]
            assert apart, (one, other)


@matrix
def test_the_cards_follow_their_passages_down_the_page(measured, width, media):
    standing = measured(width, media)["standing"]
    cards = standing["cards"]
    assert [card["quote"] for card in cards] == IN_ORDER
    assert [card["top"] for card in cards] == sorted(card["top"] for card in cards)
    if width < WIDE:
        # Narrow: every card is under the note's last block.
        assert all(card["top"] >= standing["note"]["end"] for card in cards)
        return
    above = 0
    for card in cards:
        # Wide: beside the note, level with its passage's first line, or right under the card above when that is in the way.
        assert card["left"] >= standing["note"]["right"], card
        assert card["passage"] - 12 <= card["top"] <= max(card["passage"], above + 16) + 12, (card, above)
        above = card["bottom"]


@matrix
def test_the_end_of_the_page_scrolls_clear_of_the_bar(measured, width, media):
    end = measured(width, media)["end"]
    assert end["reached"] is True
    assert end["block"] <= end["bar"] and end["card"] <= end["bar"], end


@matrix
def test_the_message_bar_does_not_cover_a_control_that_takes_the_keys(measured, width, media):
    keys = measured(width, media)["keys"]["the message bar"]
    assert keys["tried"] >= 8 and keys["covered"] == [], keys


@pytest.mark.xfail(strict=True, reason=COVERED)
@matrix
def test_the_setup_header_does_not_cover_a_control_that_takes_the_keys(measured, width, media):
    keys = measured(width, media)["keys"]["the setup header"]
    assert keys["tried"] >= 8 and keys["covered"] == [], keys


@matrix
def test_the_setup_header_is_at_the_windows_top_at_the_pages_end(measured, width, media):
    top, bottom = measured(width, media)["end"]["header"]
    assert top == 0 and bottom > 24, (top, bottom)


@pytest.mark.parametrize("edge", EDGES)
@matrix
def test_the_menu_of_a_selection_by_an_edge_of_the_window_stays_inside_it(measured, width, media, edge):
    found = measured(width, media)["menus"][edge]
    word, menu = found["word"], found["menu"]
    # The word was where the test meant it: by that edge, and in view.
    assert 0 <= word["left"] and word["right"] <= menu["wide"] and 0 <= word["top"] and word["bottom"] <= menu["high"], word
    assert 0 <= menu["left"] and menu["right"] <= menu["wide"], menu
    assert 0 <= menu["top"] and menu["bottom"] <= menu["high"], menu
    assert menu["top"] >= word["bottom"]  # under the words it is about
    assert menu["met"] is True  # and over whatever else is there, the bar included


@pytest.mark.parametrize("width", [375, pytest.param(1280, marks=pytest.mark.xfail(strict=True, reason=HEADER_LEAVES))])
def test_beside_a_short_note_a_long_column_of_cards_keeps_the_setup_header_in_view(riddle, width):
    # The fixture's note is four paragraphs; one card with seven sketches is longer than two windows.
    made = riddle.say({"text": "The middle moved.", "quote": "p50 latency dropped", "sketch": SKETCHES[0]})["thought"]
    for sketch in SKETCHES[1:-1]:  # every kind but the drawing, whose image would load late and move the end
        riddle.reply(made, {"text": "And so.", "sketch": sketch})
    riddle.page("set", "media", "light")
    riddle.open(width, HEIGHT)
    riddle.wait('document.querySelectorAll("#rd-margin .rd-sketch").length === 7 && !!document.querySelector("#rd-setup button")', "the card's seven sketches")
    assert riddle.js("document.documentElement.scrollHeight > 2 * innerHeight") is True
    assert riddle.js('document.querySelector("#rd-setup").getBoundingClientRect().top') == 0
    end = riddle.js(AT_THE_END)
    assert end["reached"] is True and end["card"] <= end["bar"], end
    assert end["header"][0] == 0, f"the setup header is at {end['header']} of the window at the page's end"
