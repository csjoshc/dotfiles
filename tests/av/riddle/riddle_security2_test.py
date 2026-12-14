"""What a riddle note's page keeps apart in a real Chrome: a page of another origin reads nothing of
a note and files nothing, a drawing opened as a document runs nothing and loads nothing, whatever
riddle wrote makes no handler and no script address on the page, the page never holds the agent's
token, and one note's drafts in the browser's storage never show on another note's page."""

import json
import socket
import threading
from html import escape

import pytest
from avlib import core
from browser_support import wait_for
from quality_support import BINARY, CALL, INDEX, P50
from riddle_browser_support import AGENT_BROWSER, api_post

pytest_plugins = ("riddle_browser_support",)  # the fixtures: the built client, the server, the note in a browser
pytestmark = [pytest.mark.e2e, pytest.mark.skipif(not AGENT_BROWSER, reason="missing: agent-browser")]

SECRET = "Only this note's thoughts say so."
LOADS_NOTHING = "default-src 'none'; style-src 'unsafe-inline'; sandbox"
# What riddle may write in the hope the page makes markup of it: each would set `window.pwned`.
HOSTILE = [
    '<img src=x onerror="window.pwned=1">',
    "<script>window.pwned=1</script>",
    '<a href="javascript:window.pwned=1">press</a>',
    '"><svg onload="window.pwned=1"><button onclick="window.pwned=1">Send</button>',
    "javascript:window.pwned=1",
    '<iframe srcdoc="<script>parent.pwned=1</script>"></iframe>',
]
# What an element of the riddle regions holds that could run: a handler, an address that is a script, or a tag that loads one.
RUNS = """(() => {
  const parts = [...document.querySelectorAll("#rd-setup, #rd-margin, #rd-marks, #rd-menu, #rd-bar, dialog[open]")].flatMap((part) => [part, ...part.querySelectorAll("*")]);
  const found = [];
  for (const part of parts) {
    // The pane's composer is the page's own form, not something a thought holds.
    if (part.closest(".rd-pane-composer")) continue;
    if (part.matches("script, iframe, object, embed, link, base, meta, form")) found.push(`<${part.localName}>`);
    for (const { name, value } of part.attributes) {
      if (name.startsWith("on") || name === "srcdoc") found.push(`${part.localName} ${name}`);
      if (/^\\s*(javascript|data|vbscript):/i.test(value)) found.push(`${part.localName} ${name}=${value.slice(0, 30)}`);
    }
  }
  return { found, pwned: window.pwned ?? null, links: [...document.querySelectorAll("#rd-margin a, #rd-bar a")].map((link) => link.getAttribute("href")),
    images: [...document.querySelectorAll("#rd-margin img")].map((img) => new URL(img.src).origin === location.origin && new URL(img.src).pathname.startsWith(location.pathname + "drawing/")) };
})()"""


class Listener:
    """A local port that hangs up on whoever comes, and counts them: `came()` is how many so far."""

    def __init__(self):
        self.socket = socket.socket()
        self.socket.bind((core.HOST, 0))
        self.socket.listen()
        self.socket.settimeout(0.1)  # so the thread looks up from its wait, and ends with the test
        self.port, self.count, self.open = self.socket.getsockname()[1], 0, True
        threading.Thread(target=self.hang_up, daemon=True).start()

    def hang_up(self):
        while self.open:
            try:
                self.socket.accept()[0].close()
            except TimeoutError:
                continue
            except OSError:  # the port was closed under the wait
                return
            self.count += 1

    def came(self):
        return self.count


@pytest.fixture()
def listeners():
    made = [Listener(), Listener()]
    yield made
    for one in made:
        one.open = False
        one.socket.close()


def reaching_out(port, ink="var(--wash)"):
    """A drawing whose style names an address on a local port. It is written with no `//` and no
    `url(`, which is how a drawing's check tells an address, and a browser still takes it for one."""
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 200 80" '
        f"style=\"background-image: image-set('https:{core.HOST}:{port}/leak.png' 1x)\">"
        f'<rect data-step="1" data-caption="A list a word." x="10" y="10" width="60" height="20" fill="{ink}"/></svg>'
    )


