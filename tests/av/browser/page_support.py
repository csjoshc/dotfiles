"""What the Playwright tests of this directory share: one real Chrome, one page and context per test.

`browser_support.py` holds the helpers that drive a page through agent-browser, whose calls are
sentences (`page("click", ...)`); these are the same steps on Playwright's own page object, so they
live here rather than there. A fixture that must be one per session (the browser) or that the test
files share (`opened`, `report_page`) is in `tests/av/browser/conftest.py`, never imported.
"""

import json
from pathlib import Path

from avlib import deliver, threads
from browser_support import BELOW, WIDTH, at, wait_for
from playwright.sync_api import Page

MARCH, APRIL = 1, 2  # the rows of the report page that hold a month


def box_is_open(page: Page) -> bool:
    return page.locator("#av-comment").is_visible()


def about(page: Page) -> str:
    """What the open comment box says the comment is about, as the user reads it there."""
    assert page.locator("#av-comment .av-about").is_visible()
    return page.locator("#av-comment .av-about").inner_text()


def add_comment(page: Page, text: str) -> None:
    """Draft a comment on what is selected."""
    # A selection in a framed page reaches the shell as a message, a moment after the mouse is released.
    wait_for(lambda: box_is_open(page), "the comment box to open")
    page.locator("#av-comment textarea").fill(text)
    page.locator("#av-comment .av-add").click()


def comment_on(page: Page, selector: str, text: str) -> None:
    """Select the word under an inline element of a doc, as a double-click does, and draft a comment on it."""
    page.locator(selector).dblclick()
    add_comment(page, text)


def select_row(page: Page, row: int) -> None:
    """Select all the text on one row of a test page: a drag from inside its first letter to past its last."""
    drag(page, at(row, 1), at(row, WIDTH - 1))


def comment_on_row(page: Page, row: int, text: str) -> None:
    """Select the text on one row of a test page and draft a comment on it."""
    select_row(page, row)
    add_comment(page, text)


def drafts(page: Page) -> list[str]:
    return page.evaluate('[...document.querySelectorAll("#av-drafts li")].map((li) => li.innerText)')


def select_row_again(page: Page, row: int) -> None:
    """Select a row of a test page that may be selected already. A click on nothing drops that selection first:
    a drag that starts on selected text moves the text, and selects nothing."""
    click_at(page, at(BELOW, 1))
    select_row(page, row)


def passage_on(page: Page, row: int) -> str | None:
    """The passage a framed page reports when one of its rows is selected, or None when it reports nothing: its
    bridge is not there, or not yet. A test cannot read inside the frame, so it reads what the shell lists for
    a draft on the selection, and removes the draft again. The comment box is closed before and after, and
    the Comment toggle is left as it was: a selection is reported only while it is on."""
    was_on = picking(page)
    comment_mode(page)
    try:
        select_row_again(page, row)
        if not wait_for(lambda: box_is_open(page), "the comment box to open", seconds=2, fail=False):
            return None
        add_comment(page, "read back")
        last = "#av-drafts li:last-child"
        quoted = page.evaluate(f'document.querySelector("{last} .av-quote").textContent')
        page.locator(f"{last} .av-drop").click()
        return quoted[1:-1]  # the list shows the passage in quotation marks
    finally:
        comment_mode(page, was_on)


def click_at(page: Page, point: tuple[float, float]) -> None:
    """Click at one (x, y) of the viewport: the way to a link or a button of a framed page."""
    page.mouse.move(*point)
    page.mouse.down()
    page.mouse.up()


def pick(page: Page, point: tuple[float, float]) -> None:
    """Click one point of a framed page so that the click opens the comment box. A page's bridge is ready a
    moment after the page shows, and a click before that is the page's own: it is made again."""

    def opened_by_a_click() -> bool:
        click_at(page, point)
        return wait_for(lambda: box_is_open(page), "the comment box to open", seconds=1, fail=False)

    wait_for(opened_by_a_click, "a click on the page to open the comment box")


def stays_closed(page: Page) -> bool:
    """Whether the comment box is still closed a second on: long enough for a message of the frame to arrive."""
    return wait_for(lambda: box_is_open(page), "the comment box to open", seconds=1, fail=False) is None


def picking(page: Page) -> bool:
    """Whether the panel's Comment toggle shows on: while it does, a click on the page points at an element."""
    return page.locator("#av-pick").get_attribute("aria-pressed") == "true"


def comment_mode(page: Page, on: bool = True) -> None:
    """Turn the Comment toggle on, or off: what the user does with `c` before pointing at what a comment is about.
    `passage_on` reads the mode back to restore it, so the press is not done until the toggle shows it"""
    if picking(page) != on:
        page.locator("#av-pick").click()
        wait_for(lambda: picking(page) == on, f"the Comment toggle to turn {'on' if on else 'off'}")


def store_drafts(page: Page, count: int) -> None:
    """Leave `count` drafts in the page's own store, each a copy of the one draft it holds now, and reload so
    the drafts list holds them: a turn's worth of comments made by hand would take a minute. The reload opens
    the page in normal use, so comment mode is turned on again for the comments that follow."""
    script = f"""(() => {{
      const key = Object.keys(sessionStorage).find((name) => name.startsWith("av-drafts:"))
      const [draft] = JSON.parse(sessionStorage.getItem(key))
      const copies = Array.from({{ length: {count} }}, (_, n) => ({{ ...draft, text: `comment ${{n + 1}}` }}))
      sessionStorage.setItem(key, JSON.stringify(copies))
    }})()"""
    page.evaluate(script)
    page.reload()
    wait_for(lambda: len(drafts(page)) == count, f"{count} drafts to be listed")
    comment_mode(page)


def drag(page: Page, start: tuple[float, float], end: tuple[float, float]) -> None:
    """Press the mouse at one (x, y) of the viewport and release it at another."""
    page.mouse.move(*start)
    page.mouse.down()
    page.mouse.move(*end)
    page.mouse.up()


def after_characters(page: Page, selector: str, count: int) -> list[float]:
    """The point in the viewport just after the first `count` characters of an element's text."""
    script = f"""(() => {{
      const text = document.querySelector({json.dumps(selector)}).firstChild
      const upTo = document.createRange()
      upTo.setStart(text, 0)
      upTo.setEnd(text, {count})
      const box = upTo.getBoundingClientRect()
      return [box.right, box.top + box.height / 2]
    }})()"""
    return page.evaluate(script)


def send_drafts(page: Page, subject: str) -> list[threads.Request]:
    """Press Send, and return the requests the thread of `subject` then holds, in the order they were filed."""
    page.locator("#av-drafts .av-send-all").click()
    wait_for(lambda: drafts(page) == [], "the drafts to clear once the server took them")
    return list(threads.Thread(subject).requests.values())


def send_comment(page: Page, doc: str | Path, text: str) -> threads.Request:
    """Comment on what is selected, press Send, and return the one request the journal then holds."""
    add_comment(page, text)
    [filed] = send_drafts(page, deliver.canonical(str(doc)))
    return filed
