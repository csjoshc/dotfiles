"""A rendered markdown doc in a real Chrome: its passages, lines, layout, marks and theme. Every test
names with `# browser reason:` the one assertion a component or route test cannot make."""

import shutil
import struct
import urllib.parse
import zlib
from pathlib import Path

import pytest
from avlib import deliver, threads
from browser_support import (
    html_page,
    shows,
    wait_for,
)
from page_support import (
    about,
    add_comment,
    after_characters,
    box_is_open,
    comment_mode,
    comment_on,
    drafts,
    drag,
    passage_on,
    picking,
    send_comment,
    send_drafts,
)

pytestmark = pytest.mark.e2e


@pytest.mark.skipif(not shutil.which("cmark-gfm"), reason="missing: cmark-gfm")
def test_two_comments_drafted_on_a_doc_reach_the_session_as_one_message(show, page, inbox, tmp_path):
    # browser reason: two real double-clicks in the rendered doc are filed as two selections
    # red-first: exempt preservation; it passed on the client inlined by pages.py and must pass on av/client
    doc = tmp_path / "plan.md"
    doc.write_text("# Plan\n\nShip the `alpha` step first.\n\nThen review the **beta** step.\n")
    subject = deliver.canonical(str(doc))
    session, received = inbox
    page.goto(show(doc, **session))
    comment_mode(page)

    comment_on(page, ".av-doc code", "rename this step")
    comment_on(page, ".av-doc strong", "say who reviews")
    assert len(drafts(page)) == 2
    assert threads.Thread(subject).requests == {}, "a draft is not filed until Send"
    page.locator("#av-drafts .av-send-all").click()
    wait_for(lambda: drafts(page) == [], "the drafts to clear once the server took them")

    filed = list(threads.Thread(subject).requests.values())
    assert [(r.kind, r.args["selection"], r.text) for r in filed] == [
        ("comment", "alpha", "rename this step"),
        ("comment", "beta", "say who reviews"),
    ]
    [message] = received()
    for request in filed:
        assert f"Request {request.id}" in message and request.text in message


@pytest.mark.skipif(not shutil.which("cmark-gfm"), reason="missing: cmark-gfm")
def test_a_comment_on_a_doc_names_the_lines_of_the_file_its_passage_is_in(show, page, inbox, tmp_path):
    # browser reason: real drags across rendered paragraphs map back to the file's lines
    doc = tmp_path / "plan.md"
    doc.write_text(
        "---\ntitle: plan\n---\n# Plan\n\nShip the `alpha` step first,\nthen the rest.\n\nThen review the **beta** step.\n"
    )
    session, received = inbox
    page.goto(show(doc, **session))
    comment_mode(page)
    first, second = ".av-doc p", ".av-doc p + p"  # the paragraph on lines 6 and 7 of the file, and the one on line 9

    comment_on(page, f"{first} code", "rename this step")
    drag(page, after_characters(page, first, 4), after_characters(page, ".av-doc strong", 2))
    add_comment(page, "merge these two")
    # A selection that only reaches the start of the next paragraph holds none of its text.
    drag(page, after_characters(page, first, 4), after_characters(page, second, 0))
    add_comment(page, "shorten this")
    # Nor does one that starts where the heading's text ends hold any of the heading, on line 4.
    drag(page, after_characters(page, ".av-doc h1", 4), after_characters(page, first, 4))
    add_comment(page, "start here")
    filed = send_drafts(page, deliver.canonical(str(doc)))

    assert [(request.text, request.args.get("lines")) for request in filed] == [
        ("rename this step", "6-7"),
        ("merge these two", "6-9"),
        ("shorten this", "6-7"),
        ("start here", "6-7"),
    ]
    [message] = received()
    assert message.count('lines: "6-7"') == 3 and 'lines: "6-9"' in message


@pytest.mark.skipif(not shutil.which("cmark-gfm"), reason="missing: cmark-gfm")
def test_a_passage_that_runs_into_a_footnote_names_its_lines_in_the_order_of_the_file(show, page, tmp_path):
    # browser reason: a drag from a paragraph into a footnote names lines in the file's order
    # A footnote is shown at the end of the page, below a paragraph that the file has after it.
    doc = tmp_path / "notes.md"
    doc.write_text("# Head\n\nFirst para with a note[^n].\n\n[^n]: The note text.\n\nLast para.\n")
    page.goto(show(doc))
    comment_mode(page)

    drag(page, after_characters(page, ".av-doc > p + p", 2), after_characters(page, ".av-doc .footnotes p", 6))
    filed = send_comment(page, doc, "is the note still right")

    assert filed.args["selection"].startswith("st para.") and filed.args.get("lines") == "5-7"


