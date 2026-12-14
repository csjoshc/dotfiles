"""How a riddle note's page reads to someone who does not see it, in a real Chrome, wide and narrow:
what each control is called, what its pictures say in words, how it is laid out in regions and
headings, how its words stand out from what is behind them, and how large its controls are.

The page is read once a width, with a thought of every kind on it and each thing it opens over
itself opened in turn; a test then asks one question of what was read."""

import json

import pytest
from quality_support import BINARY, INDEX, P50, SKETCHES, every_kind, tree
from riddle_browser_support import AGENT_BROWSER

pytest_plugins = ("riddle_browser_support",)  # the fixtures: the built client, the server, the note in a browser
pytestmark = [pytest.mark.e2e, pytest.mark.skipif(not AGENT_BROWSER, reason="missing: agent-browser")]

# A wide window and a narrow one. The narrow one is short too, so the note is taller than it.
WINDOWS = {1280: 900, 375: 700}
WIDTHS = list(WINDOWS)
THEMES = ("light", "dark")
# The roles of the accessibility tree that are acted on, each of which is called something.
ACTED_ON = {"button", "link", "textbox", "menuitem", "combobox", "checkbox", "switch", "tab", "DisclosureTriangle"}
PASSAGE = {"kind": "passage", "quote": INDEX, "prefix": "", "suffix": "", "lines": "14"}
MENU_ITEMS = ["Copy as Markdown", "Copy as Markdown, with thoughts", "Download .md", "Download .md, with thoughts"]
NOTE_REGION = "The note. Arrow keys move between passages; Enter opens the calls for one."
# What the page holds besides its controls: pictures, cards, headings, and who spoke each line.
STRUCTURE = r"""(() => {
  const text = (el) => el.textContent.replace(/\s+/g, " ").trim();
  const thoughts = new Map(riddlePage.store.get().thoughts.map((thought) => [String(thought.id), thought]));
  const marks = document.querySelector("#rd-marks");
  return {
    images: [...document.querySelectorAll("#rd-setup img, #rd-margin img, #rd-bar img")].map((img) => img.getAttribute("alt")),
    charts: [...document.querySelectorAll("#rd-margin svg.rd-chart")].map((chart) => ({
      role: chart.getAttribute("role"), name: chart.getAttribute("aria-label"),
      drawn: [...chart.querySelectorAll("text")].map(text),
      rows: [...chart.closest("figure").querySelectorAll("table tr")].map((row) => [...row.children].map(text)),
    })),
    marks: {
      hidden: marks.getAttribute("aria-hidden"), count: marks.children.length, words: marks.textContent,
      named: [...marks.querySelectorAll("[role], [aria-label], [title], [tabindex], a, button")].length,
    },
    cards: [...document.querySelectorAll("#rd-margin .rd-card")].map((card) => ({
      tag: card.tagName, name: card.getAttribute("aria-label"), quote: thoughts.get(card.dataset.thought).quote,
      headings: [...card.querySelectorAll("h1, h2, h3, h4, h5, h6")].map((heading) => [heading.tagName, text(heading)]),
    })),
    lines: [...document.querySelectorAll("#rd-margin .rd-line")].map((line) => {
      const who = line.querySelector(".rd-who");
      return { line: text(line), who: text(who), first: line.firstChild === who,
        made: [getComputedStyle(who, "::before").content, getComputedStyle(who, "::after").content, getComputedStyle(line, "::before").content] };
    }),
  };
})()"""
# While a modal is open the page behind it is inert: only the modal's headings are read then.
HEADINGS = ('[...document.querySelectorAll("h1, h2, h3, h4, h5, h6")].filter((h) => rq.shown(h) && !h.closest("[aria-hidden=true]")'
            ' && (!document.querySelector("dialog[open]") || h.closest("dialog[open]"))).map((h) => Number(h.tagName[1]))')
# What was read, by the window's width.
READ: dict[int, dict] = {}

def in_each_theme(riddle, question):
    """What the page answers `question` in the light theme and in the dark one: the page is left light."""
    answers = {}
    for media in reversed(THEMES):
        riddle.page("set", "media", media)
        riddle.wait(f'matchMedia("(prefers-color-scheme: {media})").matches', f"the {media} theme")
        answers[media] = riddle.js(question)
    return answers


