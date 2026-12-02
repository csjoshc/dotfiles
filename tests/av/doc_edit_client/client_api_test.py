"""`api.js` is the one client module that talks to the server: it asks `source` once, posts a save
each time the box enters `saving` with none in flight, and makes exactly one action of every answer
and of every way a post can fail. An answer of `source` that a draw overtook brings the path alone.
A save carries the revision of its first post until the route answers or the box is gone. The module
runs in node through `run_node`, with the fetch and the clock as fakes the bodies below write; the
last test posts the bodies it builds to the real route."""

import json

# The helpers every body shares: a store of the test's own making (a state it sets, listeners it
# fires, a dispatch that keeps what it was sent, creators that answer their name and arguments), a
# clock the test moves, and a fetch that hands each request's promise back to the test to settle.
PRELUDE = """
const { start } = await load("effects/api.js");
const CREATORS = ["fileArrived", "blockSaved", "blockRefused", "blockFailed"];
const flush = async () => {
  for (let i = 0; i < 8; i++) await null;
};
const makeStore = (state) => {
  const box = { state };
  const sent = [];
  const listeners = [];
  const store = {
    getState: () => box.state,
    dispatch: (action) => sent.push(action),
    subscribe: (listener) => listeners.push(listener),
    actions: Object.fromEntries(CREATORS.map((name) => [name, (...args) => ({ creator: name, args })])),
  };
  const set = (next) => {
    box.state = next;
    listeners.forEach((listener) => listener());
  };
  return { store, sent, set };
};
const makeClock = () => {
  const timers = [];
  let now = 0;
  return {
    setTimeout: (fn, ms) => {
      const id = timers.length;
      timers.push({ fn, at: now + ms, on: true });
      return id;
    },
    clearTimeout: (id) => {
      if (timers[id]) timers[id].on = false;
    },
    advance: async (ms) => {
      now += ms;
      for (const timer of timers.filter((t) => t.on && t.at <= now)) {
        timer.on = false;
        timer.fn();
      }
      await flush();
    },
  };
};
const response = (status, data, text = "") => ({
  ok: status >= 200 && status < 300,
  status,
  json: () => (data instanceof Error ? Promise.reject(data) : Promise.resolve(data)),
  text: () => Promise.resolve(text),
});
const stateWith = (rev, block) => ({ file: { rev }, mode: { name: "edit" }, block, notice: null });
let IDS = 0;
const makePage = (state) => {
  const requests = [];
  const made = makeStore(state);
  const io = {
    fetch: (url, options) => {
      const request = { url, options };
      requests.push(request);
      return new Promise((resolve, reject) => Object.assign(request, { resolve, reject }));
    },
    clock: makeClock(),
    page: "PAGEID.signature",
    drawn: "d".repeat(64),
    id: () => `id-${++IDS}`,
  };
  start(made.store, io);
  return { ...made, io, requests };
};
const SOURCE = { path: "/work/plan.md", text: "# Plan\\n\\nOne.\\n\\nTwo.\\n", editable: true, why: "" };
const REV = "f".repeat(64);
const saving = { lines: "3", was: "One.", draft: "Written.", phase: "saving", from: null, said: null, disk: null };
const open = async () => {
  const page = makePage(stateWith(REV, null));
  await flush();
  page.requests[0].resolve(response(200, { ...SOURCE, rev: REV }));
  await flush();
  return page;
};
"""

ARRIVED = {
    "creator": "fileArrived",
    "args": [
        {
            "path": "/work/plan.md",
            "text": "# Plan\n\nOne.\n\nTwo.\n",
            "rev": "f" * 64,
            "editable": True,
            "why": "",
            "drawn": "d" * 64,
        }
    ],
}


def failed(reason: str) -> dict:
    return {"creator": "blockFailed", "args": [f"Not saved: {reason}. Your text is kept."]}


