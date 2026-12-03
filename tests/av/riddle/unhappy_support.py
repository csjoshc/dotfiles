"""What the riddle page's unhappy journeys share: av's sentences word for word, what a test reads off the
page and off the note's files, and the ways a test puts something in the page's way.

A test file takes the fixtures with `pytest_plugins = ("riddle_browser_support",)` and imports the rest by name.
"""

import json
import urllib.parse
import urllib.request
from collections.abc import Sequence
from html import escape
from types import SimpleNamespace
from typing import Any

from avlib import deliver, threads
from journey_support import held as sent_said
from riddle_browser_support import wait_for

# What the `riddle` fixture hands a test: the note, its thoughts file, the browser and the agent's acts.
Riddle = SimpleNamespace

FIELD = "#rd-field"
ADD = "#rd-bar .rd-bar-add"
SEND = '#rd-bar [data-variant="primary"]'
ROWS = '#rd-bar ul[aria-label="Drafts"] li'
CARD = "#rd-margin .rd-card"
STORE = "riddlePage.store.get()"
MENU_OPEN = '!!document.querySelector("#rd-menu [role=toolbar]")'

# Three passages of the fixture's note.
P50 = "p50 latency dropped from 180 ms to 120 ms"
BINARY = "Binary search works on any list"
INDEX = "the inverted index answers a two-word query"
SHOWN = f'document.querySelectorAll("{CARD}").length'  # how many cards the margin shows

# av's sentences, as words.js and the views make them. No agent has a test's note open.
UNANSWERED = "No answer came. Your drafts are kept: send again, and nothing is filed twice."
TARGET_GONE = "The thought you were replying to is gone. Your next message is on the whole note."
TEXT_OVER = "This message is over 10,000 characters. Shorten it."
QUOTE_OVER = "This passage is over 3,000 characters. Select less."
FULL = "This turn is full: it holds 50 drafts. Send them or remove one, then add this one."
NOT_BUILT = "The riddle layout is not built: run dt up av-runtime."

# Every POST the page makes from here on is listed in `window.posts` as [route, body], and goes on as it was.
WATCH_POSTS = """(() => {
  const real = window.fetch;
  window.posts = [];
  window.fetch = (address, sent) => {
    if (sent?.method === "POST") window.posts.push([String(address).split("/").at(-1), JSON.parse(sent.body)]);
    return real(address, sent);
  };
  return true;
})()"""
# The first POST to `route` reaches the server, and its answer reaches the page only when the test calls
# `release`. `window.held` counts the POSTs to that route, the held one and every one after it.
HOLD_ANSWER = """((route) => {
  const real = window.fetch;
  window.held = 0;
  window.fetch = (address, sent) => {
    const asked = real(address, sent);
    if (!String(address).endsWith(route)) return asked;
    window.held += 1;
    return window.held > 1 ? asked : new Promise((go) => { window.release = () => go(asked); });
  };
  return true;
})(%s)"""
# A POST to `route` reaches the server, which answers it, and the answer is lost on its way back.
LOSE_ANSWER = """((route) => {
  const real = window.fetch;
  window.lost = 0;
  window.fetch = (address, sent) => {
    const asked = real(address, sent);
    if (!String(address).endsWith(route) || window.lost) return asked;
    window.lost += 1;
    return asked.then((answer) => answer.text()).then(() => { throw new TypeError("the connection was reset"); });
  };
  return true;
})(%s)"""
# Every call of alert is listed and shows nothing: one made by text of riddle's would be the text running.
WATCH_ALERTS = "(window.alerts = [], window.alert = (...said) => { window.alerts.push(said); }, true)"

