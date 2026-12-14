"""What the whole-page journeys of a riddle note share: the owner's hand on the page (a drag over words, a
call from the menu, the bar, a press on a card), what a test reads back from the page, the thoughts file and
the note's thread, a second browser, and a stand-in for the agent that reads a delivery as the riddle skill
says and answers with the `av thought` command. No model runs."""

import json
import os
import re
import subprocess
import sys
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from avlib import deliver, threads
from browser_support import until
from riddle_browser_support import AGENT_BROWSER, NOTE, api_show, drag, wait_for

# The `riddle` fixture of riddle_browser_support: the note, its thoughts file, the browser and the agent's acts.
Page = SimpleNamespace
AV = Path(__file__).resolve().parents[3] / "av/av.py"
STORE = "riddlePage.store.get()"
FIELD = "#rd-field"
SEND = '#rd-bar button[data-variant="primary"]'
MENU_OPEN = 'document.querySelectorAll("#rd-menu [role=toolbar] button").length === 3'
# What a waiting card says while no agent has the note open, as these journeys have it.
WAITING = "Waiting — no agent connected"
WORDS_GONE = "These words are no longer in the note"
# Passages of riddle_browser_support's note, and the buttons of a card on one.
P50 = "p50 latency dropped from 180 ms to 120 ms"
BINARY = "Binary search works on any list"
INDEX = "the inverted index answers a two-word query"
CACHE = "cache results per query or per user"
ON_A_PASSAGE = ["show", "Reply", "Resolve", "Dismiss"]
# That note with twenty-five paragraphs before its third and as many after: its third is far from both ends.
_FILLER = ["\n\n".join(f"Paragraph {n} of the {part} is here to make the note long." for n in range(1, 26)) for part in ("first", "second")]
LONG_NOTE = NOTE.replace("I can't picture", f"{_FILLER[0]}\n\nI can't picture").replace("We could cache", f"{_FILLER[1]}\n\nWe could cache")
NO_THOUGHTS = "No thoughts yet. Select a passage, or write below."

# The range of some words of the note as it is drawn now, handed to a function of the page with the element
# the words are in. Measured here, not by the page's own script.
_PASSAGE = """(() => {
  const words = %s
  const walk = document.createTreeWalker(document.querySelector(".av-doc"), NodeFilter.SHOW_TEXT)
  for (let node = walk.nextNode(); node; node = walk.nextNode()) {
    const at = node.data.indexOf(words)
    if (at < 0) continue
    const range = document.createRange()
    range.setStart(node, at)
    range.setEnd(node, at + words.length)
    return (%s)(range, node.parentElement)
  }
  return null
})()"""
_LINES = "(range) => [...range.getClientRects()].filter((box) => box.width && box.height).map((box) => [box.left, box.top, box.right, box.bottom])"
_MARKED = """(range) => {
  const edges = (box) => [box.left, box.top, box.right, box.bottom]
  const lines = [...range.getClientRects()].filter((box) => box.width && box.height).map(edges)
  const marks = [...document.querySelectorAll('.rd-mark[data-thought="%d"]')].map((mark) => edges(mark.getBoundingClientRect()))
  marks.sort((one, other) => one[1] - other[1])
  return lines.length > 0 && marks.length === lines.length && lines.every((line, at) => line.every((edge, side) => Math.abs(edge - marks[at][side]) <= 3))
}"""
_CARDS = """[...document.querySelectorAll("#rd-margin .rd-card")].map((card) => ({
  id: Number(card.dataset.thought),
  about: card.querySelector(".rd-about").textContent,
  states: [...card.querySelectorAll(".rd-states span")].map((state) => state.textContent),
  lines: [...card.querySelectorAll(".rd-line")].map((line) => line.textContent),
  buttons: [...card.querySelectorAll(".rd-acts button")].map((button) => button.textContent),
  top: card.getBoundingClientRect().top,
}))"""



def held(count: int) -> str:
    """av's sentence for a turn of `count` messages sent while no agent has the note open, word for word."""
    if count == 1:
        return "Sent. It's answered when an agent opens this note."
    return f"Sent {count}. They're answered when an agent opens this note."

def start(riddle: Page, width: int = 1280, height: int = 900, session: dict[str, str] | None = None) -> None:
    """Opens the note's page, for the agent session that has it open when one is named, and waits until it
    has read the thoughts and hears the server: a thought said before that would reach it by neither."""
    riddle.url = api_show(path=str(riddle.note), **(session or {}))
    riddle.page("set", "viewport", str(width), str(height))
    riddle.page("open", riddle.url)
    settle(riddle)