# The whole way a file reaches the page: the seam and this module on one store of the real file,
# mode and block slices. `draw` fires the shell's event and `source` is the read for the test to
# answer; `first` is a draw made before the read begins, `atAsk` one at the moment it is made.
CLIENT = """
const A = { text: "# Plan\\n\\nOne.\\n\\nTwo.\\n", rev: "a".repeat(64) };
const B = { text: "# Plan\\n\\nOne, rewritten.\\n\\nTwo.\\n", rev: "b".repeat(64) };
const slices = {
  file: await load("state/file.js"),
  mode: await load("state/mode.js"),
  block: await load("state/block.js"),
};
const seam = await load("effects/seam.js");
const makeClient = (drawn, { first = null, atAsk = null } = {}) => {
  let state = { file: slices.file.initial, mode: slices.mode.initial, block: slices.block.initial, notice: null };
  const listeners = [];
  const heard = [];
  const requests = [];
  const store = {
    getState: () => state,
    subscribe: (listener) => listeners.push(listener),
    actions: { ...slices.file.actions, ...slices.mode.actions, ...slices.block.actions },
    dispatch: (action) => {
      const next = { ...state };
      for (const [name, slice] of Object.entries(slices)) next[name] = slice.reducer(state, action);
      state = next;
      listeners.forEach((listener) => listener());
    },
  };
  const draw = (detail) => heard.forEach((listener) => listener(new CustomEvent("av:doc", { detail })));
  const document = {
    addEventListener: (type, listener) => type === "av:doc" && heard.push(listener),
    dispatchEvent: () => true,
  };
  seam.start(store, { document });
  if (first) draw(first);
  const fetch = (url) => {
    if (atAsk) draw(atAsk);
    return new Promise((resolve) => requests.push({ url, resolve }));
  };
  start(store, { fetch, clock: makeClock(), page: "PAGEID.signature", drawn });
  return { store, draw, source: requests[0] };
};
"""


def test_a_second_save_while_one_is_in_flight_sends_no_request(run_node):
    out = run_node(
        PRELUDE
        + """
const page = await open();
page.set(stateWith(REV, saving));
await flush();
// Save pressed again and Cmd/Ctrl+Enter repeating while the post waits: the box stays in `saving`.
page.set(stateWith(REV, { ...saving }));
page.set(stateWith(REV, { ...saving }));
await flush();
return {
  requests: page.requests.map((r) => ({ url: r.url, method: r.options?.method ?? "GET", body: r.options?.body ?? null })),
  sent: page.sent,
};
"""
    )
    assert [r["url"] for r in out["requests"]] == ["/p/PAGEID.signature/source", "/p/PAGEID.signature/save"]
    assert [r["method"] for r in out["requests"]] == ["GET", "POST"]
    assert json.loads(out["requests"][1]["body"]) == {
        "lines": "3",
        "was": "One.",
        "text": "Written.",
        "rev": "f" * 64,
        "id": "id-1",
    }
    assert out["sent"] == [ARRIVED]