def test_a_page_of_another_origin_reads_nothing_of_a_note_and_files_nothing(riddle):
    riddle.say({"text": SECRET, "quote": P50})
    note = riddle.open()
    before = riddle.kept.read_bytes()
    # A page av shows for an HTML file is on a hostname of its own: another origin than every note's.
    report = riddle.note.with_name("report.html")
    report.write_text("<p>A page that is not the note's.</p>")
    riddle.page("open", api_post("/api/show", path=str(report))["url"])
    riddle.wait(f"location.origin !== {json.dumps(note.split('/p/')[0])} && document.readyState === 'complete'", "the other page")

    read = "(address) => fetch(address).then((answer) => answer.text(), (refused) => `refused: ${refused.name}`)"
    for route in ("thoughts", "export?thoughts=1", "drawing/1/0/1.dark.svg", ""):
        assert riddle.js(f"({read})({json.dumps(note + route)})") == "refused: TypeError", route
    # Asked without leave to read, the answer is one the page cannot open.
    assert riddle.js(f'fetch({json.dumps(note + "thoughts")}, {{mode: "no-cors"}}).then((answer) => [answer.type, answer.status])') == ["opaque", 0]
    # A post as the shell makes one is stopped before it is sent; one a form could make is sent and refused.
    call = json.dumps({"calls": [{"id": CALL, "call": "chat", "text": "From elsewhere."}]})
    as_json = f'fetch({json.dumps(note + "turn")}, {{method: "POST", headers: {{"Content-Type": "application/json"}}, body: {json.dumps(call)}}})'
    assert riddle.js(f"{as_json}.then((answer) => answer.status, (refused) => `refused: ${{refused.name}}`)") == "refused: TypeError"
    as_form = f'fetch({json.dumps(note + "turn")}, {{method: "POST", mode: "no-cors", body: {json.dumps(call)}}})'
    assert riddle.js(f"{as_form}.then((answer) => [answer.type, answer.status])") == ["opaque", 0]
    press = f'fetch({json.dumps(note + "thought")}, {{method: "POST", mode: "no-cors", body: {json.dumps(json.dumps({"id": 1, "act": "dismiss"}))}}})'
    assert riddle.js(f"{press}.then((answer) => answer.type)") == "opaque"
    assert riddle.kept.read_bytes() == before and [one["state"] for one in riddle.stored()["thoughts"]] == ["open"]


def test_a_drawing_opened_as_a_document_runs_nothing_and_loads_nothing(riddle, listeners):
    drawn, beside = listeners
    assert riddle.say({"text": "As a picture.", "quote": INDEX, "sketch": {"kind": "drawing", "svg": reaching_out(drawn.port)}})["ok"] is True
    # The same drawing as a file beside the note, which av serves with less of a policy: what the drawing's is measured against.
    riddle.note.with_name("beside.svg").write_text(reaching_out(beside.port, "#888888"))
    note = riddle.open()
    # The drawing is read in the thread pane the cell opens, not in the collapsed cell.
    riddle.js('(document.querySelector("#rd-margin .rd-card .rd-cell-open").click(), true)')
    riddle.wait('document.querySelector("#rd-thread-pane img")?.naturalWidth > 0', "the drawing shown on the page")
    addresses = riddle.js('riddlePage.store.get().thoughts[0].messages[0].sketch.steps.flatMap((step) => Object.values(step.src))')
    assert sorted(addresses) == ["drawing/1/0/1.dark.svg", "drawing/1/0/1.light.svg"]
    policies = riddle.js(f"Promise.all({json.dumps(addresses)}.map((address) => fetch(address).then((answer) => [answer.headers.get('content-type'), answer.headers.get('content-security-policy')])))")
    assert policies == [["image/svg+xml", LOADS_NOTHING]] * 2

    riddle.page("open", note + addresses[0])
    riddle.wait('document.contentType === "image/svg+xml" && document.readyState === "complete"', "the drawing as a document")
    # The style that names the address is the drawing's own and applies: the policy is all that keeps it from loading.
    assert f"{drawn.port}/leak.png" in riddle.js("getComputedStyle(document.documentElement).backgroundImage")
    # The document is in a sandbox: it is of no origin, so not the note's, and a script put into it does not run.
    assert riddle.js("self.origin") == "null"
    put = '(() => { const script = document.createElementNS("http://www.w3.org/2000/svg", "script"); script.textContent = "window.ran = true"; document.documentElement.append(script); return window.ran ?? null; })()'
    assert riddle.js(put) is None
    assert riddle.js('document.querySelectorAll("script").length') == 1  # it is there, and was not run

    # The file beside the note is opened after it, and its address is asked for: the browser does load such a style.
    riddle.page("open", f"{note}asset/beside.svg")
    wait_for(beside.came, "the browser to ask for the address a style names in a file beside the note")
    assert drawn.came() == 0, "the drawing's style reached the address it names"