def settle(riddle: Page) -> None:
    """Waits for the page as it is after a load: drawn, its thoughts read, its event stream up."""
    riddle.wait('!!document.querySelector("#rd-root") && !!window.riddlePage', "the riddle layout")
    riddle.wait(f"{STORE}.setup !== null && {STORE}.agentConnected !== null", "the thoughts and the event stream")
    # A page that is loaded again would lose this: the way a test tells that nothing reloaded.
    riddle.js("(window.neverReloaded = true)")


def passage(riddle: Page, words: str, read: str) -> Any:
    """What `read`, a function of the page, answers for the range of `words` in the note and the element
    they are in; None when the note does not show them."""
    return riddle.js(_PASSAGE % (json.dumps(words), read))


def lines_of(riddle: Page, words: str) -> list[list[float]]:
    """The boxes of `words` in the window, one a line of text: [left, top, right, bottom] each."""
    return passage(riddle, words, _LINES)


def in_view(riddle: Page, words: str) -> bool:
    """Whether `words` are in the window, clear of the setup bar above and the message bar below."""
    return passage(riddle, words, """(range) => {
      const box = range.getBoundingClientRect()
      const under = document.querySelector("#rd-setup").getBoundingClientRect().bottom
      return box.top >= under && box.bottom <= document.querySelector("#rd-bar").getBoundingClientRect().top
    }""")


def drag_over(riddle: Page, words: str) -> None:
    """Selects `words` with the mouse, pressed before their first letter and released after their last,
    and waits for the menu by them."""
    assert passage(riddle, words, '(range, within) => (within.scrollIntoView({ block: "center" }), true)')
    boxes = lines_of(riddle, words)
    first, last = boxes[0], boxes[-1]
    drag(riddle.page, (first[0], (first[1] + first[3]) / 2), (last[2], (last[1] + last[3]) / 2))
    riddle.wait(MENU_OPEN, "the menu by the selection")
    assert riddle.js("getSelection().toString()") == words


def call(riddle: Page, name: str) -> None:
    """A click on the menu's button of that name. Riddle this and Draw add a draft to the bar's list; Ask
    hands the keyboard to the bar's field."""
    names = riddle.js('[...document.querySelectorAll("#rd-menu [role=toolbar] button")].map((button) => button.textContent)')
    listed = len(drafts(riddle))
    riddle.page("click", f"#rd-menu [role=toolbar] button:nth-of-type({names.index(name) + 1})")
    if name == "Ask":
        riddle.wait('document.activeElement.id === "rd-field"', "the keyboard in the bar's field")
    else:
        riddle.wait(f'document.querySelectorAll("#rd-bar ul li").length === {listed + 1}', f"the draft of {name}")


def ask(riddle: Page, words: str, question: str) -> None:
    """Selects `words`, presses Ask and types the question: it is in the field, on that passage, not yet sent."""
    drag_over(riddle, words)
    call(riddle, "Ask")
    riddle.page("keyboard", "type", question)


def write(riddle: Page, text: str) -> None:
    """Types `text` into the bar's field, key by key."""
    riddle.page("click", FIELD)
    riddle.page("keyboard", "type", text)


def add(riddle: Page) -> None:
    """Presses Add: what the field holds joins the drafts."""
    listed = len(drafts(riddle))
    press(riddle, "Add", "#rd-bar")
    riddle.wait(f'document.querySelectorAll("#rd-bar ul li").length === {listed + 1}', "the draft of what was typed")


def send(riddle: Page, filed: int) -> None:
    """Presses Send, whose label counts the drafts listed, and waits for the answer that says how many
    messages the turn filed: what is typed and not added goes with the drafts."""
    rows = len(drafts(riddle))
    assert riddle.js(f"document.querySelector({json.dumps(SEND)}).textContent") == (f"Send {rows}" if rows else "Send")
    riddle.page("click", SEND)
    # "Sent 2." with or without an agent, and "Sent." for one message while no agent has the note open.
    starts = json.dumps([f"Sent {filed}."] + (["Sent."] if filed == 1 else []))
    answered = f'!document.querySelector({json.dumps(SEND)}).disabled && {starts}.some((start) => document.querySelector("#rd-bar [role=status]").textContent.startsWith(start))'
    riddle.wait(answered, "the turn to be answered")


def typed(riddle: Page) -> str:
    """What the bar's field holds."""
    return riddle.js(f"document.querySelector({json.dumps(FIELD)}).value")


