"""What the server sends a page and what the page's client reads, held equal: event names, the keys of a
thread snapshot, the kinds of entry, and the statuses the styles colour. Each is a literal on both sides, and
a rename on one side alone fails in silence in the browser. The event names are behavioral: shell.js (and
its theme mount) are executed in node against a stub DOM and a fake EventSource, each listened event is
fired with a fixture payload and its effect observed - no client source is regexed for them. The remaining
checks read the client as text, as shipped."""

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest
from avlib import deliver, pages, threads

_CLIENT = Path(__file__).resolve().parents[2] / "av/client"
# Every module the shell loads, not just its entry: a status literal that moves into shell/ is still
# held to the server's vocabulary.
SHELL = "\n".join(p.read_text() for p in [_CLIENT / "shell.js", *sorted((_CLIENT / "shell").glob("*.js"))])  # scan-ok: the shell's whole module set is what the contract holds
OWN = {"open", "error"}  # the stream's own events, which no server names
NODE = shutil.which("node")

# The shell harness: the smallest DOM shell.js's mounts touch (elements are stubs that record
# listeners and accept the writes the mounts make), a fake EventSource, and storage. It imports
# the real shell.js, fires one fixture payload through each listened event, and answers as JSON:
# the listened names, which handlers ran clean, the document events dispatched, and the visible
# effects (status line, drawn doc, shown theme, frame reload, page reload after a drop).
SHELL_HARNESS = r"""
const sources = [];
class FakeEventSource {
  constructor(url) { this.url = url; this.listeners = new Map(); sources.push(this); }
  addEventListener(name, fn) { this.listeners.set(name, fn); }
  close() {}
}
class FakeCustomEvent {
  constructor(type, options = {}) { this.type = type; Object.assign(this, options); }
}
class El {
  constructor(name = "div") {
    this.tagName = name.toUpperCase();
    this.children = [];
    this.dataset = {};
    this.style = { setProperty() {} };
    this.listeners = new Map();
    this.classList = { contains: () => false, add() {}, remove() {}, toggle() {} };
    this.parentNode = { insertBefore() {} };
    this.parentElement = { contains: () => false };
    this.ownerDocument = null;
    this.textContent = "";
    this.innerHTML = "";
    this.hidden = false;
    this.value = "";
    this.clientWidth = 0;
    this.scrollTop = 0;
    this.scrollHeight = 0;
    this.offsetParent = null;
    this._query = new Map();
  }
  addEventListener(name, fn) {
    const list = this.listeners.get(name) ?? [];
    list.push(fn);
    this.listeners.set(name, list);
  }
  removeEventListener() {}
  querySelector(sel) {
    if (!this._query.has(sel)) {
      const el = new El(sel);
      el.ownerDocument = this.ownerDocument;
      this._query.set(sel, el);
    }
    return this._query.get(sel);
  }
  querySelectorAll() { return []; }
  append(...nodes) { this.children.push(...nodes); }
  appendChild(node) { this.children.push(node); return node; }
  insertBefore() {}
  after() {}
  replaceChildren(...nodes) { this.children = nodes; }
  setAttribute() {}
  getAttribute() { return null; }
  hasAttribute() { return false; }
  removeAttribute() {}
  contains() { return false; }
  closest() { return null; }
  focus() {}
  remove() {}
  getBoundingClientRect() { return { left: 0, top: 0, right: 0, bottom: 0, width: 10, height: 10 }; }
  checkVisibility() { return false; }
}

const cache = new Map();
function elFor(sel) {
  if (!cache.has(sel)) { const el = new El(sel); el.ownerDocument = documentStub; cache.set(sel, el); }
  return cache.get(sel);
}
const dispatched = [];
const documentStub = {
  listeners: new Map(),
  addEventListener(name, fn) {
    const list = this.listeners.get(name) ?? [];
    list.push(fn);
    this.listeners.set(name, list);
  },
  removeEventListener() {},
  dispatchEvent(event) {
    dispatched.push(event.type);
    for (const fn of this.listeners.get(event.type) ?? []) fn(event);
    return true;
  },
  createElement(tag) { const el = new El(tag); el.ownerDocument = this; return el; },
  querySelector(sel) {
    if (sel === "#board-root") return null;
    if (sel === "script[data-av-kinds]") {
      const el = elFor(sel);
      el.dataset.avKinds = JSON.stringify({
        limits: {
          text: 10000, requests: 5,
          args: {
            comment: { selection: 1000, prefix: 200, suffix: 200, route: 500, at: 100, generation: 100 },
            element: { selector: 500, tag: 100, text: 500, role: 100, name: 500, path: 500, heading: 500, inside: 500, geometry: 500, snippet: 2000, route: 500, at: 100, generation: 100 },
          },
        },
        labels: { chat: "Chat", comment: "Comment", element: "Element" },
        summaries: { chat: [], comment: ["selection"], element: ["selector"] },
      });
      return el;
    }
    if (sel === ".av-frame") {
      const el = elFor(sel);
      el.dataset.src = "http://127.0.0.1:9/page.html";
      el.contentWindow = { postMessage() {} };
      return el;
    }
    if (sel === "#av-status") {
      const el = elFor(sel);
      if (!el.textContent) el.textContent = "connecting";
      return el;
    }
    return elFor(sel);
  },
  querySelectorAll() { return []; },
  body: null,
  documentElement: null,
  activeElement: null,
};
documentStub.body = new El("body");
documentStub.body.ownerDocument = documentStub;
documentStub.documentElement = new El("html");
documentStub.documentElement.ownerDocument = documentStub;
documentStub.documentElement.clientWidth = 1000;

let reloads = 0;
const storage = () => {
  const held = new Map();
  return { getItem: (k) => (held.has(k) ? held.get(k) : null), setItem: (k, v) => held.set(k, String(v)), removeItem: (k) => held.delete(k) };
};

globalThis.document = documentStub;
documentStub.defaultView = globalThis;
globalThis.window = globalThis;
globalThis.location = { href: "http://127.0.0.1/p/test/", pathname: "/p/test/", port: "", reload() { reloads += 1; } };
globalThis.EventSource = FakeEventSource;
globalThis.CustomEvent = FakeCustomEvent;
globalThis.matchMedia = () => ({ matches: false, addEventListener() {} });
globalThis.localStorage = storage();
globalThis.sessionStorage = storage();
globalThis.ResizeObserver = class { observe() {} disconnect() {} };
globalThis.addEventListener = () => {};
globalThis.removeEventListener = () => {};

await import(process.argv[2]);

const source = sources[0];
const fired = {};
const observed = {};
function fire(name, payload) {
  const handler = source.listeners.get(name);
  if (!handler) { fired[name] = "missing"; return; }
  try {
    handler({ data: JSON.stringify(payload) });
    fired[name] = "ok";
  } catch (error) {
    fired[name] = `error: ${error.stack}`;
  }
}
fire("thread", {
  entries: [{ id: "r1", type: "request", kind: "chat", text: "hello", at: "", args: {} }],
  requests: { r1: { status: "held", state: "Held" } },
  harnessPulls: true, replay: false, agentConnected: true, agentPulls: false,
});
observed.afterThreadStatus = elFor("#av-status").textContent;
observed.entryCount = elFor("#av-entries").children.length;
fire("doc", { html: "<p>new</p>" });
observed.docHtml = elFor(".av-doc").innerHTML;
fire("thoughts", [{ text: "a thought" }]);
fire("theme", { theme: "dark" });
observed.themeShown = documentStub.documentElement.dataset.avShown;
const frame = elFor(".av-frame");
frame.src = "changed-by-the-harness";
fire("reload", {});
observed.reloadRestored = frame.src === "http://127.0.0.1:9/page.html";
fire("error", {});
fire("open", {});
observed.reloads = reloads;
console.log(JSON.stringify({ listened: [...source.listeners.keys()], fired, dispatched, observed }));
"""