def read_page(riddle, width):
    """Everything the tests below ask about, read from the page at one width. `controls`, `tree` and
    `contrast` are by what was open when they were read: the page alone, Export's menu, the calls
    of a passage, the help's dialog, and the help's tooltip (its contrast alone)."""
    every_kind(riddle, width, WINDOWS[width])
    # The bar at its fullest: it points at a passage, and one draft waits.
    riddle.js(f'(riddlePage.store.send({{type: "target", target: {json.dumps(PASSAGE)}}}), true)')
    riddle.page("fill", "#rd-field", "Is this measured?")
    riddle.page("click", "#rd-bar .rd-bar-add")
    riddle.wait('document.querySelectorAll("#rd-bar li").length === 1', "the draft's row")
    riddle.js("(document.activeElement.blur(), scrollTo(0, 0), true)")
    # A cell shows only its last line: the sketches of a thread are read in the pane it opens, so the
    # page is read with the first thought's pane open.
    riddle.js('(() => { const one = riddlePage.store.get().thoughts.find((thought) => thought.messages.some((m) => m.sketch));'
              ' document.querySelector(`#rd-margin .rd-card[data-thought="${one.id}"] .rd-cell-open`).click(); return true })()')
    riddle.wait('!!document.querySelector("#rd-thread-pane .rd-sketch")', "the sketched thread's sketches")
    read: dict[str, dict] = {"controls": {}, "tree": {}, "contrast": {}, "headings": {}, "outline": {}}

    def note(state, within):
        read["controls"][state] = [found for found in riddle.js("rq.all()") if state == "page" or found["where"] == state]
        read["tree"][state] = tree(riddle)
        # The tree as the browser writes it out: a landmark that takes no press has no ref of its own there.
        read["outline"][state] = riddle.page("snapshot")["snapshot"]
        read["headings"][state] = riddle.js(HEADINGS)
        read["contrast"][state] = in_each_theme(riddle, f"rq.contrasts({json.dumps(within)})")

    note("page", "#rd-setup, #rd-margin, #rd-bar")
    read["structure"] = riddle.js(STRUCTURE)
    riddle.page("find", "role", "button", "click", "--name", "Export", "--exact")
    riddle.wait('document.querySelectorAll("[role=menu] [role=menuitem]").length === 4', "Export's menu")
    note("menu", "[role=menu]")
    riddle.page("press", "Escape")
    riddle.wait('!document.querySelector("[role=menu]")', "Export's menu to close")
    riddle.js('(document.querySelector(".av-doc").focus(), true)')
    # The note's first block is its front matter, which offers no passage to act on: the visit starts
    # at the first block of words, as a reader tabbing to the note and pressing an arrow does.
    riddle.page("press", "ArrowDown")
    riddle.page("press", "Enter")
    riddle.wait('document.activeElement.closest("#rd-menu [role=toolbar]") !== null', "the calls of a passage")
    note("calls", "#rd-menu")
    riddle.page("press", "Escape")
    riddle.wait('!document.querySelector("#rd-menu [role=toolbar]")', "the calls to close")
    riddle.page("click", "#av-help")
    riddle.wait('!!document.querySelector("dialog[open]")', "the help's dialog")
    note("dialog", "dialog[open]")
    riddle.page("press", "Escape")
    riddle.wait('!document.querySelector("dialog[open]")', "the dialog to close")
    return read


@pytest.fixture()
def page_at(request):
    """page_at(width): what `read_page` read at that width. The page is opened by the first test that asks."""

    def at(width):
        if width not in READ:
            READ[width] = read_page(request.getfixturevalue("riddle"), width)
        return READ[width]

    return at


def too_faint(read, media, shared):
    """The words that do not stand out enough in a theme, of the controls av has not styled yet or of the rest."""
    # Words were measured in every state: the page, and each of the three things it opens over itself.
    assert [state for state, found in read["contrast"].items() if not found[media]] == [] and len(read["contrast"]) == 4
    found = [one for state in read["contrast"].values() for one in state[media]]
    faint = [one for one in found if one["shared"] is shared and not one["disabled"] and one["ratio"] < one["needs"]]
    return sorted({f"{one['what']} at {one['ratio']}:1, needs {one['needs']}:1" for one in faint})