def about(riddle: Page) -> str:
    """What the bar says the next message is about."""
    return riddle.js('document.querySelector("#rd-bar-about").textContent')


def bar_status(riddle: Page) -> str:
    return riddle.js('document.querySelector("#rd-bar [role=status]").textContent')


def answers(riddle: Page) -> str:
    """Who answers, as the setup bar says it."""
    return riddle.js('document.querySelector("#rd-setup [role=status]").textContent')


def drafts(riddle: Page) -> list[str]:
    """What each draft's row in the bar says: its call, then what it is on or its first words."""
    return riddle.js('[...document.querySelectorAll("#rd-bar ul li")].map((row) => row.firstChild.textContent)')


def cards(riddle: Page) -> list[dict[str, Any]]:
    """Every card in the margin, in the page's order: its thought's id, what it is about, its state words,
    its lines as they read ("You: ..." or "riddle: ..."), its buttons and where it stands in the window."""
    return riddle.js(_CARDS)


def card_at(thought: int) -> str:
    """The selector of a thought's card in the margin."""
    return f'#rd-margin .rd-card[data-thought="{thought}"]'


def card(riddle: Page, thought: int) -> dict[str, Any]:
    return next(one for one in cards(riddle) if one["id"] == thought)


def card_says(riddle: Page, thought: int, line: str) -> dict[str, Any]:
    """Waits for the card of a thought to hold that line, and answers the card."""
    lines = f"[...document.querySelectorAll({json.dumps(card_at(thought) + ' .rd-line')})]"
    riddle.wait(f"{lines}.some((line) => line.textContent === {json.dumps(line)})", f"the card of thought {thought} to say {line!r}")
    return card(riddle, thought)


def press(riddle: Page, label: str, within: str = "#rd-margin") -> None:
    """A click with the mouse on the one button of that name in a part of the page.

    By selector, so the press is one command: a move, a down and an up are three, and a live event
    that redraws between them moves the button out from under the pointer, so no click lands.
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


def open_thread(riddle: Page, thought: int) -> None:
    """Opens the thread pane of a thought's cell: the whole conversation is read there."""
    press(riddle, "open", within=card_at(thought))
    riddle.wait(f'document.querySelector("#rd-thread-pane")?.dataset.thought === "{thought}"', f"the pane of thought {thought}")


def pane_lines(riddle: Page) -> list[str]:
    """What the open thread pane says, in order."""
    return riddle.js('[...document.querySelectorAll("#rd-thread-pane .rd-line")].map((line) => line.textContent)')


def reply_in_pane(riddle: Page, text: str) -> None:
    """Types a reply in the pane's composer, which has the keys, and sends it."""
    riddle.page("keyboard", "type", text)
    press(riddle, "Send reply")


def marked(riddle: Page, thought: int, words: str) -> bool:
    """Whether the thought's marks lie over `words`, one mark a line of them. Measured in one look at the
    page: a page that is scrolling moves between two."""
    return passage(riddle, words, _MARKED % thought) is True


def said(riddle: Page) -> list[tuple[str | None, str, str, str | None, bool]]:
    """Every message the thoughts file holds, in its order: the thought's quote, who spoke, the text, the
    owner's call and whether it still waits."""
    return [
        (thought["quote"], message["by"], message["text"], message.get("call"), message.get("waiting", False))
        for thought in riddle.stored()["thoughts"]
        for message in thought["messages"]
    ]


def state(riddle: Page, thought: int) -> str:
    """The stored state of the thought of that id: open, resolved or dismissed."""
    return next(one["state"] for one in riddle.stored()["thoughts"] if one["id"] == thought)


def request_of(riddle: Page, text: str) -> str:
    """The request the owner's stored message of that text waits under."""
    [request] = [m["request"] for t in riddle.stored()["thoughts"] for m in t["messages"] if m["by"] == "you" and m["text"] == text]
    return request


def thread(riddle: Page) -> list[tuple[str, str | None, str]]:
    """The requests of the note's thread, in the order they were filed: each one's text, call and status."""
    held = threads.Thread(deliver.canonical(str(riddle.note))).requests
    return [(request.text, request.args.get("call"), request.status) for request in held.values()]


def on_disk(riddle: Page, text: str, shows: str) -> None:
    """Writes the note and waits until the page shows it. The server's watch takes a file as it finds it at
    its first look, up to a second after the page was made, and tells of a change after that: the note is
    touched until the page has heard."""
    riddle.note.write_text(text)

    def heard() -> Any:
        riddle.note.touch()
        return riddle.js(shows)

    wait_for(heard, "the page to show the note as it is on disk")