def test_whatever_the_thoughts_hold_the_page_makes_no_handler_and_no_script_address_of_it(riddle):
    first, second, third, fourth, fifth, sixth = HOSTILE
    caption = escape(first, quote=True)
    drawing = f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 200 80"><rect data-step="1" data-caption="{caption}" width="60" height="20"/></svg>'
    sketches = [
        {"kind": "chart", "type": "bar", "unit": second, "title": first, "points": [{"label": third, "value": 1}, {"label": fourth, "value": 2}]},
        {"kind": "flow", "title": fifth, "steps": [first, second, sixth]},
        {"kind": "compare", "title": third, "columns": [{"label": first, "items": [second, fourth]}, {"label": sixth, "items": [fifth]}]},
        {"kind": "stack", "title": fourth, "frames": [{"call": first, "returns": second}, {"call": third, "returns": sixth}]},
        {"kind": "drawing", "svg": drawing},
    ]
    made = riddle.say({"text": "\n".join(HOSTILE), "quote": BINARY})["thought"]
    for sketch in sketches:
        assert riddle.reply(made, {"text": first, "sketch": sketch})["ok"] is True
    riddle.open()
    # The sketches are read in the thread pane the thought's cell opens.
    riddle.js(f'(document.querySelector(\'#rd-margin .rd-card[data-thought="{made}"] .rd-cell-open\').click(), true)')
    # The owner's own words are treated the same: a call that waits, and a draft in the bar.
    calls = [{"id": CALL, "call": "chat", "text": " ".join(HOSTILE[:3])}]
    assert riddle.js(f"riddlePage.api.turn({json.dumps(calls)}).then((answer) => answer.ok)") is True
    riddle.page("fill", "#rd-field", fourth)
    riddle.page("click", "#rd-bar .rd-bar-add")
    riddle.wait('document.querySelectorAll("#rd-margin .rd-card").length === 2 && document.querySelectorAll("#rd-margin .rd-sketch").length === 5', "both cards and the five sketches")
    riddle.wait('document.querySelector("#rd-margin img")?.complete === true', "the drawing's image")
    riddle.page("find", "role", "button", "click", "--name", "Next", "--exact")  # the stack's next stage, drawn from the same words

    held = riddle.js(RUNS)
    assert held == {"found": [], "pwned": None, "links": [], "images": [True]}
    # Each of them is on the page as the characters it is.
    shown = riddle.js('document.querySelector("#rd-margin").innerText + document.querySelector("#rd-bar").innerText + document.querySelector("#rd-margin img").alt')
    assert [text for text in HOSTILE if text not in shown] == []
    # In the dark theme and with the thread resolved and opened again, the same.
    riddle.page("set", "media", "dark")
    riddle.resolve(made)
    riddle.wait(f'document.querySelector(\'#rd-margin .rd-card[data-thought="{made}"] .rd-states\').textContent.includes("Resolved")', "the cell resolved")
    riddle.js('(document.querySelector(\'#rd-thread-pane button[aria-label="Close thread"]\').click(), true)')
    riddle.js(f'(document.querySelector(\'#rd-margin .rd-card[data-thought="{made}"] .rd-cell-open\').click(), true)')
    riddle.wait('document.querySelectorAll("#rd-margin .rd-sketch").length === 5', "the thread's sketches again")
    assert riddle.js(RUNS) == held



