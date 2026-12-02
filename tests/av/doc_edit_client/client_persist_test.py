"""`persist.js` keeps the client's mode and open box in the tab's session storage under
`"av-edit:" + the page id`, sends `restored` once after the first arrival, writes the value at each
change of the mode or the box, and tells the page once when the storage refuses a write of a state
that holds a box. The module runs in node through `run_node`, on a fake storage and a store of the
test's own making that the bodies below write."""

import json

# A store of the test's own making (a state it sets, listeners it fires, a dispatch that keeps what
# it was sent, creators that answer their name and arguments) and a storage that records its calls.
PRELUDE = """
const { start } = await load("effects/persist.js");
const CREATORS = ["restored", "draftNotKept"];
const PAGE = "PAGEID.signature";
const KEY = "av-edit:" + PAGE;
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
const makeStorage = (held = {}, refuse = false) => ({
  calls: [],
  held,
  getItem(key) {
    this.calls.push(["get", key]);
    return held[key] ?? null;
  },
  setItem(key, value) {
    this.calls.push(["set", key, value]);
    if (refuse) throw new Error("quota");
    held[key] = value;
  },
});
const stateWith = (rev, mode, block) => ({ file: { rev }, mode, block, notice: null });
const makePage = (state, storage) => {
  const made = makeStore(state);
  start(made.store, { storage, page: PAGE });
  return made;
};
const BOX = { lines: "6-7", was: "old\\ntext", draft: "my\\ntext", phase: "open", from: null, said: null, disk: null };
const REV = "f".repeat(64);
"""

BOX = {"lines": "6-7", "was": "old\ntext", "draft": "my\ntext", "phase": "open", "from": None, "said": None, "disk": None}
KEY = "av-edit:PAGEID.signature"


def stored(mode, block) -> str:
    """The stored value of a state, as the module writes it."""
    return json.dumps({"mode": mode, "block": block}, separators=(",", ":"))


def test_what_is_stored_comes_back_as_the_same_mode_and_box(run_node):
    out = run_node(
        PRELUDE
        + """
const storage = makeStorage();
// The page: Edit turns on, a box opens with a draft, each change is stored.
const first = makePage(stateWith(REV, { name: "none" }, null), storage);
first.set(stateWith(REV, { name: "edit" }, null));
first.set(stateWith(REV, { name: "edit" }, { ...BOX }));
const written = storage.held[KEY];
// The reload: a second page on the same storage. A change before the first arrival writes
// nothing, so the stored state waits whole; the arrival restores it.
const second = makePage(stateWith(null, { name: "none" }, null), storage);
second.set(stateWith(null, { name: "edit" }, null));
const untouched = storage.held[KEY];
second.set(stateWith(REV, { name: "edit" }, { ...BOX }));
// Later changes send it no more: restored was once.
second.set(stateWith("a".repeat(64), { name: "edit" }, { ...BOX }));
// A store that already holds a file restores at start, before any change.
const third = makePage(stateWith("e".repeat(64), { name: "none" }, null), makeStorage({ [KEY]: written }));
return {
  first: first.sent,
  second: second.sent,
  third: third.sent,
  written,
  untouched,
  gets: storage.calls.filter((c) => c[0] === "get").map((c) => c[1]),
};
"""
    )
    mode, block = {"name": "edit"}, BOX
    assert out["first"] == []  # nothing was stored for it to restore
    assert out["written"] == stored(mode, block)
    # The key was read before anything was written, for this page and its reload.
    assert out["gets"] == [KEY, KEY]
    assert out["untouched"] == out["written"]  # a change before the first arrival clobbers nothing
    restored = {"creator": "restored", "args": [{"mode": mode, "block": block}]}
    assert out["second"] == [restored]
    assert out["third"] == [restored]


# def test_a_storage_that_holds_anything_else_opens_the_page_fresh(run_node):
#     out = run_node(
#         PRELUDE
#         + """
# const cases = {
#   "text that is not JSON": "{not json",
#   "a string of JSON": "\\"a string\\"",
#   "a list": "[1, 2]",
#   "a mode that is no object": "{\\"mode\\":\\"edit\\",\\"block\\":null}",
#   "a mode name that is no string": "{\\"mode\\":{\\"name\\":1},\\"block\\":null}",
#   "a missing key": "{\\"mode\\":{\\"name\\":\\"edit\\"}}",
#   "a block that is no object": "{\\"mode\\":{\\"name\\":\\"edit\\"},\\"block\\":\\"x\\"}",
# };
# const sent = {};
# for (const [what, held] of Object.entries(cases)) {
#   const page = makePage(stateWith(REV, { name: "none" }, null), makeStorage({ [KEY]: held }));
#   page.set(stateWith(REV, { name: "none" }, null));
#   sent[what] = page.sent;
# }
# // Another page's state lies under another page's key, so this page does not read it.
# {
#   const storage = makeStorage({ "av-edit:OTHER": JSON.stringify({ mode: { name: "edit" }, block: { ...BOX } }) });
#   const page = makePage(stateWith(null, { name: "none" }, null), storage);
#   page.set(stateWith(REV, { name: "none" }, null));
#   sent["another page's state"] = page.sent;
# }
# // A getItem that throws is the same as anything else: a new page, nothing thrown.
# {
#   const storage = {
#     calls: [],
#     getItem() {
#       throw new Error("denied");
#     },
#     setItem(key, value) {
#       this.calls.push(["set", key, value]);
#     },
#   };
#   const page = makePage(stateWith(REV, { name: "none" }, null), storage);
#   page.set(stateWith(REV, { name: "edit" }, null));
#   sent["a getItem that throws"] = page.sent;
# }
# return sent;
# """
#     )
#     assert out == {what: [] for what in out}


# def test_a_draft_the_storage_refuses_is_told_as_not_kept_across_a_reload(run_node):
#     out = run_node(
#         PRELUDE
#         + """
# const storage = makeStorage({}, true); // every setItem throws
# const page = makePage(stateWith(REV, { name: "none" }, null), storage);
# // A refused write of a state with no box sends nothing.
# page.set(stateWith(REV, { name: "edit" }, null));
# // A draft typed: the first refused write of a state that holds a box sends draftNotKept.
# page.set(stateWith(REV, { name: "edit" }, { ...BOX }));
# // Later refused writes are tried all the same, and tell the page no more.
# page.set(stateWith(REV, { name: "edit" }, { ...BOX, draft: "more\\ntext" }));
# return { sent: page.sent, sets: storage.calls.filter((c) => c[0] === "set").length };
# """
#     )
#     assert out["sent"] == [{"creator": "draftNotKept", "args": []}]
#     assert out["sets"] == 3
