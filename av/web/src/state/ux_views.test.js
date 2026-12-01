// How the List and the Graph name and order tasks: a short id when one repo is shown, the List by
// workflow (what wants the owner first), and a Graph that leaves finished tasks out until asked,
// folding each into a count on its dependent.
import { severalRepos, shortId } from "./names.js";
import { withoutDone } from "./graph.js";
import { arranged, order } from "./selectors.js";
import { initialState, reducer, setGraphDone, setGraphFit } from "./store.js";
import { decode, encode } from "./url.js";

const RULES = { columns: ["todo", "working", "needs_you", "in_review", "done"], done_days: 7, text_cap: 10_000 };
const task = (id, over = {}) => ({
  uid: `r/${id}`, repo: "r", id: `dotfiles-${id}`, short: id.replaceAll(".", "-"), title: id, column: "todo",
  state: "ready", request: null, agent: null, epic: null, needs: [], layer: 0, updated: "2026-11-01T00:00:00Z", ...over,
});
const tails = (uids) => uids.map((uid) => uid.split("/")[1]);

describe("a task's short id", () => {
  it("drops the repo's prefix when one repo is shown, and keeps the full id for several", () => {
    expect(shortId(task("839.7"), false)).toBe("839.7");
    expect(shortId(task("839.7"), true)).toBe("dotfiles-839.7");
  });

  it("drops a hyphenated repo prefix using the server's short tail", () => {
    const hyphenated = task("b1.2", { id: "web-app-b1.2", short: "b1-2" });
    expect(shortId(hyphenated, false)).toBe("b1.2");
    expect(shortId(hyphenated, true)).toBe("web-app-b1.2");
  });

  it("keeps the full id when the server's short is missing, empty, or no tail of it", () => {
    expect(shortId(task("839.7", { short: "" }), false)).toBe("dotfiles-839.7");
    expect(shortId(task("839.7", { short: undefined }), false)).toBe("dotfiles-839.7");
    expect(shortId(task("839.7", { short: "dotfiles-839-7" }), false)).toBe("dotfiles-839.7");
    expect(shortId(task("839.7", { short: "r/dotfiles-839.7" }), false)).toBe("dotfiles-839.7");
  });
});

describe("whether several repos are shown", () => {
  const two = [{ key: "r1" }, { key: "r2" }];

  it("is true when the board holds more than one repo and no repo filter is active", () => {
    expect(severalRepos({ repos: two, filters: { repo: "" } })).toBe(true);
    expect(severalRepos({ repos: two })).toBe(true);
  });

  it("is false when a repo filter is active or the board holds at most one repo", () => {
    expect(severalRepos({ repos: two, filters: { repo: "r1" } })).toBe(false);
    expect(severalRepos({ repos: [{ key: "r1" }], filters: { repo: "" } })).toBe(false);
    expect(severalRepos({ repos: [], filters: {} })).toBe(false);
    expect(severalRepos({})).toBe(false);
  });
});

describe("the List's default order", () => {
  const tasks = [
    task("done", { column: "done", state: "done" }),
    task("wait", { state: "waiting" }),
    task("ready"),
    task("review", { column: "in_review", state: "in_review" }),
    task("work", { column: "working", state: "working" }),
    task("ask", { column: "needs_you", state: "needs_you" }),
    // A task in review whose request stands open waits on the owner too.
    task("asked", { column: "in_review", state: "in_review", request: { kind: "permission" } }),
  ];
  const list = (sort) => tails(order("list", "none", tasks, [], 0, RULES, { sort }));

  it("runs Needs you, Working, In review, Ready, Waiting, Done", () => {
    expect(list()).toEqual(["ask", "asked", "work", "review", "ready", "wait", "done"]);
  });

  it("runs the other way when the State header is pressed again", () => {
    expect(list({ by: "state", way: "descending" })).toEqual(["done", "wait", "ready", "review", "work", "asked", "ask"]);
  });
});

describe("the Graph without its finished tasks", () => {
  const tasks = [
    task("a", { column: "done", state: "done" }),
    task("b", { column: "done", state: "cancelled" }),
    task("c", { needs: ["r/a", "r/b"], layer: 1 }),
    task("d", { needs: ["r/c", "r/a"], layer: 2 }),
    task("e"),
  ];

  it("leaves the done tasks out and counts them on the tasks that need them", () => {
    const { tasks: shown, folded } = withoutDone(tasks);
    expect(tails(shown.map((one) => one.uid))).toEqual(["c", "d", "e"]);
    expect(Object.fromEntries(folded)).toEqual({ "r/c": 2, "r/d": 1 });
  });

  it("steps through the open tasks alone while the done ones are hidden", () => {
    const state = initialState();
    expect(tails(order("graph", "none", tasks, [], 0, RULES, arranged(state, 1000)))).toEqual(["c", "d", "e"]);
    const shown = reducer(state, setGraphDone(true));
    expect(tails(order("graph", "none", tasks, [], 0, RULES, arranged(shown, 1000)))).toEqual(["a", "b", "c", "d", "e"]);
  });

  it("keeps the choice to show them in the address, and leaves the default out", () => {
    const state = initialState();
    expect(encode({ ...state, view: "graph" })).not.toContain("done");
    const shown = reducer({ ...state, view: "graph" }, setGraphDone(true));
    expect(encode(shown)).toContain("graph-done=1");
    expect(decode(encode(shown)).graphDone).toBe(true);
    expect(decode("view=graph").graphDone).toBeUndefined();
    expect(reducer(shown, setGraphDone(true))).toBe(shown);
  });

  it("keeps the choice to fit the graph to its view in the address, off by default", () => {
    const state = { ...initialState(), view: "graph" };
    expect(state.graphFit).toBe(false);
    expect(encode(state)).not.toContain("fit");
    const fitted = reducer(state, setGraphFit(true));
    expect(encode(fitted)).toContain("graph-fit=1");
    expect(decode(encode(fitted)).graphFit).toBe(true);
    expect(decode("view=graph").graphFit).toBeUndefined();
  });
});