def test_the_page_never_holds_the_agents_token_and_cannot_act_as_the_agent(riddle):
    token = core.token()
    riddle.say({"text": SECRET, "quote": P50})
    note = riddle.open()
    riddle.wait("riddlePage.store.get().setup !== null && riddlePage.store.get().agentConnected !== null", "the page to have read all it reads")
    before = riddle.kept.read_bytes()
    # Not in the page, not in its storage, and in none of the files it loaded.
    assert riddle.js(f"[document.documentElement.outerHTML, document.cookie, JSON.stringify(localStorage), JSON.stringify(sessionStorage), JSON.stringify(riddlePage.store.get())].some((text) => text.includes({json.dumps(token)}))") is False
    loaded = 'performance.getEntriesByType("resource").map((entry) => entry.name).filter((name) => !name.endsWith("/events"))'
    assert riddle.js(f"{loaded}.length") >= 4
    held = riddle.js(f"Promise.all([location.href, ...{loaded}].map((address) => fetch(address).then((answer) => answer.text()).then((text) => text.includes({json.dumps(token)}))))")
    assert held and not any(held)
    # The agent's route is on another port: asked from the page with no token, nothing is written.
    route = json.dumps(f"http://{core.HOST}:{core.api_port()}/api/thought")
    body = json.dumps(json.dumps({"path": str(riddle.note), "act": "say", "answer": {"text": "From the page."}}))
    as_json = f'fetch({route}, {{method: "POST", headers: {{"Content-Type": "application/json"}}, body: {body}}})'
    assert riddle.js(f"{as_json}.then((answer) => answer.status, (refused) => `refused: ${{refused.name}}`)") == "refused: TypeError"
    assert riddle.js(f'fetch({route}, {{method: "POST", mode: "no-cors", body: {body}}}).then((answer) => answer.type)') == "opaque"
    assert riddle.kept.read_bytes() == before and note.startswith(f"http://{core.HOST}:{core.page_port()}/p/")



def test_one_notes_drafts_are_kept_under_its_own_page_and_never_show_on_another_notes(riddle):
    riddle.say({"text": SECRET, "quote": P50})
    first = riddle.open()
    riddle.page("fill", "#rd-field", "A draft of the first note")
    riddle.page("click", "#rd-bar .rd-bar-add")
    riddle.page("fill", "#rd-field", "Half a sentence of the first")
    mine = 'JSON.parse(localStorage.getItem(riddlePage["key"]) ?? "{}")'
    riddle.wait(f'{mine}.text === "Half a sentence of the first"', "the first note's draft and text to be kept")
    own = riddle.js('riddlePage["key"]')
    # Keyed by the note, not the signed page id: a note reopened on a new page finds this draft.
    assert own == f"av-riddle:note:{riddle.js('riddlePage[\"limits\"][\"note\"]')}"
    kept = riddle.js(mine)
    # What is kept is the drafts and the field's text, and nothing else of the page: no thought, no answer.
    assert sorted(kept) == ["drafts", "text"] and [draft["text"] for draft in kept["drafts"]] == ["A draft of the first note"]
    assert SECRET not in riddle.js("JSON.stringify(localStorage) + JSON.stringify(sessionStorage) + document.cookie")
    about_drafts = '(() => Object.keys(localStorage).filter((name) => /draft|sentence/i.test(localStorage.getItem(name))))()'
    assert riddle.js(about_drafts) == [own]

    # A second note, on the same server and so in the same storage: its page shows none of the first one's.
    other = riddle.note.with_name("other.md")
    other.write_text(riddle.note.read_text())
    riddle.page("open", api_post("/api/show", path=str(other))["url"])
    riddle.wait('!!document.querySelector("#rd-root") && riddlePage.store.get().setup !== null', "the second note's page")
    assert riddle.js('riddlePage["key"]') != own and riddle.js(f"localStorage.getItem({json.dumps(own)}) !== null") is True
    assert riddle.js('[riddlePage.store.get().drafts.length, document.querySelector("#rd-field").value, document.querySelectorAll("#rd-bar li").length]') == [0, "", 0]
    assert "first" not in riddle.js('document.querySelector("#rd-bar").innerText')
    riddle.page("fill", "#rd-field", "A draft of the second note")
    riddle.page("click", "#rd-bar .rd-bar-add")
    riddle.wait(f"({mine}.drafts ?? []).length === 1", "the second note's draft to be kept")
    assert sorted(riddle.js(about_drafts)) == sorted([own, riddle.js('riddlePage["key"]')])

    # Back on the first note, its own draft and text are there, and the second one's is not.
    riddle.page("open", first)
    riddle.wait('!!document.querySelector("#rd-field") && riddlePage.store.get().drafts.length === 1', "the first note's page again")
    assert riddle.js('[riddlePage.store.get().drafts.map((draft) => draft.text), document.querySelector("#rd-field").value]') == [["A draft of the first note"], "Half a sentence of the first"]