# Whether nothing reaches past the window: the page itself, and each card and each part of one that is not inside a scroller.
INSIDE = """(() => {
  const past = (part) => part.getBoundingClientRect().right > innerWidth + 0.5;
  const scrolled = (part) => { for (let up = part.parentElement; up; up = up.parentElement) if (up.scrollWidth > up.clientWidth && getComputedStyle(up).overflowX !== "visible") return true; return false; };
  const out = [...document.querySelectorAll("#rd-margin *, #rd-bar *, #rd-setup *")].filter((part) => part instanceof HTMLElement && past(part) && !scrolled(part));
  return { page: document.documentElement.scrollWidth <= innerWidth, out: out.map((part) => part.className || part.tagName) };
})()"""
# The pairs of cards whose boxes share any point.
OVERLAPS = f"""(() => {{
  const boxes = [...document.querySelectorAll("{CARD}")].map((card) => [card.dataset.thought, card.getBoundingClientRect()]);
  const meet = (one, other) => one.left < other.right && other.left < one.right && one.top < other.bottom && other.top < one.bottom;
  return boxes.flatMap(([id, box], at) => boxes.slice(at + 1).filter(([, other]) => meet(box, other)).map(([other]) => [id, other]));
}})()"""
# How far the marks of a thought are from the boxes of a range the test makes over the same words.
MARKED = """((quote, id) => {
  const walk = document.createTreeWalker(document.querySelector(".av-doc"), NodeFilter.SHOW_TEXT);
  for (let node = walk.nextNode(); node; node = walk.nextNode()) {
    const at = node.data.indexOf(quote);
    if (at < 0) continue;
    const range = document.createRange();
    range.setStart(node, at);
    range.setEnd(node, at + quote.length);
    const words = range.getBoundingClientRect();
    const marks = [...document.querySelectorAll(`.rd-mark[data-thought="${id}"]`)].map((mark) => mark.getBoundingClientRect());
    if (!marks.length) return null;
    const left = Math.min(...marks.map((box) => box.left)), right = Math.max(...marks.map((box) => box.right));
    return Math.max(Math.abs(left - words.left), Math.abs(right - words.right));
  }
  return null;
})(%s, %d)"""


# Whether the page's event stream is open: the shell hands on what the stream sends first, who answers.
HEARS = f"{STORE}.agentConnected !== null"


def opened(riddle: Riddle, width: int = 1280, height: int = 900, hears: bool = True) -> None:
    """The note's page with its first read of the thoughts done and its event stream open, so that what
    is written next reaches it: an event sent before the stream opened is sent to no one. `hears` is
    False for a test that keeps the stream from opening."""
    riddle.open(width, height)
    riddle.wait(f"{STORE}.setup !== null && ({HEARS} || {json.dumps(not hears)})", "the note's thoughts to be read")


def thought_shown(riddle: Riddle, hears: bool = True) -> int:
    """The agent's one thought, under a passage, on the open page. Answers the thought's id."""
    made = riddle.say({"text": "Only on a sorted list.", "quote": BINARY})["thought"]
    opened(riddle, hears=hears)
    riddle.wait(f"{SHOWN} === 1", "the thought's card")
    return made


def held(riddle: Riddle, name: str) -> Any:
    """One value of the page's store."""
    return riddle.js(f"{STORE}.{name}")


def each(riddle: Riddle, selector: str, read: str = "part.innerText") -> list[Any]:
    """What `read`, an expression on `part`, answers for every element of a selector."""
    return riddle.js(f"[...document.querySelectorAll({json.dumps(selector)})].map((part) => {read})")


def line(riddle: Riddle, role: str, region: str = "#rd-bar") -> str:
    """The words of a region's alert or status line, "" when it shows none."""
    return " ".join("".join(each(riddle, f'{region} [role="{role}"]', "part.textContent")).split())


def listed(riddle: Riddle) -> list[str]:
    """What each draft's row says."""
    return each(riddle, ROWS, "part.firstChild.textContent")


def typed(riddle: Riddle) -> str:
    return riddle.js(f"document.querySelector({json.dumps(FIELD)}).value")


def add(riddle: Riddle, text: str) -> None:
    riddle.page("fill", FIELD, text)
    riddle.page("click", ADD)


def put(riddle: Riddle, text: str) -> None:
    """Puts `text` in the bar's field at once, as a paste does: a long text typed a key at a time takes minutes."""
    field = f"document.querySelector({json.dumps(FIELD)})"
    riddle.js(f'({field}.value = {json.dumps(text)}, {field}.dispatchEvent(new Event("input", {{ bubbles: true }})))')


def labels(riddle: Riddle, within: str = CARD) -> list[str]:
    """What each button of a region says."""
    return each(riddle, f"{within} button", "part.textContent")


