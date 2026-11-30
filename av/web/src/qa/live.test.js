// Four steps of the board's live events the store's own tests do not hold: a task seen for the
// first time, a burst, activity for a closed drawer and a repo seen for the first time. Each is
// events applied to the reducer, then what the store and the selectors make of them. The views
// are written out here, so the file imports the reducer and the selectors alone.
import { facets } from "../state/selectors.js";
import * as store from "../state/store.js";

const NOW = Date.parse("2026-11-20T12:00:00Z");
const REPO = { key: "p1", name: "north", error: "", findings: [] };
// A task's view with the fields these steps read; a real one holds more.
const view = (id, more = {}) => ({
  uid: `p1/${id}`,
  repo: "p1",
  id,
  title: `Task ${id}`,
  state: "ready",
  column: "todo",
  agent: null,
  epic: null,
  is_epic: false,
  request: null,
  created: "2026-11-20T09:00:00Z",
  updated: "2026-11-20T09:00:00Z",
  ...more,
});
const board = (...tasks) => store.snapshot({ version: 1, repos: [REPO], tasks, epics: [] });
const after = (...actions) => actions.reduce(store.reducer, store.initialState());
const uids = (state) => state.tasks.map((task) => task.uid);

describe("live events the board has not met before", () => {
  it("a new task joins once", () => {
    const first = view("north-1");
    const second = view("north-2");
    const arrived = view("north-3", { title: "Arrives by an event" });
    const seen = after(board(first, second), store.task({ task: arrived }));
    // It joins at the end, and the tasks before it are the objects they were.
    expect(uids(seen)).toEqual(["p1/north-1", "p1/north-2", "p1/north-3"]);
    expect(seen.tasks[0]).toBe(first);
    expect(seen.tasks[1]).toBe(second);
    expect(store.taskOf(seen, arrived.uid)).toBe(arrived);

    // A second event for it, of any of the three kinds that carry a view, updates it in place.
    const working = view("north-3", { title: "Arrives by an event", state: "working", column: "working" });
    const asking = { ...working, state: "needs_you", column: "needs_you", request: { id: 7 } };
    const again = [store.agent({ task: working }), store.permission({ task: asking })].reduce(store.reducer, seen);
    expect(uids(again)).toEqual(["p1/north-1", "p1/north-2", "p1/north-3"]);
    expect(store.taskOf(again, arrived.uid)).toBe(asking);
    expect(again.tasks.filter((task) => task.uid === arrived.uid)).toHaveLength(1);
  });

  it("a burst keeps the order", () => {
    const ids = Array.from({ length: 100 }, (_, at) => `north-${at + 1}`);
    const loaded = after(board(...ids.map((id) => view(id))));
    // One event for each task, in an order that is not the board's, each with a view of its own.
    const shuffled = ids.map((_, at) => ids[(at * 37 + 11) % 100]);
    expect(new Set(shuffled).size).toBe(100);
    const newest = new Map(shuffled.map((id, at) => [id, view(id, { title: `Changed ${at}`, column: "working" })]));
    const state = shuffled.map((id) => store.task({ task: newest.get(id) })).reduce(store.reducer, loaded);

    expect(uids(state)).toEqual(ids.map((id) => `p1/${id}`));
    for (const id of ids) expect(store.taskOf(state, `p1/${id}`), id).toBe(newest.get(id));
    // An older view that arrives twice in the burst is replaced by the one that came last.
    const twice = [view("north-5", { title: "first" }), view("north-5", { title: "last" })];
    const settled = twice.map((task) => store.agent({ task })).reduce(store.reducer, state);
    expect(store.taskOf(settled, "p1/north-5").title).toBe("last");
    expect(settled.tasks).toHaveLength(100);
  });

  it("activity is kept for a closed drawer", () => {
    const entry = { id: "e1", at: "2026-11-20T09:01:00Z", kind: "agent", text: "running the tests" };
    const loaded = after(board(view("north-1"), view("north-2")));
    expect(loaded.drawer).toBeNull();

    const heard = store.reducer(loaded, store.activity({ uid: "p1/north-2", entry }));
    expect(heard.drawer).toBeNull();
    expect(heard.activity["p1/north-2"]).toEqual([entry]);
    // Opening the task's drawer, or another's first, loses none of it.
    const opened = [store.openDrawer("p1/north-1"), store.openDrawer("p1/north-2")].reduce(store.reducer, heard);
    expect(opened.drawer).toEqual({ uid: "p1/north-2", part: null });
    expect(opened.activity["p1/north-2"]).toEqual([entry]);
    // An update of the entry heard while the drawer is closed again lands on the same line.
    const updated = { ...entry, text: "the tests passed" };
    const closed = [store.closeDrawer(), store.activity({ uid: "p1/north-2", entry: updated })].reduce(store.reducer, opened);
    expect(closed.activity["p1/north-2"]).toEqual([updated]);
  });

  it("a new repo joins the facets", () => {
    const east = { key: "p2", name: "east", error: "", findings: [] };
    const loaded = after(board(view("north-1")));
    const read = (state) => facets(state.tasks, state.epics, state.repos, state.filters, [], NOW).repo;
    expect(read(loaded)).toEqual([{ value: "p1", name: "north", count: 1 }]);

    // The repo joins the board's repos once, after the ones it held.
    const joined = store.reducer(loaded, store.repo({ repo: east }));
    expect(joined.repos).toEqual([REPO, east]);
    expect(store.reducer(joined, store.repo({ repo: east })).repos).toEqual([REPO, east]);
    // And the repo filter lists it, by the name the event gave, with its first task.
    const task = view("east-1", { uid: "p2/east-1", repo: "p2" });
    const listed = store.reducer(joined, store.task({ task }));
    expect(read(listed)).toEqual([
      { value: "p2", name: "east", count: 1 },
      { value: "p1", name: "north", count: 1 },
    ]);
    // Its findings changing later replaces the entry and adds none.
    const found = { ...east, findings: [{ uid: "p2/east-1", rule: "stale-claim", what: "Claimed.", command: "", verb: "" }] };
    expect(store.reducer(listed, store.repo({ repo: found })).repos).toEqual([REPO, found]);
  });
});