@pytest.mark.slow  # executes the shell in node: a process start the pure tier must not pay
@pytest.mark.skipif(not NODE, reason="missing: node")
def test_the_page_listens_for_every_event_the_server_sends_and_no_other(tmp_path):
    assert NODE
    script = tmp_path / "shell_harness.mjs"
    script.write_text(SHELL_HARNESS)
    done = subprocess.run(
        [NODE, str(script), (_CLIENT / "shell.js").as_uri()],
        capture_output=True, text=True, timeout=60, check=False,
    )
    assert done.returncode == 0, done.stdout + done.stderr
    heard = json.loads(done.stdout)

    # Both directions, executed: the shell's stream listens for exactly the server's events
    # (beside its own open/error), and each handler ran on its fixture payload.
    assert set(heard["listened"]) - OWN == set(deliver.EVENTS)
    for name in deliver.EVENTS:
        assert heard["fired"].get(name) == "ok", (name, heard["fired"])
    observed = heard["observed"]
    assert observed["afterThreadStatus"] == "agent connected" and observed["entryCount"] == 1, observed
    assert observed["docHtml"] == "<p>new</p>" and "av:doc" in heard["dispatched"], heard
    assert "av:thread" in heard["dispatched"] and "av:thoughts" in heard["dispatched"], heard
    assert observed["themeShown"] == "dark" and observed["reloadRestored"], observed
    # The stream's own pair bracket the rest: a drop, then an open, reloads the page.
    assert heard["fired"]["error"] == heard["fired"]["open"] == "ok" and observed["reloads"] == 1, heard
    with pytest.raises(ValueError, match="no page listens for renamed"):
        deliver.publish("any page", "renamed", {})