@pytest.mark.parametrize("width", WIDTHS[:1])
def test_every_control_has_a_name_a_reader_is_told(page_at, width):
    read = page_at(width)
    # Each thing the page opens was open when it was read: the menu's four items, the three calls and Close.
    opened = {state: [found["name"] for found in read["controls"][state]] for state in ("menu", "calls", "dialog")}
    assert set(MENU_ITEMS) <= set(opened["menu"]) and opened["calls"] == ["Riddle this", "Ask", "Draw"]
    assert "Close" in opened["dialog"]
    nameless = [found["what"] for state in read["controls"].values() for found in state if not found["name"]]
    assert not nameless, "\n".join(nameless)
    # And the browser's own tree of the page agrees: nothing that is acted on is there without a name.
    for state, held in read["tree"].items():
        assert [role for role, name in held if role in ACTED_ON and not name.strip()] == [], state
    names = {name for role, name in read["tree"]["page"] if role == "button"}
    assert {"Export", "Help and keys", "Back to the whole note", "Remove draft", "Add", "Send 1"} <= names
    assert any(name.startswith("Switch to ") for name in names), names
    assert ("textbox", "Message") in read["tree"]["page"] and ("main", NOTE_REGION) in read["tree"]["page"]


@pytest.mark.parametrize("width", WIDTHS)
def test_every_image_says_in_words_what_it_shows(page_at, width):
    held = page_at(width)["structure"]
    assert held["images"] == ["Each word has a list of notes."]  # the drawing's step, by its caption
    charts = {chart["name"]: chart for chart in held["charts"]}
    assert list(charts) == ["Bar chart: p50 latency", "Line chart", "Pie chart", "Dot chart"]
    assert {chart["role"] for chart in charts.values()} == {"img"}



@pytest.mark.parametrize("width", WIDTHS)
def test_every_number_of_a_chart_is_in_the_table_under_it(page_at, width):
    charts = page_at(width)["structure"]["charts"]
    sent = [sketch for sketch in SKETCHES if sketch["kind"] == "chart"]
    assert len(charts) == len(sent) == 4
    for chart, sketch in zip(charts, sent, strict=True):
        assert [row[0] for row in chart["rows"]] == [point["label"] for point in sketch["points"]], chart["name"]
        amounts = " ".join(row[1] for row in chart["rows"])
        assert chart["drawn"] and all(number in amounts for number in chart["drawn"]), (chart["name"], chart["drawn"], amounts)



@pytest.mark.parametrize("width", WIDTHS)
def test_the_marks_tell_a_reader_nothing(page_at, width):
    marks = page_at(width)["structure"]["marks"]
    assert marks["count"] >= 2  # the two open thoughts on a passage are marked
    assert marks == {"hidden": "true", "count": marks["count"], "words": "", "named": 0}



@pytest.mark.parametrize("width", WIDTHS)
def test_the_setup_the_note_the_thoughts_and_the_bar_are_named_regions(page_at, width):
    regions = [found for found in page_at(width)["tree"]["page"] if found[0] in ("banner", "main", "complementary", "contentinfo")]
    # The banner is the shell's one header, which holds the setup bar: it takes no press, so it is read
    # from the tree as the browser writes it out.
    assert regions == [("main", NOTE_REGION), ("complementary", "Thoughts"), ("contentinfo", "Message")]
    assert '- banner "Page header"' in page_at(width)["outline"]["page"]



@pytest.mark.parametrize("width", WIDTHS)
def test_each_card_is_an_article_named_for_its_passage(page_at, width):
    read = page_at(width)
    cards = read["structure"]["cards"]
    # Beside the note, the card on the whole note is at the top of the margin; under it, it comes last.
    quotes = [P50, BINARY, INDEX]
    quotes = [None, *quotes] if width >= 1000 else [*quotes, None]
    assert [card["quote"] for card in cards] == quotes
    assert [card["name"] for card in cards] == [f"About “{quote}”" if quote else "About the whole note" for quote in quotes]
    for card in cards:
        assert card["tag"] == "ARTICLE" and card["headings"] == [["H2", card["name"]]]
    assert [name for role, name in read["tree"]["page"] if role == "article"] == [card["name"] for card in cards]



