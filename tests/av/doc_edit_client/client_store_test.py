"""`store.js` composes the four slices into the client's one store: `reducer` hands each
slice's reducer the same whole state and answers the state object it was given when nothing
changed, `invariants` checks the five rules of the state section after every action, and
`createStore` answers `getState`, `dispatch`, `subscribe` and the 17 action creators. The
module runs in node through `run_node`; a body that throws fails its test, so a test that
expects a throw catches it in the body and returns the message."""


# The module's exports and an arrival as `fileArrived` takes it, shared by the bodies below.
STORE = """
const store = await load("state/store.js");
const ACT = store.createStore().actions;
const ARRIVAL = { path: "/p/plan.md", text: "a\\nb\\nc\\nd\\n", rev: "r1", editable: true, why: "", drawn: "r1" };
const started = () => {
  const s = store.createStore();
  s.dispatch(ACT.fileArrived(ARRIVAL));
  return s;
};
"""


def test_the_store_throws_on_a_state_that_breaks_a_rule(run_node):
    out = run_node(
        STORE
        + """
// A reduce that answers a state whose mode is `edit` over a file that may not be edited: the
// one way to make the store throw, since the slices keep the rules by construction.
const broken = (state, action) =>
  action.type === "bad" ? { ...state, file: { ...state.file, editable: false } } : store.reducer(state, action);
const s = store.createStore(broken);
s.dispatch(ACT.fileArrived(ARRIVAL));
s.dispatch(ACT.modeChosen(true)); // a valid state: the file is editable, Edit is on
const kept = s.getState();
let message = null;
try {
  s.dispatch({ type: "bad" });
} catch (e) {
  message = e.message;
}
return { message, kept: s.getState() === kept, mode: s.getState().mode.name };
"""
    )
    assert out["message"] is not None
    assert out["kept"] is True  # the action was dropped: the state is the very object from before
    assert out["mode"] == "edit"


# @pytest.mark.parametrize(
#     "rule",
#     [1, 2, 3, 4, 5],
#     ids=[
#         "the file is editable while its revision is not the drawn one",
#         "Edit is on for a file that is not editable",
#         "an open box's old text is not the file's text at its lines",
#         "a saving box's draft is its old text",
#         "disk is set outside stale and from outside asking",
#     ],
# )
# def test_each_rule_is_reported_when_a_state_breaks_it(run_node, rule):
#     message = run_node(
#         STORE
#         + """
# const good = {
#   file: { path: "/p/plan.md", name: "plan.md", text: "a\\nb\\nc\\nd\\n", rev: "r1", drawn: "r1", editable: true, why: "" },
#   mode: { name: "none" },
#   block: { lines: "2", was: "b", draft: "b", phase: "open", from: null, said: null, disk: null },
#   notice: null,
# };
# const broken = {
#   // Each state breaks the one rule it is named for and no other.
#   1: { ...good, file: { ...good.file, drawn: "older" } },
#   2: { ...good, file: { ...good.file, editable: false }, mode: { name: "edit" } },
#   3: { ...good, block: { ...good.block, was: "gone", draft: "gone" } },
#   4: { ...good, block: { ...good.block, phase: "saving" } },
#   5: { ...good, block: { ...good.block, disk: "the text on disk" } },
# }[given];
# let message = null;
# try {
#   store.invariants(broken);
# } catch (e) {
#   message = e.message;
# }
# // A state that keeps all five makes `invariants` return; a `stale` box's disk and an `asking`
# // box's `from` are set exactly where they should be.
# const kept = [
#   good,
#   { ...good, block: { ...good.block, phase: "stale", disk: "on disk" } },
#   { ...good, block: { ...good.block, phase: "asking", from: "stale" } },
# ].map((state) => store.invariants(state));
# return { message, kept };
# """,
#         rule,
#     )
#     assert message["message"] is not None and f"invariant {rule}" in message["message"]
#     assert message["kept"] == [None, None, None]


# def test_the_slices_make_every_action_the_store_takes_and_no_other(run_node):
#     out = run_node(
#         STORE
#         + """
# const s = store.createStore();
# const names = Object.keys(s.actions).sort();
# // Each creator answers an action whose `type` is its own name.
# const arg = { fileArrived: {}, restored: { mode: null, block: null } };
# const types = Object.fromEntries(names.map((n) => [n, s.actions[n](arg[n] ?? "x").type]));
# // An action of any other `type` returns the very state it was handed.
# const unknown = ["not an action", "fileArrived2", "blockOpened ", "", "restored "].map(
#   (type) => store.reducer(store.initial, { type }) === store.initial
# );
# return { names, types, unknown };
# """
#     )
#     assert out["names"] == sorted(
#         "fileArrived modeChosen modeMirrored blockOpened blockTyped blockSaveAsked blockSaved "
#         "blockRefused blockFailed cancelAsked discardChosen keepChosen diskTextTaken "
#         "diskTextReplaced restored draftNotKept noticeClosed".split()
#     )
#     assert out["types"] == {name: name for name in out["names"]}
#     assert out["unknown"] == [True] * 5


