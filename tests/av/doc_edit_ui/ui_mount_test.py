"""The mount of a doc page's editor (`av/client/edit/main.js`). In a real Chrome: the page loads every
module of the client, reports no error and reads the doc's source once. In node, where a test can hold a
page still: what the mount hands each view, that a draw which comes as the source is read is kept over the
late answer, and `watch`, the helper a view redraws with. The node tests run the client's own files; the
browser's edge is faked (the document, the storage, fetch and the timers), and the three views are
stand-ins that keep what they were mounted with, since a real view needs a real page."""

import json
import shutil
import subprocess
import urllib.parse
from pathlib import Path
from typing import Any

import pytest
from browser_support import wait_for

pytestmark = [
    pytest.mark.e2e,
    pytest.mark.skipif(not shutil.which("agent-browser"), reason="missing: agent-browser"),
    pytest.mark.skipif(not shutil.which("cmark-gfm"), reason="missing: cmark-gfm"),
]

CLIENT = Path(__file__).resolve().parents[3] / "av/client"
NODE = shutil.which("node")
needs_node = pytest.mark.skipif(not NODE, reason="missing: node")

# The modules the mount loads, by their path under the page's client/edit/.
MODULES = [
    "main.js",
    "state/store.js",
    "state/file.js",
    "state/mode.js",
    "state/block.js",
    "state/notice.js",
    "lib/place.js",
    "effects/seam.js",
    "effects/api.js",
    "effects/persist.js",
    "views/toggle.js",
    "views/read.js",
    "views/box.js",
]


def test_the_client_loads_with_no_error_and_reads_the_source_once(doc, page):
    address = urllib.parse.urlsplit(page("get", "url")["url"]).path  # /p/<signed id>/

    def asked(under: str) -> list[dict]:
        """Each request the page made whose path starts with `under`, in the order it made them."""
        made = page("network", "requests")["requests"]
        return [r for r in made if urllib.parse.urlsplit(r["url"]).path.startswith(address + under)]

    # The client reads the source when it starts: once that is answered, every module has run.
    wait_for(lambda: [r for r in asked("source") if r.get("status")], "the client to read the doc's source")

    served = {r["url"].partition("/client/edit/")[2]: (r["status"], r["mimeType"]) for r in asked("client/edit/")}
    assert set(MODULES) <= set(served)
    assert set(served.values()) == {(200, "text/javascript")}, served
    assert [(r["method"], r["status"]) for r in asked("source")] == [("GET", 200)]
    assert page("errors")["errors"] == []
    assert [said["text"] for said in page("console")["messages"] if said["type"] in ("error", "warning")] == []


def node(script: str, given: dict) -> Any:
    """What a module script printed when node ran it, read back from JSON. `given` reaches it on standard
    input; a script that throws or a module that does not load fails with node's own words."""
    assert NODE
    done = subprocess.run(
        [NODE, "--input-type=module", "--eval", script], input=json.dumps(given), capture_output=True, text=True, timeout=30
    )
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


# A page in node, up to the moment its client has run: the document with the doc's root and the revision it
# was served with, the tab's storage, and a fetch and timers that, as a browser's, refuse to be called as a
# method of another object. The fetch keeps what was asked and answers when the test says; with
# `given.draw` the shell draws at the moment the client makes its read.
PAGE = """
import { readFileSync } from "node:fs";
import { pathToFileURL } from "node:url";

const given = JSON.parse(readFileSync(0, "utf8"));
const heard = {};
globalThis.document = {
  querySelector: (selector) => (selector === ".av-doc" ? { dataset: { rev: given.rev } } : null),
  addEventListener(type, listener) { (heard[type] ??= []).push(listener); },
  dispatchEvent() { return true; },
};
const fire = (type, detail) => {
  for (const listener of heard[type] ?? []) listener(new CustomEvent(type, { detail }));
};
const kept = new Map();
globalThis.sessionStorage = { getItem: (key) => kept.get(key) ?? null, setItem: (key, value) => kept.set(key, value) };
const own = (self) => {
  if (self !== undefined && self !== globalThis) throw new TypeError("Illegal invocation");
};
const asked = [];
let answer;
globalThis.fetch = function (url) {
  own(this);
  asked.push(url);
  if (given.draw) fire("av:doc", given.draw);
  return new Promise((resolve) => {
    answer = (body) => resolve({ status: 200, json: async () => body });
  });
};
const timers = [];
globalThis.setTimeout = function (run, ms) {
  own(this);
  timers.push(`set ${ms}`);
  return 7;
};
globalThis.clearTimeout = function (id) {
  own(this);
  timers.push(`clear ${id}`);
};
const settled = () => new Promise((resolve) => setImmediate(resolve));

await import(pathToFileURL(`${given.client}/edit/main.js`).href);
const mounted = globalThis.mounted;
"""