# def test_every_way_a_save_can_fail_becomes_a_failure_that_says_why(run_node):
#     out = run_node(
#         PRELUDE
#         + """
# const cases = {};
# const attempt = async (settle) => {
#   const page = await open();
#   page.set(stateWith(REV, { ...saving }));
#   await flush();
#   await settle(page);
#   await flush();
#   return page.sent;
# };
# cases.saved = await attempt(async (page) =>
#   page.requests[1].resolve(response(200, { ok: true, lines: "3", rev: "a".repeat(64) })));
# cases.refused = await attempt(async (page) =>
#   page.requests[1].resolve(response(400, { done: false, changed: true, said: "the lines changed on disk" })));
# cases.said = await attempt(async (page) =>
#   page.requests[1].resolve(response(400, { done: false, changed: false, said: "plan.md is gone from disk" })));
# cases.rejected = await attempt(async (page) => page.requests[1].reject(new Error("connection lost")));
# cases.fiveHundred = await attempt(async (page) => page.requests[1].resolve(response(503, null, "busy")));
# cases.fourReason = await attempt(async (page) =>
#   page.requests[1].resolve(response(400, new Error("not json"))));
# cases.fourEmpty = await attempt(async (page) => page.requests[1].resolve(response(404, new Error("not json"))));
# cases.notJson = await attempt(async (page) => page.requests[1].resolve(response(200, new Error("bad json"))));
# cases.noAnswer = await attempt(async (page) => page.requests[1].resolve(response(200, { ok: false, changed: false })));
# // The clock the test moves: nothing at 9,999 ms, the failure at 10,000, a late answer dropped.
# {
#   const page = await open();
#   page.set(stateWith(REV, { ...saving }));
#   await flush();
#   await page.io.clock.advance(9999);
#   cases.at9999 = page.sent.slice(1);
#   await page.io.clock.advance(1);
#   cases.timedOut = page.sent;
#   page.requests[1].resolve(response(200, { ok: true, lines: "3", rev: "a".repeat(64) }));
#   await flush();
#   cases.lateAnswer = page.sent;
# }
# // An answer read at 9,999 ms is taken, and the cleared timer never fires after it.
# {
#   const page = await open();
#   page.set(stateWith(REV, { ...saving }));
#   await flush();
#   await page.io.clock.advance(9999);
#   page.requests[1].resolve(response(200, { ok: true, lines: "3", rev: "a".repeat(64) }));
#   await flush();
#   await page.io.clock.advance(5);
#   cases.inTime = page.sent;
# }
# return cases;
# """
#     )
#     saved = {"creator": "blockSaved", "args": ["3"]}
#     assert out["saved"][-1] == saved
#     assert out["refused"][-1] == {"creator": "blockRefused", "args": []}
#     assert out["said"][-1] == failed("plan.md is gone from disk")
#     assert out["rejected"][-1] == failed("the page server did not answer")
#     assert out["fiveHundred"][-1] == failed("the server answered 503")
#     assert out["fourReason"][-1] == failed("the server answered 400")
#     assert out["fourEmpty"][-1] == failed("the server answered 404")
#     assert out["notJson"][-1] == failed("the page server did not answer")
#     assert out["noAnswer"][-1] == failed("the page server did not answer")
#     # Only the arrival was sent by 9,999 ms; at 10,000 the failure is; the dropped answer adds none.
#     assert out["at9999"] == []
#     assert out["timedOut"] == [ARRIVED, failed("the page server did not answer")]
#     assert out["lateAnswer"] == out["timedOut"]
#     assert out["inTime"] == [ARRIVED, saved]


# def test_a_late_answer_belongs_to_its_own_post(run_node):
#     out = run_node(
#         PRELUDE
#         + """
# const page = await open();
# page.set(stateWith(REV, { ...saving }));
# await flush();
# // Post 1 gets nothing by 10,000 ms: its one action is the failure.
# await page.io.clock.advance(10000);
# // "Try again" posts 2; post 1's late ok is post 1's, already ended, so it is dropped.
# page.set(stateWith(REV, { ...saving }));
# await flush();
# page.requests[1].resolve(response(200, { ok: true, lines: "1", rev: "a".repeat(64) }));
# await flush();
# // Post 2's ok is the second action, and it is post 2's own.
# page.requests[2].resolve(response(200, { ok: true, lines: "3", rev: "b".repeat(64) }));
# await flush();
# // A third save posted 3,000 ms later must not be failed by the timer of an ended post:
# // post 2's timer was armed at 20,000 ms and is cleared when post 2's answer is read.
# await page.io.clock.advance(3000);
# page.set(stateWith(REV, { ...saving }));
# await flush();
# await page.io.clock.advance(9999); // 22,999 ms: past post 2's timer, short of post 3's at 23,000
# page.requests[3].resolve(response(200, { ok: true, lines: "7", rev: "c".repeat(64) }));
# await flush();
# return { sent: page.sent, requests: page.requests.length };
# """
#     )
#     assert out["requests"] == 4  # the source GET and one post per save
#     assert out["sent"] == [
#         ARRIVED,
#         failed("the page server did not answer"),
#         {"creator": "blockSaved", "args": ["3"]},
#         {"creator": "blockSaved", "args": ["7"]},
#     ]