def drawing(*captions: str) -> str:
    """A drawing of one box a step, each with its caption."""
    boxes = "".join(
        f'<rect data-step="{step}" data-caption="{caption}" x="{10 + 60 * (step - 1)}" y="10" width="50" height="20" fill="var(--wash)" stroke="var(--ink)"/>'
        for step, caption in enumerate(captions, 1)
    )
    return f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 200 80">{boxes}</svg>'


def image_shown(riddle: Page, thought: int, name: str) -> str:
    """Waits until the drawing of a thought, in its open pane (else its card), is the image whose address
    ends in `name`, loaded, and answers that address."""
    img = (f"(document.querySelector({json.dumps('#rd-thread-pane img')}) "
           f"?? document.querySelector({json.dumps(card_at(thought) + ' img')}))")
    riddle.wait(f'!!{img} && {img}.complete && {img}.naturalWidth > 0 && {img}.getAttribute("src").endsWith("/{name}")', f"the image {name}")
    return riddle.js(f"{img}.src")


@contextmanager
def second_browser(riddle: Page, short_dir: Path) -> Iterator[Page]:
    """The same note's page in a second browser, started as the `page` fixture starts the first: a session
    of its own, so the two share no storage. Answers `riddle` as that browser sees it."""
    session = f"av-{uuid.uuid4().hex[:12]}"
    env = {name: value for name, value in os.environ.items() if not name.startswith("AGENT_BROWSER_")}
    env["AGENT_BROWSER_SOCKET_DIR"] = str(short_dir)

    def run(*args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run([AGENT_BROWSER, "--session", session, "--json", *args], capture_output=True, text=True, env=env, timeout=90)

    def command(*args: str) -> Any:
        done = run(*args)
        assert done.returncode == 0, f"agent-browser {' '.join(args)}: {done.stdout}{done.stderr}"
        return json.loads(done.stdout)["data"]

    def js(expression: str) -> Any:
        return command("eval", expression)["result"]

    launched = run("open", "about:blank")
    try:
        assert launched.returncode == 0, f"agent-browser open: {launched.stdout}{launched.stderr}"
        other = SimpleNamespace(**{**vars(riddle), "page": command, "js": js, "wait": lambda expression, what: until(command, expression, what, seconds=30)})
        width, height = riddle.js("[innerWidth, innerHeight]")
        command("set", "viewport", str(width), str(height))
        command("open", riddle.url)
        settle(other)
        yield other
    finally:
        run("close")


# The stand-in agent. It reads a delivery as the riddle skill says: each request's id and call are data,
# the passage is the quoted words, and the owner's own words are what follows `comment:`.


def av(*args: str) -> subprocess.CompletedProcess[str]:
    """The agent's own command, as a process, against the test's server."""
    return subprocess.run([sys.executable, str(AV), *args], capture_output=True, text=True, timeout=30)


def _line(name: str, block: str) -> str:
    """What follows a name on its line of one request of a delivery."""
    found = re.search(rf"^  {name}: (.*)$", block, re.M)
    assert found, f"no {name} line in: {block}"
    return found[1]


def calls_in(delivery: str) -> list[dict[str, Any]]:
    """The riddle calls a delivery names, in its order: {request, call, passage, comment} each, the passage
    None for a message on the whole note."""
    found = []
    for block in re.split(r"^(?=Request [0-9a-f]{24}: a riddle call$)", delivery, flags=re.M)[1:]:
        quoted = re.search(r'^  passage: ("(?:[^"\\]|\\.)*")', block, re.M)
        found.append({
            "request": block[len("Request "):len("Request ") + 24],
            "call": json.loads(_line("call", block)),
            "passage": json.loads(quoted[1]) if quoted else None,
            "comment": _line("comment", block),
        })
    return found


def answer_by_command(riddle: Page, request: str, answer: dict[str, Any]) -> str:
    """The agent answers one request with `av thought say`, the answer in a file, and reads what it prints."""
    file = riddle.note.parent / f"answer-{request}.json"
    file.write_text(json.dumps(answer))
    done = av("thought", "say", str(riddle.note), str(file), "--request", request)
    assert done.returncode == 0, done.stdout + done.stderr
    return done.stdout.strip()


def pending(riddle: Page) -> list[str]:
    """The ids `av message pending` lists for the note: the requests no answer has closed."""
    listed = av("message", "pending", str(riddle.note))
    assert listed.returncode == 0, listed.stderr
    return [json.loads(line)["id"] for line in listed.stdout.splitlines()]