def png(width: int, height: int) -> bytes:
    """A grey image of that size: an image in a doc needs a box of its own to be clicked."""

    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    rows = (b"\x00" + b"\x80" * width) * height  # each row: no filter, then one grey byte a pixel
    header = struct.pack(">IIBBBBB", width, height, 8, 0, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b"")


@pytest.fixture()
def chart_doc(show, page, tmp_path):
    """An open markdown doc with a word in bold and an image, and enough text below them to scroll: the file."""
    # Its own directory: the watcher follows everything beside the doc, and tmp_path holds the server's state.
    notes = tmp_path / "notes"
    notes.mkdir()
    (notes / "chart.png").write_bytes(png(240, 120))
    more = "\n\n".join(f"Step {n} is still to be written." for n in range(60))
    (notes / "plan.md").write_text(
        f"# Sales\n\nShip the **alpha** step first.\n\n![Sales by month](asset/chart.png)\n\n{more}\n"
    )
    page.goto(show(notes / "plan.md"))
    comment_mode(page)
    return notes / "plan.md"


@pytest.mark.skipif(not shutil.which("cmark-gfm"), reason="missing: cmark-gfm")
def test_a_click_on_an_image_in_a_markdown_doc_files_an_element_request(page, chart_doc):
    # browser reason: a real click on a rendered image is an element request
    page.locator(".av-doc img").click()
    filed = send_comment(page, chart_doc, "use the wide chart")
    assert (filed.kind, filed.text) == ("element", "use the wide chart")
    # An image has no text: it is found by its place under the doc, and known by its alt text.
    observed = {name: filed.args[name] for name in ("geometry", "snippet")}
    assert observed["geometry"] and observed["snippet"].startswith("<img")
    assert {name: value for name, value in filed.args.items() if name not in observed} == {
        "selector": "main.av-doc > p:nth-of-type(2) > img",
        "tag": "img",
        "role": "img",
        "name": "Sales by month",
        "path": "main.av-doc > p > img",
        "heading": "Sales",
        "inside": 'main "Sales"',
    }


@pytest.mark.skipif(not shutil.which("cmark-gfm"), reason="missing: cmark-gfm")
def test_the_comment_toggle_turns_picking_back_on_for_a_markdown_doc(page, chart_doc):
    # browser reason: the toggle decides whether a real click on the doc picks
    assert picking(page)
    page.keyboard.press("Escape")
    assert not picking(page)
    page.locator(".av-doc img").click()
    assert not box_is_open(page)

    page.locator("#av-pick").click()
    assert picking(page)
    page.locator(".av-doc img").click()
    assert about(page) == "Sales by month"


# Which targets of the doc a mark for a draft lies over: its edges are within a pixel of the target's.
MARKED = """(() => {
  const edges = ["left", "top", "right", "bottom"]
  const marks = [...document.querySelectorAll(".av-marks .av-draft")].map((mark) => mark.getBoundingClientRect())
  const marked = (selector) => {
    const target = document.querySelector(selector).getBoundingClientRect()
    return marks.some((mark) => edges.every((edge) => Math.abs(mark[edge] - target[edge]) <= 1))
  }
  return { marks: marks.length, passage: marked(".av-doc strong"), image: marked(".av-doc img") }
})()"""