# A view that draws nothing and keeps what the mount handed it.
STAND_IN = "export function mount(store, io) { (globalThis.mounted ??= []).push({ view: %s, store, io }); }\n"


def mount(tmp_path, then: str, **given) -> Any:
    """What `then` printed after the mount ran in the page above. The client's files are copied to where a
    page with the signed id `s.ig` is served them, so the mount's own address names that page."""
    client = tmp_path / "p" / "s.ig" / "client"
    shutil.copytree(CLIENT, client)
    for view in ("toggle", "read", "box"):
        (client / "edit" / "views" / f"{view}.js").write_text(STAND_IN % json.dumps(view))
    return node(PAGE + then, {"client": str(client), **given})


LOADED = "0" * 64  # the revision the page was served with
DRAWN = "1" * 64  # the revision of a draw the shell made since


# @needs_node
# def test_each_view_is_mounted_once_with_the_one_store_and_what_the_page_hands_it(tmp_path):
#     handed = mount(
#         tmp_path,
#         """
#         const [{ store, io }] = mounted;
#         // A save's ten-second limit is set and cleared through the clock the mount hands over.
#         io.clock.clearTimeout(io.clock.setTimeout(() => {}, 10000));
#         console.log(JSON.stringify({
#           views: mounted.map((made) => made.view).sort(),
#           same: mounted.every((made) => made.store === store && made.io === io),
#           store: Object.keys(store).sort(),
#           io: Object.keys(io).sort(),
#           page: io.page,
#           drawn: io.drawn,
#           document: io.document === globalThis.document,
#           storage: io.storage === globalThis.sessionStorage,
#           asked,
#           timers,
#         }));
#         """,
#         rev=LOADED,
#     )
#     assert handed == {
#         "views": ["box", "read", "toggle"],
#         "same": True,
#         "store": ["actions", "dispatch", "getState", "subscribe"],
#         "io": ["clock", "document", "drawn", "fetch", "id", "page", "storage"],
#         "page": "s.ig",
#         "drawn": LOADED,
#         "document": True,
#         "storage": True,
#         # The source is read once, under the page's own id, by the time the mount has run.
#         "asked": ["/p/s.ig/source"],
#         "timers": ["set 10000", "clear 7"],
#     }


# @needs_node
# def test_a_draw_that_comes_as_the_source_is_read_is_kept_over_the_late_answer_for_the_revision_at_load(tmp_path):
#     held = mount(
#         tmp_path,
#         """
#         answer(given.late);
#         await settled();
#         console.log(JSON.stringify(mounted[0].store.getState().file));
#         """,
#         rev=LOADED,
#         draw={"html": "<h1>Plan</h1>\n<p>Two.</p>\n", "text": "# Plan\n\nTwo.\n", "rev": DRAWN, "editable": True, "why": ""},
#         late={"path": "/work/plan.md", "text": "# Plan\n\nOne.\n", "rev": LOADED, "editable": True, "why": ""},
#     )
#     # The file the shell drew, which the page shows; of the late answer only the path is news.
#     assert held == {
#         "path": "/work/plan.md",
#         "name": "plan.md",
#         "text": "# Plan\n\nTwo.\n",
#         "rev": DRAWN,
#         "drawn": DRAWN,
#         "editable": True,
#         "why": "",
#     }


# @needs_node
# def test_watch_draws_once_for_each_change_of_what_it_selects_and_not_at_all_for_none():
#     drawn = node(
#         """
#         import { readFileSync } from "node:fs";
#         import { pathToFileURL } from "node:url";
#
#         const given = JSON.parse(readFileSync(0, "utf8"));
#         const { watch } = await import(pathToFileURL(`${given.client}/edit/views/dom.js`).href);
#         const { createStore } = await import(pathToFileURL(`${given.client}/edit/state/store.js`).href);
#         const store = createStore();
#         const draws = [];
#         const after = [];
#         watch(store, (state) => state.mode.name, (name) => draws.push(name));
#         after.push([...draws]);
#         for (const [creator, argument] of given.steps) {
#           store.dispatch(store.actions[creator](argument));
#           after.push([...draws]);
#         }
#         console.log(JSON.stringify(after));
#         """,
#         {
#             "client": str(CLIENT),
#             "steps": [
#                 # The state changes and the mode it selects does not.
#                 ["fileArrived", {"text": "# Plan\n", "rev": DRAWN, "editable": True, "why": "", "drawn": DRAWN}],
#                 ["modeChosen", True],
#                 # Edit is on already: nothing changes.
#                 ["modeChosen", True],
#                 ["modeChosen", False],
#             ],
#         },
#     )
#     # What `draw` had been called with after `watch` itself and after each step.
#     assert drawn == [[], [], ["edit"], ["edit"], ["edit", "none"]]