@pytest.mark.pure
def test_the_page_reads_only_keys_a_thread_snapshot_holds(tmp_path):
    sent = set(deliver.thread_snapshot(str(tmp_path / "note.md"))) | {"replay"}  # the stream's first snapshot says so
    assert set(re.findall(r"\bsnap\.(\w+)", SHELL)) <= sent


@pytest.mark.pure
def test_the_page_shows_every_kind_of_entry_a_thread_holds(tmp_path):
    thread = threads.Thread(str(tmp_path / "note.md"))
    request = thread.add_request("chat", "hello")
    thread.phase([request.id], "done")
    assert {entry["type"] for entry in thread.entries} == set(threads.ENTRIES)
    assert set(re.findall(r'\be\.type === "(\w+)"', SHELL)) == set(threads.ENTRIES)


@pytest.mark.pure
def test_a_request_has_only_the_statuses_the_page_knows(tmp_path):
    thread = threads.Thread(str(tmp_path / "note.md"))
    request = thread.add_request("chat", "hello")
    seen = {request.status}
    thread.mark_delivered([request.id])
    seen.add(request.status)
    for phase in threads.PHASES:
        thread.phase([request.id], phase)
        seen.add(request.status)
    thread.phase([request.id], "start")
    thread.interrupt_working()
    assert seen | {request.status} == set(threads.STATUSES)
    # A status the styles colour or the client spells out is one a request can have.
    assert set(re.findall(r"\.av-tag\.av-([\w-]+)", pages.doc_page("a doc", "", "signed", pages.ShellOpts()))) <= set(threads.STATUSES)
    assert set(re.findall(r'(?:\bst|\.status) === "([\w-]+)"', SHELL)) <= set(threads.STATUSES)


@pytest.mark.pure
def test_a_malformed_journal_hides_one_subjects_held_count_and_no_others(tmp_path):
    # A valid-JSON line that is no event (`123`) breaks the journal's reader: that subject's chip must
    # hide (no held) while every other subject still fills, instead of failing the whole board read.
    bad = str(tmp_path / "bad.md")
    journal = threads.journal_path(bad)
    journal.parent.mkdir(parents=True, exist_ok=True)
    journal.write_text("123\n")
    good = str(tmp_path / "good.md")
    threads.Thread(good).add_request("chat", "a reply waiting")
    data = {"delivery": {"bad": {"subject": bad}, "good": {"subject": good}}}
    deliver.fill_delivery(data)
    assert "held" not in data["delivery"]["bad"]
    assert data["delivery"]["good"]["held"] == 1


@pytest.mark.pure
def test_a_malformed_journal_fill_keeps_stdout_for_the_one_json_object(tmp_path, capsys):
    # `av task --json` promises the one JSON object on stdout and fills delivery first (av.py
    # cmd_task): a malformed journal's failure must land on stderr, never ahead of that object.
    bad = str(tmp_path / "bad.md")
    journal = threads.journal_path(bad)
    journal.parent.mkdir(parents=True, exist_ok=True)
    journal.write_text("123\n")
    data = {"delivery": {"bad": {"subject": bad}}}
    deliver.fill_delivery(data)
    print(json.dumps({"ok": True, "tasks": []}))  # cmd_task's own stdout write, after the fill
    captured = capsys.readouterr()
    assert json.loads(captured.out) == {"ok": True, "tasks": []}
    assert "was not read" in captured.err and "was not read" not in captured.out