# def test_every_state_a_sequence_of_actions_reaches_keeps_the_rules(run_node):
#     failures = run_node(
#         STORE
#         + """
# // A seeded generator (mulberry32, a fixed seed): a failure names its sequence.
# let seed = 305419896;
# const rand = () => {
#   seed = (seed + 0x6d2b79f5) | 0;
#   let t = Math.imul(seed ^ (seed >>> 15), 1 | seed);
#   t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
#   return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
# };
# const pick = (pool) => pool[Math.floor(rand() * pool.length)];
# // A small pool each: a few texts, lines inside and past them, both values of each boolean.
# const texts = ["a\\nb\\nc\\nd\\ne\\n", "a\\nx\\nb\\nc\\n", "a\\nb\\n", "one\\n", "a\\n\\nb\\nc\\n", ""];
# const revs = ["r1", "r2", "r3", "r4"];
# const lineses = ["1", "2", "3", "5", "2-3", "1-2", "9", "4-5"];
# const drafts = ["B", "new\\ntext", "", "b", " ", "a\\nb"];
# const saids = ["Not saved: the file changed. Your text is kept.", "Not saved: read-only on disk. Your text is kept."];
# const storedBoxes = [
#   null,
#   { lines: "2", was: "b", draft: "B", phase: "open", from: null, said: null, disk: null },
#   { lines: "2", was: "b", draft: "B", phase: "saving", from: null, said: null, disk: null },
#   { lines: "3", was: "c", draft: "c", phase: "failed", from: null, said: "x", disk: null },
#   "junk",
#   { lines: "9", was: "?", draft: "?", phase: "gone", from: null, said: null, disk: null },
# ];
# const storedModes = [{ name: "edit" }, { name: "none" }, { name: "comment" }, null, "x"];
# const args = {
#   fileArrived: () => {
#     const rev = pick(revs);
#     return {
#       path: "/p/plan.md",
#       text: pick(texts),
#       rev,
#       editable: rand() < 0.8,
#       why: pick(["", "not UTF-8", "read-only on disk", "gone from disk"]),
#       drawn: rand() < 0.7 ? rev : pick(revs),
#     };
#   },
#   modeChosen: () => rand() < 0.5,
#   modeMirrored: () => rand() < 0.5,
#   blockOpened: () => pick(lineses),
#   blockTyped: () => pick(drafts),
#   blockSaved: () => pick(lineses),
#   blockFailed: () => pick(saids),
#   restored: () => ({ mode: pick(storedModes), block: pick(storedBoxes) }),
# };
# const names = [
#   "fileArrived", "modeChosen", "modeMirrored", "blockOpened", "blockTyped", "blockSaveAsked",
#   "blockSaved", "blockRefused", "blockFailed", "cancelAsked", "discardChosen", "keepChosen",
#   "diskTextTaken", "diskTextReplaced", "restored", "draftNotKept", "noticeClosed",
# ];
# const s = store.createStore();
# const failures = [];
# for (let seq = 0; seq < 1000; seq++) {
#   for (let step = 0; step < 50; step++) {
#     const name = pick(names);
#     const action = s.actions[name](args[name] ? args[name]() : undefined);
#     try {
#       s.dispatch(action);
#     } catch (e) {
#       failures.push({ seq, step, action, message: e.message, state: s.getState() });
#     }
#   }
# }
# return failures;
# """
#     )
#     assert failures == []


# def test_a_saves_answer_and_the_files_arrival_settle_in_either_order(run_node):
#     out = run_node(
#         STORE
#         + """
# const arrival = { path: "/p/plan.md", text: "a\\nB\\nc\\nd\\n", rev: "r2", editable: true, why: "", drawn: "r2" };
# const inFlight = () => {
#   const s = started();
#   s.dispatch(ACT.modeChosen(true));
#   s.dispatch(ACT.blockOpened("2"));
#   s.dispatch(ACT.blockTyped("B"));
#   s.dispatch(ACT.blockSaveAsked()); // a save is on its way for the draft
#   return s;
# };
# // A box in `saving` carries a key of its own outside its seven, which a store that copies
# // the state would drop.
# const symbols = Object.getOwnPropertySymbols(inFlight().getState().block).length;
# // The file arrives before the save's answer, and after it: the box closes once and the file
# // is the arrival's each time.
# const before = inFlight();
# before.dispatch(ACT.fileArrived(arrival));
# before.dispatch(ACT.blockSaved("2"));
# const after = inFlight();
# after.dispatch(ACT.blockSaved("2"));
# after.dispatch(ACT.fileArrived(arrival));
# return { symbols, before: before.getState(), after: after.getState() };
# """
#     )
#     assert out["symbols"] == 1
#     for end in (out["before"], out["after"]):
#         assert end["block"] is None
#         assert end["file"]["text"] == "a\nB\nc\nd\n"
#         assert end["file"]["rev"] == "r2"
#     assert out["before"] == out["after"]