def cards(riddle: Riddle) -> list[list[str]]:
    """Each card's lines as the owner reads them, in the page's order."""
    return each(riddle, CARD, '[...part.querySelectorAll(".rd-line")].map((said) => said.textContent)')


def filed(riddle: Riddle) -> list[tuple[str, str, str | None, str]]:
    """Every message the thoughts file holds, as (who, text, request, state of its thought)."""
    thoughts = riddle.stored()["thoughts"]
    return [(said["by"], said["text"], said.get("request"), thought["state"]) for thought in thoughts for said in thought["messages"]]


def asked(riddle: Riddle) -> list[str]:
    """The id of every request the note's thread holds: what the agent is sent."""
    return list(threads.Thread(deliver.canonical(str(riddle.note))).requests)


def sent(riddle: Riddle, count: int) -> None:
    """Waits for a turn's answer and checks the page says that many were filed."""
    said = sent_said(count)
    riddle.wait(f"!{STORE}.sending && {STORE}.status === {json.dumps(said)}", f"the turn of {count} to be answered")
    assert line(riddle, "status") == said


def select(riddle: Riddle, words: str, after: str = "") -> None:
    """Select `words` of the note and release the mouse on them, as a drag over them ends: their first
    occurrence, or with `after` the first one that follows those words in its paragraph."""
    done = riddle.js(f"""(() => {{
      const walk = document.createTreeWalker(document.querySelector(".av-doc"), NodeFilter.SHOW_TEXT)
      for (let node = walk.nextNode(); node; node = walk.nextNode()) {{
        const from = node.data.indexOf({json.dumps(after)})
        const at = from < 0 ? -1 : node.data.indexOf({json.dumps(words)}, from + {json.dumps(after)}.length)
        if (at < 0) continue
        const range = document.createRange()
        range.setStart(node, at)
        range.setEnd(node, at + {json.dumps(words)}.length)
        getSelection().removeAllRanges()
        getSelection().addRange(range)
        node.parentElement.dispatchEvent(new MouseEvent("mouseup", {{ bubbles: true }}))
        return true
      }}
      return false
    }})()""")
    assert done, f"the note does not show {words!r}"


def call(riddle: Riddle, name: str) -> None:
    """Click one call of the open menu, by its label."""
    riddle.wait(MENU_OPEN, "the menu to open")
    at = each(riddle, "#rd-menu [role=toolbar] button", "part.textContent").index(name) + 1
    riddle.page("click", f"#rd-menu [role=toolbar] button:nth-of-type({at})")


def press(riddle: Riddle, label: str, within: str = "#rd-margin") -> None:
    """A real click on the one button of that name in a region.

    By selector, so the press is one command. A move, a down and an up are three, and a live event
    that redraws the page between them moves the button out from under the pointer: the up then
    lands on what was behind it and the click never reaches the button. Agent-browser drags the
    element into view, refuses a covered one, and fails rather than clicking what covers it.
    """
    found = riddle.js(
        f"(() => {{ const button = [...document.querySelectorAll({json.dumps(within + ' button')})]"
        f".find((one) => one.textContent === {json.dumps(label)});"
        f" if (!button) return false; button.scrollIntoView({{ block: 'center' }});"
        f" button.setAttribute('data-press', ''); return true; }})()"
    )
    assert found, f"no {label!r} button in {within}"
    marked = f"{within} button[data-press]"
    try:
        riddle.page("click", marked)
    finally:
        riddle.js(f"document.querySelector({json.dumps(marked)})?.removeAttribute('data-press')")


# The two ends of a text an element shows, as points of the window just inside its first and last characters.
ENDS = """((part) => {
  const range = document.createRange();
  range.selectNodeContents(part);
  const boxes = [...range.getClientRects()].filter((box) => box.width && box.height);
  const first = boxes[0], last = boxes.at(-1);
  return [[first.left + 1, first.top + first.height / 2], [last.right - 1, last.top + last.height / 2]];
})(document.querySelector(%s))"""
# Notes when the selection last changed: the menu reads a selection once it has been still for 300 ms.
WATCH_SELECTION = '(window.changedAt = performance.now(), document.addEventListener("selectionchange", () => { window.changedAt = performance.now(); }), true)'