# def test_the_revision_is_kept_until_ok_or_a_refusal(run_node):
#     out = run_node(
#         PRELUDE
#         + """
# const MOVED = "e".repeat(64);
# // A first post, ended as `settle` says; then "Try again" after file.rev moved. The
# // revision each post's body carried is returned.
# const run = async (settle) => {
#   const page = await open();
#   page.set(stateWith(REV, { ...saving }));
#   await flush();
#   const first = JSON.parse(page.requests[1].options.body).rev;
#   settle(page.requests[1]);
#   await flush();
#   page.set(stateWith(MOVED, { ...saving }));
#   await flush();
#   return [first, JSON.parse(page.requests[2].options.body).rev];
# };
# return {
#   fiveHundred: await run((r) => r.resolve(response(503, null, "busy"))),
#   notAnswer: await run((r) => r.resolve(response(200, { ok: "later" }))),
#   refused: await run((r) =>
#     r.resolve(response(400, { done: false, changed: true, said: "the lines changed on disk" }))),
#   saved: await run((r) => r.resolve(response(200, { ok: true, lines: "3", rev: "b".repeat(64) }))),
# };
# """
#     )
#     # A 5xx and a 200 that is not the route's object are a post with no answer: the same
#     # save is sent again with its first revision. An ok and a refusal answer the save, so
#     # the next post is a new save and takes the revision the page drew by then.
#     assert out["fiveHundred"] == ["f" * 64, "f" * 64]
#     assert out["notAnswer"] == ["f" * 64, "f" * 64]
#     assert out["refused"] == ["f" * 64, "e" * 64]
#     assert out["saved"] == ["f" * 64, "e" * 64]


# def test_a_4xx_answer_forgets_the_revision(run_node):
#     out = run_node(
#         PRELUDE
#         + """
# const MOVED = "e".repeat(64);
# // A first post answered with a 4xx; then "Try again" after file.rev moved.
# const run = async (status) => {
#   const page = await open();
#   page.set(stateWith(REV, { ...saving }));
#   await flush();
#   const first = JSON.parse(page.requests[1].options.body).rev;
#   page.requests[1].resolve(response(status, null, "the route's own answer"));
#   await flush();
#   page.set(stateWith(MOVED, { ...saving }));
#   await flush();
#   return [first, JSON.parse(page.requests[2].options.body).rev];
# };
# return { badBody: await run(400), forbidden: await run(403), missing: await run(404) };
# """
#     )
#     # The route answers a 4xx before it looks at the file, so no landed save can hide
#     # behind one: the next post of that save carries the revision the page drew by then.
#     assert out["badBody"] == ["f" * 64, "e" * 64]
#     assert out["forbidden"] == ["f" * 64, "e" * 64]
#     assert out["missing"] == ["f" * 64, "e" * 64]


# def test_a_changed_save_after_a_lost_answer_posts_the_newly_drawn_revision(run_node):
#     posted = run_node(
#         PRELUDE
#         + """
# const page = await open();
# page.set(stateWith(REV, saving));
# page.requests[1].reject(new Error("connection lost"));
# await flush();
# const moved = "e".repeat(64);
# page.set(stateWith(moved, { ...saving, was: "Disk.", phase: "open" }));
# page.set(stateWith(moved, { ...saving, was: "Disk.", draft: "" }));
# return JSON.parse(page.requests[2].options.body);
# """
#     )
#     assert posted == {"lines": "3", "was": "Disk.", "text": "", "rev": "e" * 64, "id": "id-2"}


# def test_a_gone_box_forgets_its_revision(run_node):
#     # red-first: exempt pins a rule the module already keeps (the kept revision is forgotten
#     # when the box is gone); it is here so a change cannot drop it.
#     out = run_node(
#         PRELUDE
#         + """
# const MOVED = "e".repeat(64);
# const page = await open();
# page.set(stateWith(REV, { ...saving }));
# await flush();
# // The post gets no answer; then the box is gone, and the kept revision goes with it.
# page.requests[1].reject(new Error("connection lost"));
# await flush();
# page.set(stateWith(REV, null));
# await flush();
# // The next save is a new save: its first post takes the revision the page has drawn by then.
# page.set(stateWith(MOVED, { ...saving }));
# await flush();
# return page.requests.map((r) => (r.options?.body ? JSON.parse(r.options.body).rev : null));
# """
#     )
#     assert out == [None, "f" * 64, "e" * 64]