@pytest.mark.skipif(not shutil.which("cmark-gfm"), reason="missing: cmark-gfm")
def test_a_drafted_target_is_highlighted_until_its_draft_is_removed_or_sent(page, chart_doc):
    # browser reason: the marks lie over the targets' painted rectangles, and follow a scroll
    def marked():
        return page.evaluate(MARKED)

    assert marked() == {"marks": 0, "passage": False, "image": False}
    comment_on(page, ".av-doc strong", "say which release")
    assert marked() == {"marks": 1, "passage": True, "image": False}
    page.locator(".av-doc img").click()
    add_comment(page, "use the wide chart")
    both = {"marks": 2, "passage": True, "image": True}
    assert marked() == both
    # The page stays open and is scrolled: each mark is still over its target.
    page.evaluate("window.scrollBy(0, 60)")
    wait_for(lambda: page.evaluate("window.scrollY") == 60, "the doc to scroll")
    wait_for(lambda: marked() == both, f"both marks to follow their targets: {marked()}")

    # A draft a reload brings back is listed, and not marked: where its target was is not kept.
    page.reload()
    wait_for(lambda: len(drafts(page)) == 2, "both drafts to be listed again")
    assert marked() == {"marks": 0, "passage": False, "image": False}
    comment_mode(page)
    for _ in range(2):
        page.locator("#av-drafts .av-drop").first.click()
    assert drafts(page) == []

    comment_on(page, ".av-doc strong", "say which release")
    page.locator(".av-doc img").click()
    add_comment(page, "use the wide chart")
    assert marked() == both
    # Removing the draft on the passage takes its mark away, and leaves the other.
    page.locator("#av-drafts li:first-child .av-drop").click()
    assert [found for found in drafts(page) if "say which release" in found] == []
    assert marked() == {"marks": 1, "passage": False, "image": True}
    # Sending the draft on the image takes the last mark away.
    page.locator("#av-drafts .av-send-all").click()
    wait_for(lambda: drafts(page) == [], "the drafts to clear once the server took them")
    assert marked() == {"marks": 0, "passage": False, "image": False}
    [filed] = threads.Thread(deliver.canonical(str(chart_doc))).requests.values()
    assert (filed.kind, filed.args["tag"]) == ("element", "img")


@pytest.mark.skipif(not shutil.which("cmark-gfm"), reason="missing: cmark-gfm")
def test_a_passage_over_the_cap_is_cut_to_the_cap(show, page, tmp_path):
    # browser reason: a real drag over a paragraph far past the cap is cut to it
    # red-first: exempt preservation; the shell cut a passage at this length before, with the number written
    # in it. The number now comes from the page, and a shell that does not cut fails here.
    # Every word differs, so a cut that kept some other part of the paragraph would show.
    paragraph = " ".join(f"word{n:03}" for n in range(90))
    assert len(paragraph) > 500
    doc = tmp_path / "long.md"
    doc.write_text(f"# Long\n\n{paragraph}\n")
    page.goto(show(doc))
    comment_mode(page)
    # A drag from the paragraph's first character to past its last selects all of it.
    box = page.locator(".av-doc p").bounding_box()
    drag(page, (box["x"] + 1, box["y"] + 5), (box["x"] + box["width"] - 1, box["y"] + box["height"] - 5))
    # The server refuses a passage over the cap and never shortens one, so only the shell can have cut it.
    assert send_comment(page, doc, "split this up").args["selection"] == paragraph[:500]


@pytest.fixture()
def marker_twice(show, page, tmp_path):
    """An open doc of two paragraphs that differ in one word, each with the word "marker" in bold. Its text
    is the two lines with a line break after each, the way cmark-gfm writes blocks."""
    doc = tmp_path / "twice.md"
    doc.write_text("Before one **marker** after one.\n\nBefore two **marker** after two.\n")
    page.goto(show(doc))
    comment_mode(page)
    return doc


@pytest.mark.skipif(not shutil.which("cmark-gfm"), reason="missing: cmark-gfm")
def test_a_comment_on_the_second_occurrence_carries_its_own_context(page, marker_twice):
    # browser reason: the second rendered occurrence carries the text before and after it
    page.locator(".av-doc p:nth-of-type(2) strong").dblclick()
    assert send_comment(page, marker_twice, "which marker is this").args == {
        "selection": "marker",
        "prefix": "Before one marker after one.\nBefore two ",
        "suffix": " after two.\n",
        "lines": "3",
    }


@pytest.mark.skipif(not shutil.which("cmark-gfm"), reason="missing: cmark-gfm")
def test_a_selection_across_two_paragraphs_carries_text_before_and_after(page, marker_twice):
    # browser reason: a real drag from mid-word to mid-word carries its prefix and suffix
    # From between "mar" and "ker" in the first paragraph to the same place in the second.
    first, second = (after_characters(page, f".av-doc p:nth-of-type({n}) strong", 3) for n in (1, 2))
    drag(page, first, second)
    assert send_comment(page, marker_twice, "join these two").args == {
        "selection": "ker after one.\nBefore two mar",
        "prefix": "Before one mar",
        "suffix": "ker after two.\n",
        "lines": "1-3",
    }