@pytest.mark.parametrize("width", WIDTHS)
def test_the_headings_go_down_one_level_at_a_time(page_at, width):
    headings = page_at(width)["headings"]
    assert headings["page"] == [1, 2, 2, 2, 2, 2]  # the note's title, a card each, and the open thread
    assert headings["dialog"] == [2, 3, 3, 3, 3, 3, 3, 3]  # the help's title, then its sections
    for state, levels in headings.items():
        assert all(below - above <= 1 for above, below in zip(levels, levels[1:], strict=False)), (state, levels)



@pytest.mark.parametrize("width", WIDTHS)
def test_who_spoke_a_line_is_a_word_of_the_line(page_at, width):
    lines = page_at(width)["structure"]["lines"]
    # One line a cell, its last message: the whole note's card is first beside the note and last under
    # it, and the sketched thread's every message is read in its open pane at the end.
    cells = ["You", "riddle", "riddle", "You"] if width >= 1000 else ["riddle", "riddle", "You", "You"]
    assert [line["who"] for line in lines] == cells + ["riddle"] * 8
    for line in lines:
        # The word is the line's own first text, and no stylesheet writes anything before or after it.
        assert line["first"] and line["line"].startswith(f"{line['who']}: "), line
        assert line["made"] == ["none", "none", "none"], line



@pytest.mark.parametrize("media", ["light", "dark"])
@pytest.mark.parametrize("width", WIDTHS)
def test_the_pages_words_stand_out_from_what_is_behind_them(page_at, width, media):
    faint = too_faint(page_at(width), media, shared=False)
    assert not faint, "\n".join(faint)



@pytest.mark.parametrize("media", THEMES)
@pytest.mark.parametrize("width", WIDTHS)
def test_the_controls_av_has_not_styled_yet_stand_out_too(page_at, width, media):
    read = page_at(width)
    assert any(one["shared"] for one in read["contrast"]["page"][media])
    faint = too_faint(read, media, shared=True)
    assert not faint, "\n".join(faint)



@pytest.mark.parametrize("width", WIDTHS)
def test_every_control_is_24_px_wide_and_high_at_least(page_at, width):
    found = [one for state in page_at(width)["controls"].values() for one in state]
    small = sorted({f"{one['what']} is {round(one['width'])} by {round(one['height'])}" for one in found if min(one["width"], one["height"]) < 24})
    assert not small, "\n".join(small)



def test_a_drawing_with_no_steps_says_in_words_that_it_is_there(riddle):
    drawing = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 200 80"><title>Two lists crossed</title><rect x="10" y="10" width="60" height="20" fill="var(--wash)"/></svg>'
    riddle.say({"text": "As a picture.", "quote": INDEX, "sketch": {"kind": "drawing", "svg": drawing}})
    riddle.open(1280, 900)
    # The sketch is read in the thread pane the cell opens, not in the collapsed cell.
    riddle.js('document.querySelector("#rd-margin .rd-card .rd-cell-open").click()')
    riddle.wait('document.querySelector("#rd-thread-pane img")?.naturalWidth > 0', "the drawing's image")
    alt, words = riddle.js('[document.querySelector("#rd-thread-pane img").getAttribute("alt"), document.querySelector("#rd-thread-pane .rd-sketch").innerText.trim()]')
    assert (alt or "").strip() or words, "the image has no alt and no words beside it"
    # An image has no number in the snapshot's list of what can be acted on, so the tree's own text is read.
    assert f'image "{alt}"' in riddle.page("snapshot")["snapshot"]



def test_two_amounts_of_a_chart_that_differ_are_written_differently(riddle):
    close = {"kind": "chart", "type": "bar", "title": "Share of slow queries", "points": [{"label": "before", "value": 0.11}, {"label": "after", "value": 0.14}]}
    riddle.say({"text": "It got worse.", "quote": P50, "sketch": close})
    riddle.open(1280, 900)
    riddle.js('document.querySelector("#rd-margin .rd-card .rd-cell-open").click()')
    riddle.wait('!!document.querySelector("#rd-thread-pane table")', "the chart's table")
    amounts = riddle.js('[...document.querySelectorAll("#rd-thread-pane table td")].map((cell) => cell.textContent)')
    assert len(amounts) == 2 and amounts[0] != amounts[1], amounts
    assert amounts == ["0.11", "0.14"]