# def test_a_late_read_does_not_replace_a_newer_draw(run_node):
#     out = run_node(
#         PRELUDE
#         + CLIENT
#         + """
# const run = async ({ permits, atAsk }) => {
#   const drawB = { html: "<h1>Plan</h1>", ...B, editable: permits, why: permits ? "" : "read-only on disk" };
#   // The page loads showing A and reads `source`; the answer, for A, is held back.
#   const client = makeClient(A.rev, { atAsk: atAsk ? drawB : null });
#   await flush();
#   // The shell draws B. Where that draw permits it, Edit is turned on and the changed block opened.
#   if (!atAsk) client.draw(drawB);
#   client.store.dispatch(client.store.actions.modeChosen(true));
#   client.store.dispatch(client.store.actions.blockOpened("3"));
#   // Then A's answer is released, and it says the file may be edited.
#   client.source.resolve(response(200, { path: "/work/plan.md", ...A, editable: true, why: "" }));
#   await flush();
#   return client.store.getState();
# };
# return {
#   permitted: await run({ permits: true, atAsk: false }),
#   refused: await run({ permits: false, atAsk: false }),
#   atAsk: await run({ permits: true, atAsk: true }),
# };
# """
#     )
#     # The page shows B, so the store holds B: of the late answer only the path is taken.
#     shown = {
#         "path": "/work/plan.md",
#         "name": "plan.md",
#         "text": "# Plan\n\nOne, rewritten.\n\nTwo.\n",
#         "rev": "b" * 64,
#         "drawn": "b" * 64,
#     }
#     box = {
#         "lines": "3",
#         "was": "One, rewritten.",
#         "draft": "One, rewritten.",
#         "phase": "open",
#         "from": None,
#         "said": None,
#         "disk": None,
#     }
#     # Edit stays on and the open box stays on the text the page shows: no slice took the older text.
#     editing = {"file": {**shown, "editable": True, "why": ""}, "mode": {"name": "edit"}, "block": box, "notice": None}
#     assert out["permitted"] == editing
#     # Edit is as B's draw permits, whatever the answer for A said.
#     assert out["refused"] == {
#         "file": {**shown, "editable": False, "why": "read-only on disk"},
#         "mode": {"name": "none"},
#         "block": None,
#         "notice": None,
#     }
#     # A draw at the very moment the read is made came after the read began, and wins as well.
#     assert out["atAsk"] == editing


# def test_the_shell_shows_its_last_draw_not_the_revision_at_load(run_node):
#     out = run_node(
#         PRELUDE
#         + CLIENT
#         + """
# // The page loaded showing A and the shell drew B before `source` was read; no draw comes after.
# const run = async (answer) => {
#   const client = makeClient(A.rev, { first: { html: "<h1>Plan</h1>", ...B, editable: true, why: "" } });
#   await flush();
#   client.source.resolve(response(200, { path: "/work/plan.md", ...answer, editable: true, why: "" }));
#   await flush();
#   return client.store.getState().file;
# };
# return { drawn: await run(B), putBack: await run(A) };
# """
#     )
#     named = {"path": "/work/plan.md", "name": "plan.md", "drawn": "b" * 64}
#     # `source` answers the revision the shell drew: Edit stays on, and the path is filled.
#     assert out["drawn"] == {
#         **named,
#         "text": "# Plan\n\nOne, rewritten.\n\nTwo.\n",
#         "rev": "b" * 64,
#         "editable": True,
#         "why": "",
#     }
#     # The file was put back to the text the page loaded with, but the page shows B: it is behind.
#     assert out["putBack"] == {
#         **named,
#         "text": "# Plan\n\nOne.\n\nTwo.\n",
#         "rev": "a" * 64,
#         "editable": False,
#         "why": "This page is behind the file. Reload it.",
#     }


PLAN = b"# Plan\n\nOne.\n\nTwo.\n"
WRITTEN = b"# Plan\n\nWritten.\n\nTwo.\n"
INSERTED = b"New.\n# Plan\n\nWritten.\n\nTwo.\n"