@pytest.mark.skipif(not shutil.which("cmark-gfm"), reason="missing: cmark-gfm")
def test_the_comment_box_of_a_doc_follows_what_the_user_points_at(show, page, tmp_path):
    # browser reason: the box sits below the pointer over the word it is about
    doc = tmp_path / "plan.md"
    doc.write_text("# Plan\n\nShip the `alpha` step first.\n\nThen review the **beta** step.\n")
    page.goto(show(doc))
    comment_mode(page)
    # The lower word first: the box opens below the pointer, and would lie over a word under it.
    page.locator(".av-doc strong").dblclick()
    wait_for(lambda: box_is_open(page), "the comment box to open")
    assert about(page) == "beta"
    page.locator("#av-comment textarea").press_sequentially("say who reviews")

    # A doc's text is the shell's own, and so is a selection in it: a new one starts a new comment.
    page.locator(".av-doc code").dblclick()
    assert about(page) == "alpha"
    assert page.locator("#av-comment textarea").input_value() == ""
    filed = send_comment(page, doc, "rename this step")
    assert (filed.kind, filed.args["selection"], filed.text) == ("comment", "alpha", "rename this step")


# What the browser computed for the fixture doc, in pixels.
# The four sides of a box run top, right, bottom, left.
LAYOUT = """(() => {
  const doc = document.querySelector(".av-doc")
  const sides = ["top", "right", "bottom", "left"]
  const style = (element, property) => getComputedStyle(element).getPropertyValue(property)
  const px = (element, property) => parseFloat(style(element, property))
  // The width of a border that is drawn as a solid line, and 0 for any other.
  const solid = (element, side) =>
    style(element, `border-${side}-style`) === "solid" ? px(element, `border-${side}-width`) : 0
  const each = (selector, read) =>
    [...doc.querySelectorAll(selector)].map((element) => [element.tagName, read(element)])
  return {
    rules: each("h1, h2", (heading) => solid(heading, "bottom")),
    cells: each("th, td", (cell) => sides.map((side) => solid(cell, side))),
    code: each("pre", (block) => sides.map((side) => px(block, `padding-${side}`))),
    limit: px(doc, "max-width") || 0,  // no limit computes to "none"
    room: innerWidth - document.querySelector("#av-panel").getBoundingClientRect().width,
    widest: Math.max(...[...doc.children].map((block) => block.getBoundingClientRect().width)),
  }
})()"""


@pytest.mark.skipif(not shutil.which("cmark-gfm"), reason="missing: cmark-gfm")
def test_a_markdown_doc_is_laid_out_like_github(show, page):
    # browser reason: computed paint: the rules, borders, padding and content limit as laid out
    page.goto(show(Path(__file__).parents[1] / "fixtures/markdown-elements.md"))
    comment_mode(page)
    page.set_viewport_size({"width": 1800, "height": 1000})
    seen = page.evaluate(LAYOUT)
    assert [tag for tag, _ in seen["rules"]] == ["H1", "H2", "H2"]
    assert all(rule > 0 for _, rule in seen["rules"]), f"a solid rule under each heading: {seen['rules']}"
    assert {tag for tag, _ in seen["cells"]} == {"TH", "TD"}
    assert all(min(borders) > 0 for _, borders in seen["cells"]), f"a border on every side: {seen['cells']}"
    [(_, padding)] = seen["code"]
    assert min(padding) > 0, f"padding on every side of the code block: {padding}"
    # The window has more room for the doc than its limit, and no block is wider than the limit.
    assert 0 < seen["limit"] < seen["room"], f"a content limit narrower than the window: {seen}"
    assert 0 < seen["widest"] <= seen["limit"], f"the content stays within the limit: {seen}"


GROUND = "getComputedStyle(document.body).backgroundColor"


@pytest.mark.skipif(not shutil.which("cmark-gfm"), reason="missing: cmark-gfm")
def test_the_theme_toggle_turns_a_doc_light_or_dark_and_a_reload_keeps_the_choice(show, page, tmp_path):
    # browser reason: the painted background changes with the theme and follows emulated dark mode
    doc = tmp_path / "plan.md"
    doc.write_text("# Plan\n\nShip it.\n")
    page.emulate_media(color_scheme="dark")
    page.goto(show(doc))

    def shown():
        root = "document.documentElement.dataset"
        seen = page.evaluate(f"[{root}.avTheme ?? '', {root}.avShown, {GROUND}]")
        return seen + [page.locator("#av-theme").get_attribute("aria-label")]

    # No choice yet: the page follows the system, and the button names where a press leads.
    _, _, dark_ground, _ = start = shown()
    assert start[:2] == ["", "dark"] and start[3] == "Switch to light theme"
    page.locator("#av-theme").click()
    chosen, showing, light_ground, label = shown()
    assert (chosen, showing, label) == ("light", "light", "Switch to dark theme")
    assert light_ground != dark_ground
    page.reload()
    assert wait_for(lambda: shown()[:3] == ["light", "light", light_ground], "the reload to keep the light theme")
    # Back on the system's own setting the choice is forgotten: the page follows the system again.
    page.locator("#av-theme").click()
    assert shown()[:3] == ["", "dark", dark_ground]
    page.emulate_media(color_scheme="light")
    assert wait_for(lambda: shown()[1:3] == ["light", light_ground], "the page to follow the system to light")