def drag(riddle: Riddle, start: Sequence[float], end: Sequence[float]) -> None:
    """A drag of the mouse from one point of the window to another, as a selection is made."""
    riddle.page("mouse", "move", *(str(round(at)) for at in start))
    riddle.page("mouse", "down")
    riddle.page("mouse", "move", *(str(round(at)) for at in end))
    riddle.page("mouse", "up")


def settled(riddle: Riddle) -> None:
    """Waits until the selection has been still for longer than the menu waits before it reads one."""
    riddle.wait("performance.now() - window.changedAt > 700", "the selection to be still")


def touched(riddle: Riddle, shows: str, what: str) -> None:
    """Touches the note until the page `shows` something: the server's watch records a new page's file at
    its first look, up to a second after the page was made, and tells of a change only after that."""

    def shown() -> Any:
        try:  # a page that is loading again has no document to ask
            return riddle.js(shows)
        except AssertionError:
            return False

    def heard() -> Any:
        riddle.note.touch()
        return wait_for(shown, what, seconds=2, fail=False)

    wait_for(heard, what, seconds=30)


def elsewhere(riddle: Riddle, thought: int, act: str) -> dict[str, Any]:
    """A press on a thought from another window of the same page: posted as a browser posts it, and heard
    by the test's page over its event stream alone."""
    address = f"{riddle.url.split('?')[0].rstrip('/')}/thought"
    origin = "http://" + urllib.parse.urlsplit(address).netloc
    request = urllib.request.Request(
        address, data=json.dumps({"id": thought, "act": act}).encode(),
        headers={"Content-Type": "application/json", "Origin": origin, "Sec-Fetch-Site": "same-origin"},
    )
    with urllib.request.urlopen(request, timeout=5) as answer:
        return json.loads(answer.read())


def stopped(server: SimpleNamespace) -> None:
    """Stops the test's server and leaves it stopped; `server.restart()` starts it again. The fixture
    offers the two only together, so its own stop is taken from where restart holds it."""
    names = server.restart.__code__.co_freevars
    assert "stop" in names, "the server fixture's restart no longer holds a stop of its own"
    server.restart.__closure__[names.index("stop")].cell_contents()


def mark_document(riddle: Riddle) -> None:
    """Marks the document that is loaded now, so a reload is told by the mark being gone."""
    riddle.js("(window.loadedBefore = true)")


def reloaded(riddle: Riddle, what: str = "the page to load again", seconds: int = 40) -> None:
    """Waits until the page marked by `mark_document` was replaced and the layout read its thoughts again."""

    def again() -> Any:
        try:  # while the page is being replaced there is no document to ask
            return riddle.js(f"window.loadedBefore !== true && !!window.riddlePage && {STORE}.setup !== null")
        except AssertionError:
            return False

    wait_for(again, what, seconds=seconds)


def reload(riddle: Riddle) -> None:
    """Loads the page again, as the owner's reload does, and waits for its layout and thoughts."""
    mark_document(riddle)
    riddle.page("reload")
    reloaded(riddle)


def thrown(riddle: Riddle) -> list[Any]:
    """The errors the page threw and nothing caught, as the browser lists them."""
    return riddle.page("errors").get("errors", [])


def drawing(captions: Sequence[str]) -> dict[str, str]:
    """A drawing of one box a step, each with its caption, written as XML writes any text."""
    boxes = "".join(
        f'<rect data-step="{step}" data-caption="{escape(caption)}" x="{step * 10}" y="10" width="8" height="20" fill="var(--wash)"/>'
        for step, caption in enumerate(captions, 1)
    )
    return {"kind": "drawing", "svg": f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 200 80">{boxes}</svg>'}


def stepped(riddle: Riddle, holds: str, times: int) -> None:
    """Presses Next of the sketch that holds what a selector names, that many times, each press a turn of the page's own."""
    for _ in range(times):
        riddle.js(f'[...document.querySelectorAll("{CARD} .rd-sketch:has({holds}) button")].find((button) => button.textContent === "Next").click() ?? true')