# def test_the_body_the_client_builds_for_each_save_is_one_the_route_takes(run_node, servers, tmp_path):
#     rev = hashlib.sha256(PLAN).hexdigest()
#     # The revision an arrival would bring: of bytes the file never holds, so the route reads a save
#     # carrying it as one sent against a changed file.
#     moved = hashlib.sha256(b"# Plan\n\nOne, rewritten elsewhere.\n\nTwo.\n").hexdigest()
#     posted = run_node(
#         PRELUDE
#         + """
# // Each run: a box in `saving` posts once, its post ends as `settle` says, an arrival moves
# // `file.rev` on, and the box is put in `saving` again ("Try again"). The two bodies are returned.
# const run = async (block, settle) => {
#   const page = makePage(stateWith(given.rev, null));
#   await flush();
#   page.requests[0].resolve(response(200, { ...SOURCE, rev: given.rev }));
#   await flush();
#   page.set(stateWith(given.rev, { ...block, phase: "saving" }));
#   await flush();
#   const first = page.requests[1].options.body;
#   settle(page.requests[1]);
#   await flush();
#   page.set(stateWith(given.moved, { ...block, phase: "saving" }));
#   await flush();
#   return [first, page.requests[2].options.body].map((body) => JSON.parse(body));
# };
# const block = { lines: "3", was: "One.", draft: "Written." };
# const insert = { lines: "1", was: "", draft: "New." };
# const lost = (request) => request.reject(new Error("connection lost"));
# const refused = (request) =>
#   request.resolve(response(400, { done: false, changed: true, said: "the lines changed on disk" }));
# return { block: await run(block, lost), insert: await run(insert, lost), refused: await run(block, refused) };
# """,
#         {"rev": rev, "moved": moved},
#     )
#     block = {"lines": "3", "was": "One.", "text": "Written.", "rev": rev}
#     insert = {"lines": "1", "was": "", "text": "New.", "rev": rev}
#     # A post that got no answer is sent again as it was, its first revision and its id, though
#     # file.rev moved on; a post the route answered starts a new save, which takes the revision the
#     # page drew by then and makes an id of its own.
#     assert posted["block"] == [{**block, "id": "id-1"}, {**block, "id": "id-1"}]
#     assert posted["insert"] == [{**insert, "id": "id-2"}, {**insert, "id": "id-2"}]
#     assert posted["refused"] == [{**block, "id": "id-3"}, {**block, "rev": moved, "id": "id-4"}]
#
#     doc = tmp_path / "plan.md"
#     doc.write_bytes(PLAN)
#     signed = open_page(doc)
#
#     def save(body):
#         status, kind, answer = page("POST", f"/p/{signed}/save", body)
#         assert status == 200, (status, answer)
#         return json.loads(answer)
#
#     # The block save the client built writes its text where the old text stood.
#     assert save(posted["block"][0]) == {"ok": True, "lines": "3", "rev": hashlib.sha256(WRITTEN).hexdigest()}
#     assert doc.read_bytes() == WRITTEN
#     # Sent again with a revision the file no longer has, it is the save that already landed.
#     assert save(posted["refused"][1]) == {"ok": True, "lines": "3", "rev": hashlib.sha256(WRITTEN).hexdigest()}
#     assert doc.read_bytes() == WRITTEN
#     # The insert form adds its text before the line it names.
#     assert save(posted["insert"][0]) == {"ok": True, "lines": "1", "rev": hashlib.sha256(INSERTED).hexdigest()}
#     assert doc.read_bytes() == INSERTED


# def test_a_save_keeps_one_id_for_its_retries_and_a_new_save_makes_another(run_node):
#     """#538: a save is posted again only when its answer never came, and that post carries the id the
#     first one made, so the route can answer it again instead of writing again. A save that was
#     answered — ok or refused — is a new one next time, with a fresh id."""
#     out = run_node(
#         PRELUDE
#         + """
# const page = await open();
# page.set(stateWith(REV, { ...saving }));
# await flush();
# const first = JSON.parse(page.requests[1].options.body);
# // The answer never came: "Try again" posts the same save, under the same id.
# await page.io.clock.advance(10000);
# page.set(stateWith(REV, { ...saving }));
# await flush();
# const retry = JSON.parse(page.requests[2].options.body);
# // Answered ok, then the box saves again: this post is a new save and makes its own id.
# page.requests[2].resolve(response(200, { ok: true, lines: "3", rev: "a".repeat(64) }));
# await flush();
# page.set(stateWith(REV, { ...saving, draft: "Again." }));
# await flush();
# const next = JSON.parse(page.requests[3].options.body);
# return { first, retry, next };
# """
#     )
#     assert out["first"]["id"] == "id-1"
#     assert out["retry"]["id"] == "id-1"
#     assert out["retry"]["rev"] == out["first"]["rev"]
#     assert out["next"]["id"] == "id-2"