def test_the_theme_toggle_tells_a_framed_page_and_a_page_that_loads_later(page, opened):
    # browser reason: the framed page is told the theme as it loads and when it changes
    # A page av wrote takes its colours from `data-av-theme` on its root; this one shows what its root says.
    says = """const say = () => { state.textContent = "theme " + (document.documentElement.dataset.avTheme ?? "system") }
      new MutationObserver(say).observe(document.documentElement, { attributes: true })
      say()"""
    page.emulate_media(color_scheme="dark")
    opened(*shows(0, says))
    assert wait_for(lambda: passage_on(page, 0), "the page to report a selection") == "theme system"
    page.locator("#av-theme").click()
    wait_for(lambda: passage_on(page, 0) == "theme light", "the framed page to be told the theme")
    assert page.evaluate('document.querySelector(".av-frame").style.colorScheme') == "light"
    # A reload loads the frame anew: the bridge is told the kept choice as it reports ready.
    page.reload()
    wait_for(lambda: passage_on(page, 0) == "theme light", "the reloaded page to be told the theme")
    page.locator("#av-theme").click()
    wait_for(lambda: passage_on(page, 0) == "theme system", "the framed page to follow the system again")


@pytest.mark.skipif(not shutil.which("cmark-gfm"), reason="missing: cmark-gfm")
def test_a_theme_chosen_on_one_page_shows_on_a_page_of_another_origin(show, page, tmp_path):
    # browser reason: a choice made on one origin's page reaches a page on another
    doc, site = tmp_path / "plan.md", tmp_path / "site"
    doc.write_text("# Plan\n\nShip it.\n")
    site.mkdir()
    # A page av wrote takes its colours from `data-av-theme` on its root; this one shows what its root says.
    says = """const say = () => { state.textContent = "theme " + (document.documentElement.dataset.avTheme ?? "system") }
      new MutationObserver(say).observe(document.documentElement, { attributes: true })
      say()"""
    (site / "report.html").write_text(html_page(*shows(0, says)))
    doc_url, report_url = show(doc), show(site / "report.html")
    # Two origins, so no store of the browser is shared by the two pages.
    assert urllib.parse.urlsplit(doc_url).hostname != urllib.parse.urlsplit(report_url).hostname

    def shell_shows():
        root = "document.documentElement.dataset"
        frame = 'document.querySelector(".av-frame")?.style.colorScheme ?? ""'
        return page.evaluate(f"[{root}.avTheme ?? '', {root}.avShown, {frame}, {GROUND}]")

    page.emulate_media(color_scheme="dark")
    page.goto(doc_url)
    _, _, _, dark_ground = start = shell_shows()
    assert start[:3] == ["", "dark", ""]
    page.locator("#av-theme").click()
    chosen, showing, _, light_ground = shell_shows()
    assert (chosen, showing) == ("light", "light") and light_ground != dark_ground
    # The page on its own hostname, opened after the choice: its shell and its frame are light, with the system on dark.
    page.goto(report_url)
    wait_for(lambda: passage_on(page, 0) == "theme light", "the framed page to be told the theme")
    assert shell_shows() == ["light", "light", "light", light_ground]
    page.reload()
    wait_for(lambda: passage_on(page, 0) == "theme light", "the reloaded page to be told the theme")
    assert shell_shows() == ["light", "light", "light", light_ground]
    # Forgotten there, the choice is gone for the doc too: both follow the system again.
    page.locator("#av-theme").click()
    wait_for(lambda: passage_on(page, 0) == "theme system", "the framed page to follow the system again")
    page.goto(doc_url)
    assert wait_for(lambda: shell_shows() == ["", "dark", "", dark_ground], "the doc to follow the system")