# def test_a_restored_state_holds_no_save_in_flight_and_a_broken_one_is_dropped(run_node):
#     out = run_node(
#         STORE
#         + """
# // A box whose save was on its way comes back `open` with its draft, and the rules hold.
# const wasSaving = { lines: "2", was: "b", draft: "B", phase: "saving", from: null, said: null, disk: null };
# const restored = started();
# restored.dispatch(ACT.restored({ mode: { name: "edit" }, block: wasSaving }));
# // A stored value of another shape is dropped by the slices: the mode stays `none`, no box.
# const junk = started();
# junk.dispatch(ACT.restored({ mode: "junk", block: [1, 2] }));
# // And one whose restore would break a rule is dropped by the store's throw: a reduce that
# // trusts storage verbatim lands an `open` box whose old text is not the file's at its lines.
# const trusting = (state, action) => {
#   const next = store.reducer(state, action);
#   return action.type === "restored" ? { ...next, block: action.block } : next;
# };
# const broken = store.createStore(trusting);
# broken.dispatch(ACT.fileArrived(ARRIVAL));
# const wrong = { lines: "2", was: "WRONG", draft: "D", phase: "open", from: null, said: null, disk: null };
# let message = null;
# try {
#   broken.dispatch(ACT.restored({ mode: { name: "edit" }, block: wrong }));
# } catch (e) {
#   message = e.message;
# }
# return { restored: restored.getState(), junk: junk.getState(), broken: { message, state: broken.getState() } };
# """
#     )
#     box = out["restored"]["block"]
#     assert box["phase"] == "open" and box["lines"] == "2" and box["was"] == "b" and box["draft"] == "B"
#     assert out["restored"]["mode"] == {"name": "edit"}
#     assert out["junk"]["mode"] == {"name": "none"} and out["junk"]["block"] is None
#     assert out["broken"]["message"] is not None
#     assert out["broken"]["state"]["mode"] == {"name": "none"} and out["broken"]["state"]["block"] is None


# def test_a_restored_box_is_placed_in_the_file_as_it_now_is(run_node):
#     out = run_node(
#         STORE
#         + """
# // A stored box meets the file as it now is, placed with no text the page held: open where its
# // old text moved, stale on its line numbers when it stands nowhere, gone past the end.
# const kept = { lines: "2", was: "b", draft: "B", phase: "open", from: null, said: null, disk: null };
# const restore = (text) => {
#   const s = store.createStore();
#   s.dispatch(ACT.fileArrived({ path: "/p/plan.md", text, rev: "r2", editable: true, why: "", drawn: "r2" }));
#   s.dispatch(ACT.restored({ mode: { name: "edit" }, block: kept }));
#   return s.getState().block;
# };
# return {
#   "a line added above": restore("a\\nX\\nb\\nc\\nd\\n"),
#   "its lines changed": restore("a\\nY\\nc\\nd\\n"),
#   "the file ends before them": restore("a\\n"),
# };
# """
#     )
#     assert out["a line added above"]["phase"] == "open"
#     assert out["a line added above"]["lines"] == "3" and out["a line added above"]["draft"] == "B"
#     assert out["its lines changed"]["phase"] == "stale"
#     assert out["its lines changed"]["lines"] == "2" and out["its lines changed"]["disk"] == "Y"
#     assert out["the file ends before them"]["phase"] == "gone"
#     assert out["the file ends before them"]["lines"] == "2"


# def test_the_state_holds_the_files_text_once(run_node):
#     out = run_node(
#         STORE
#         + """
# const text = Array.from({ length: 10000 }, (_, i) => `${i + 1}`).join("\\n") + "\\n";
# const s = store.createStore();
# s.dispatch(ACT.fileArrived({ path: "/p/plan.md", text, rev: "r1", editable: true, why: "", drawn: "r1" }));
# s.dispatch(ACT.modeChosen(true));
# s.dispatch(ACT.blockOpened("5000-5001"));
# const state = s.getState();
# // Written as JSON the text's newlines take two characters each, so the budget counts it as
# // it is written, not as it lies.
# return { size: JSON.stringify(state).length, text: JSON.stringify(text).length, block: state.block };
# """
#     )
#     assert out["size"] <= out["text"] + 2000
#     assert out["block"]["was"] == "5000\n5001" and out["block"]["draft"] == "5000\n5001"
