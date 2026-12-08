// The order the drawer's arrows step in, as the page draws it: a List sorted by its header and a
// roomy Graph's columns then unlinked rows. The sort lives in the store and the address.
import { view } from "../test-views.js";
import { arranged, LIST_SORT, order } from "./selectors.js";
import { initialState, reducer, setListSort } from "./store.js";
import { decode, encode } from "./url.js";

const RULES = { columns: ["todo", "working", "done"], done_days: 7, text_cap: 10_000 };
const REPOS = [{ key: "p1", name: "zeta" }, { key: "p2", name: "alpha" }];
const EPICS = [{ key: "e", title: "Epic" }];
const task = (repo, id, over = {}) => view(`${repo}/${id}`, { title: id, ...over });
const ids = (uids) => uids.map((uid) => uid.split("/")[1]);
const list = (tasks, sort) => ids(order("list", "none", tasks, EPICS, 0, RULES, { sort, repos: REPOS }));

describe("the List's order", () => {
  const tasks = [
    task("p1", "b", { title: "Banana", updated: "2026-11-03T00:00:00Z" }),
    task("p2", "a", { title: "apple", column: "done" }),
    task("p1", "c", { title: "cherry", column: "working", epic: "e" }),
    task("p2", "d", { title: "date", updated: "2026-11-02T00:00:00Z" }),
  ];

  it("runs by workflow, then newest first, with the state sort and its default order", () => {
    expect(list(tasks, { by: "state", way: "ascending" })).toEqual(["c", "b", "d", "a"]);
    expect(list(tasks, { by: "state", way: "descending" })).toEqual(["a", "d", "b", "c"]);
  });

  it("runs in bd's ready order by default: unblocked, then priority, then oldest", () => {
    const aged = [
      task("p1", "blocked", { blocked: 2, priority: 0, created: "2026-11-01T00:00:00Z" }),
      task("p1", "late", { priority: 3, created: "2026-11-02T00:00:00Z" }),
      task("p1", "early", { priority: 3, created: "2026-11-01T00:00:00Z" }),
      task("p1", "first", { priority: 1, created: "2026-11-03T00:00:00Z" }),
    ];
    expect(list(aged)).toEqual(["first", "early", "late", "blocked"]);
    expect(list(aged, LIST_SORT)).toEqual(["first", "early", "late", "blocked"]);
    // Flipped, blocked rows come first and the rest run from low priority to high.
    expect(list(aged, { by: "priority", way: "descending" })).toEqual(["blocked", "late", "early", "first"]);
  });

  it("orders 500 tasks within a bound, one row each", () => {
    // The table virtualises rows, so the DOM keeps only the viewport; this measures the ordering
    // the list does over the whole board before it hands rows to the virtualiser.
    const many = Array.from({ length: 500 }, (_, at) =>
      task("p1", `t${String(at).padStart(3, "0")}`, {
        priority: at % 5,
        blocked: at % 7 === 0 ? 1 : 0,
        created: new Date(Date.UTC(2026, 0, 1) + at * 60_000).toISOString(),
      }),
    );
    const started = performance.now();
    const got = list(many);
    const elapsed = performance.now() - started;
    expect(got).toHaveLength(500);
    expect(elapsed).toBeLessThan(1000);
    const byId = new Map(many.map((one) => [one.id, one]));
    expect(byId.get(got[0]).blocked).toBeFalsy();
    expect(byId.get(got[0]).priority).toBe(0);
    expect(byId.get(got.at(-1)).blocked).toBe(1);
  });

  it("sorts by a column's value either way, case aside", () => {
    expect(list(tasks, { by: "title", way: "ascending" })).toEqual(["a", "b", "c", "d"]);
    expect(list(tasks, { by: "title", way: "descending" })).toEqual(["d", "c", "b", "a"]);
  });

  it("sorts a repo by its name and keeps the default order between equals", () => {
    expect(list(tasks, { by: "repo", way: "ascending" })).toEqual(["d", "a", "c", "b"]);
  });

  it("puts an empty value last whichever the way", () => {
    expect(list(tasks, { by: "epic", way: "ascending" })[0]).toBe("c");
    expect(list(tasks, { by: "epic", way: "descending" })[0]).toBe("c");
  });

  it("reads the sort and the repos from the store's state", () => {
    const state = reducer({ ...initialState(), repos: REPOS }, setListSort({ by: "title", way: "descending" }));
    expect(ids(order("list", "none", tasks, EPICS, 0, RULES, arranged(state)))).toEqual(["d", "c", "b", "a"]);
  });
});

describe("the Graph's order", () => {
  // a -> b is the one edge; z and m are unlinked, and m sorts before b by uid.
  const tasks = [task("r", "a"), task("r", "z"), task("r", "b", { needs: ["r/a"], layer: 1 }), task("r", "m")];
  const graph = (graphWidth) => ids(order("graph", "none", tasks, EPICS, 0, RULES, { graphWidth }));

  it("runs the linked columns, then the unlinked rows, when roomy", () => {
    expect(graph(1000)).toEqual(["a", "b", "m", "z"]);
    expect(graph(520)).toEqual(["a", "b", "m", "z"]);
  });

  it("runs layer by layer when narrow or not drawn", () => {
    expect(graph(519)).toEqual(["a", "m", "z", "b"]);
    expect(ids(order("graph", "none", tasks, EPICS, 0, RULES))).toEqual(["a", "m", "z", "b"]);
  });
});

describe("the List's sort in the store and the address", () => {
  it("is null on a fresh page and set by setListSort, the same state for the same sort", () => {
    const fresh = initialState();
    expect(fresh.listSort).toBeNull();
    const sorted = reducer(fresh, setListSort({ by: "id", way: "ascending" }));
    expect(sorted.listSort).toEqual({ by: "id", way: "ascending" });
    expect(reducer(sorted, setListSort({ by: "id", way: "ascending" }))).toBe(sorted);
    expect(reducer(fresh, setListSort(null))).toBe(fresh);
  });

  it("round-trips through the hash, the default left out and an unknown name dropped", () => {
    const base = { ...initialState(), view: "list", group: "none" };
    expect(encode({ ...base, listSort: { by: "title", way: "descending" } })).toContain("sort=-title");
    expect(encode({ ...base, listSort: { by: "id", way: "ascending" } })).toContain("sort=id");
    expect(encode({ ...base, listSort: { by: "state", way: "ascending" } })).toContain("sort=state");
    expect(encode({ ...base, listSort: { by: "priority", way: "ascending" } })).not.toContain("sort=");
    expect(decode("#view=list&sort=-title").listSort).toEqual({ by: "title", way: "descending" });
    expect(decode("#sort=activity").listSort).toEqual({ by: "activity", way: "ascending" });
    expect("listSort" in decode("#sort=bogus")).toBe(false);
    expect("listSort" in decode("#view=list")).toBe(false);
  });
});
