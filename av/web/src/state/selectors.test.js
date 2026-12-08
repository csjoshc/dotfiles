// The board's selectors, on task views shaped as the server sends them.
// The rules a snapshot carries (views.py's `rules`): the selectors restate none of them.
import { RULES, view } from "../test-views.js";
import { parseQuery } from "./query.js";
import {
  NONE, NOW as URGENT_RULES, RULES as SWEEP_RULES, TIMES, arranged, attentionCount, columns,
  elementOf, facets, filterTasks, lanes, listGroups, needsYou, order, related, shownRepos, totals, urgentCount,
} from "./selectors.js";

// Noon, local time, so "today" starts six hours back in any time zone.
const NOW = new Date(2026, 10, 19, 12).getTime();
const DAY = 24 * 60 * 60 * 1000;
const ago = (days) => new Date(NOW - days * DAY).toISOString();

// Repo keys are page ids, so nothing can read a repo's name from one. Epic keys sort apart from
// their titles, and one title is in lower case, so a test tells a sort by name from any other.
const REPOS = [{ key: "p1", name: "dotfiles" }, { key: "p2", name: "scratch-app" }];
const EPICS = [
  { key: "board", title: "Board redesign" },
  { key: "tour", title: "Onboarding tour" },
  { key: "old", title: "archive" },
];
const task = (repo, id, over = {}) =>
  view(`${repo}/${id}`, { title: id, created: ago(40), updated: ago(40), ...over });
const uids = (tasks) => tasks.map((one) => one.uid);

describe("the filter's fixed values", () => {
  it("names the six time ranges", () => {
    expect(TIMES).toEqual([
      "created-today", "created-7d", "created-30d", "active-today", "active-7d", "active-30d",
    ]);
    expect(NONE).toBe("none");
  });
});

describe("facets", () => {
  // The tour spans both repos; the board is only in dotfiles and the archive ("old") only in scratch-app.
  const tasks = [
    task("p1", "dot-1", { epic: "board" }),
    task("p1", "dot-2", { epic: "board", column: "working", state: "working" }),
    task("p1", "dot-3", { epic: "board" }),
    task("p1", "dot-4", { epic: "tour" }),
    task("p2", "app-1", { epic: "tour" }),
    task("p2", "app-2", { epic: "tour", column: "done", state: "done" }),
    task("p2", "app-3", { epic: "old" }),
  ];
  const of = (filters, text = "") => facets(tasks, EPICS, REPOS, filters, parseQuery(text), NOW, RULES);

  it("facets narrow each other", () => {
    const one = of({ repo: "p1" });
    expect(one.epic).toEqual([
      { value: "board", name: "Board redesign", count: 3 },
      { value: "tour", name: "Onboarding tour", count: 1 },
    ]);
    expect(one.repo).toEqual([
      { value: "p1", name: "dotfiles", count: 4 },
      { value: "p2", name: "scratch-app", count: 3 },
    ]);
    // Each field leaves its own filter out and applies the other's.
    const both = of({ repo: "p1", epic: "tour" });
    expect(both.repo).toEqual([
      { value: "p1", name: "dotfiles", count: 1 },
      { value: "p2", name: "scratch-app", count: 2 },
    ]);
    expect(both.epic).toEqual(one.epic);
    expect(both.state).toEqual([{ value: "todo", name: "todo", count: 1 }]);
  });

  it("lists values by name, with none last, and columns and times in their own order", () => {
    const agent = (harness) => ({ harness, session: "81c0", label: `${harness} · 81c0` });
    const found = facets([
      task("p2", "a", { epic: "tour", agent: agent("devin"), column: "done", state: "done" }),
      task("p1", "b", { column: "working", state: "working" }),
      task("p1", "c", { epic: "old", agent: agent("codex") }),
      task("p1", "d", { epic: "board", agent: agent("codex"), column: "needs_you", created: ago(1), updated: ago(1) }),
    ], EPICS, REPOS, {}, [], NOW, { ...RULES, columns: ["done", "needs_you", "working", "todo"] });
    const listed = (field) => found[field].map(({ value, name, count }) => `${value}=${name}:${count}`);
    // The columns list in the order the server's rules give them.
    expect(listed("state")).toEqual(["done=done:1", "needs_you=needs_you:1", "working=working:1", "todo=todo:1"]);
    expect(listed("repo")).toEqual(["p1=dotfiles:3", "p2=scratch-app:1"]);
    expect(listed("epic")).toEqual([
      "old=archive:1", "board=Board redesign:1", "tour=Onboarding tour:1", "none=none:1",
    ]);
    expect(listed("agent")).toEqual(["codex=codex:2", "devin=devin:1", "none=none:1"]);
    // Created and changed a day ago: in the week and the month, and not today.
    expect(found.time.map(({ value, count }) => [value, count])).toEqual([
      ["created-7d", 1], ["created-30d", 1], ["active-7d", 1], ["active-30d", 1],
    ]);
  });

  it("counts under the search text and keeps a chosen value that no task holds", () => {
    expect(of({}, "repo:scratch").epic).toEqual([
      { value: "old", name: "archive", count: 1 },
      { value: "tour", name: "Onboarding tour", count: 2 },
    ]);
    expect(of({}, "repo:scratch").repo).toEqual([{ value: "p2", name: "scratch-app", count: 3 }]);
    // The archive has no task in dotfiles: both selects still show what is chosen.
    const apart = of({ repo: "p1", epic: "old" });
    expect(apart.epic[0]).toEqual({ value: "old", name: "archive", count: 0 });
    expect(apart.repo).toEqual([
      { value: "p1", name: "dotfiles", count: 0 },
      { value: "p2", name: "scratch-app", count: 1 },
    ]);
    expect(apart.state).toEqual([]);
  });
});

describe("filterTasks", () => {
  const agent = (harness) => ({ harness, session: "3f2a9c41", label: `${harness} · 3f2a` });
  const tasks = [
    task("p1", "dot-1", {
      title: "Fix the login form", epic: "board", column: "needs_you", state: "failed", agent: agent("codex"),
    }),
    task("p1", "dot-2", {
      title: "Login tests", epic: "board", column: "working", state: "working", agent: agent("devin"),
    }),
    task("p1", "dot-3", { title: "Rename the config file" }),
    task("p2", "app-1", { title: "Login page copy", epic: "tour", column: "needs_you", state: "needs_you" }),
    task("p2", "app-2", {
      title: "Review the settings pane", column: "in_review", state: "in_review",
      request: { id: "r1", wants: "run a command" },
    }),
  ];
  const pass = (filters, text = "") => uids(filterTasks(tasks, EPICS, REPOS, filters, parseQuery(text), NOW));

  it("keeps the tasks that pass every filter and every term", () => {
    expect(pass({ state: "", repo: "", epic: "", agent: "", time: "" })).toEqual(uids(tasks));
    // The state filter is a column: it holds a failed task, one that waits for an answer, and a
    // task in review whose request stands open — the header counts it as waiting on the owner.
    expect(pass({ state: "needs_you" })).toEqual(["p1/dot-1", "p2/app-1", "p2/app-2"]);
    expect(pass({ state: "needs_you", repo: "p1" })).toEqual(["p1/dot-1"]);
    expect(pass({ epic: "board" })).toEqual(["p1/dot-1", "p1/dot-2"]);
    expect(pass({ epic: NONE })).toEqual(["p1/dot-3", "p2/app-2"]);
    expect(pass({ agent: "devin" })).toEqual(["p1/dot-2"]);
    expect(pass({ agent: NONE })).toEqual(["p1/dot-3", "p2/app-1", "p2/app-2"]);
    expect(pass({ repo: "p2" }, "login")).toEqual(["p2/app-1"]);
  });

  it("reads a repo's name and an epic's title for the search", () => {
    expect(pass({}, "repo:dot state:needs login")).toEqual(["p1/dot-1"]);
    expect(pass({}, "epic:onboarding")).toEqual(["p2/app-1"]);
    expect(pass({}, "redesign")).toEqual(["p1/dot-1", "p1/dot-2"]);
    expect(pass({}, "agent:3f2a")).toEqual(["p1/dot-1", "p1/dot-2"]);
    // No task is in a repo whose name holds the key.
    expect(pass({}, "repo:p1")).toEqual([]);
  });

  it("filters by when a task was created or last changed", () => {
    // NOW is noon, so 18 hours ago is yesterday and 6 hours ago is today.
    const dated = [
      task("p1", "today", { created: ago(0.25), updated: ago(0.25) }),
      task("p1", "yesterday", { created: ago(0.75), updated: ago(0.75) }),
      task("p1", "week", { created: ago(20), updated: ago(5) }),
      task("p1", "month", { created: ago(90), updated: ago(20) }),
      task("p1", "old", { created: ago(90), updated: ago(45) }),
    ];
    const at = (time) => filterTasks(dated, EPICS, REPOS, { time }, [], NOW).map((one) => one.id);
    expect(at("created-today")).toEqual(["today"]);
    expect(at("created-7d")).toEqual(["today", "yesterday"]);
    expect(at("created-30d")).toEqual(["today", "yesterday", "week"]);
    expect(at("active-today")).toEqual(["today"]);
    expect(at("active-7d")).toEqual(["today", "yesterday", "week"]);
    expect(at("active-30d")).toEqual(["today", "yesterday", "week", "month"]);
    expect(at("created-1y")).toEqual([]);
  });
});

describe("columns", () => {
  const done = (id, days) => task("p1", id, { column: "done", state: "done", closed: ago(days) });

  it("done shows the last seven days", () => {
    const last = columns([done("old", 10), done("new", 2), task("p1", "open")], NOW, RULES)[4];
    expect(uids(last.tasks)).toEqual(["p1/new"]);
    expect(last.older).toBe(1);
  });

  it("takes the columns' order and the Done window from the server's rules", () => {
    const rules = { ...RULES, columns: ["done", "todo"], done_days: 3 };
    const found = columns([done("d-2", 2), done("d-4", 4), task("p1", "t")], NOW, rules);
    expect(found.map(({ key, tasks, older }) => [key, uids(tasks), older])).toEqual([
      ["done", ["p1/d-2"], 1],
      ["todo", ["p1/t"], 0],
    ]);
  });

  it("lists the five columns in order, done newest first", () => {
    const at = (id, column) => task("p1", id, { column });
    const found = columns([
      done("d-2", 2), at("w", "working"), done("d-1", 1), at("t-1", "todo"), at("r", "in_review"),
      at("n", "needs_you"), at("t-2", "todo"), done("d-7", 7), done("d-8", 7.01),
    ], NOW, RULES);
    expect(found.map((column) => [uids(column.tasks), column.older])).toEqual([
      [["p1/t-1", "p1/t-2"], 0],
      [["p1/w"], 0],
      [["p1/n"], 0],
      [["p1/r"], 0],
      [["p1/d-1", "p1/d-2", "p1/d-7"], 1],
    ]);
  });

  it("puts the ready cards of a column before the ones that wait, each kind in its order", () => {
    const at = (id, state) => task("p1", id, { state });
    const found = columns([at("w-1", "waiting"), at("r-1", "ready"), at("w-2", "waiting"), at("r-2", "ready")], NOW, RULES);
    expect(uids(found[0].tasks)).toEqual(["p1/r-1", "p1/r-2", "p1/w-1", "p1/w-2"]);
  });
});

describe("lanes", () => {
  const child = (id, column, epic = "tour") => task("p1", id, { epic, column });
  // The epic's own bead has children and no parent, so its view names no epic.
  const tasks = [
    task("p1", "loose-1"),
    task("p1", "tour", { is_epic: true }),
    child("t-1", "done"), child("t-2", "done"), child("t-3", "working"), child("t-4", "done"), child("t-5", "todo"),
    task("p1", "loose-2", { column: "done" }),
  ];
  const told = (found) => found.map(({ tasks: cards, ...lane }) => [lane, uids(cards)]);

  it("lanes carry progress and keep loose tasks last", () => {
    expect(told(lanes(tasks, EPICS))).toEqual([
      [{ key: "tour", title: "Onboarding tour", done: 3, total: 5, fraction: 0.6 },
        ["p1/t-1", "p1/t-2", "p1/t-3", "p1/t-4", "p1/t-5"]],
      [{ key: NONE, title: NONE, done: 1, total: 2, fraction: 0.5 }, ["p1/loose-1", "p1/loose-2"]],
    ]);
  });

  it("orders lanes as the epics are listed and keeps progress whole under a filter", () => {
    // "fresh" is an epic made since the snapshot that listed the epics.
    const all = [...tasks, child("x-1", "todo", "fresh"), child("b-1", "todo", "board")];
    const shown = all.filter((one) => one.column === "todo");
    expect(told(lanes(shown, EPICS, all))).toEqual([
      [{ key: "board", title: "Board redesign", done: 0, total: 1, fraction: 0 }, ["p1/b-1"]],
      [{ key: "tour", title: "Onboarding tour", done: 3, total: 5, fraction: 0.6 }, ["p1/t-5"]],
      [{ key: "fresh", title: "fresh", done: 0, total: 1, fraction: 0 }, ["p1/x-1"]],
      [{ key: NONE, title: NONE, done: 1, total: 2, fraction: 0.5 }, ["p1/loose-1"]],
    ]);
    // An epic with nothing shown has no lane, and neither have the loose tasks.
    expect(told(lanes(all.filter((one) => one.column === "working"), EPICS, all)).map(([lane]) => lane.title))
      .toEqual(["Onboarding tour"]);
  });
});

describe("related", () => {
  it("related includes done prerequisites", () => {
    const tasks = [
      task("p1", "first", { column: "done", state: "done", dependents: ["p1/mid"] }),
      task("p1", "mid", { needs: ["p1/first"], dependents: ["p2/last"] }),
      task("p2", "last", { needs: ["p1/mid"] }),
      task("p1", "apart"),
    ];
    expect(related(tasks, "p1/mid")).toEqual({ needs: new Set(["p1/first"]), dependents: new Set(["p2/last"]) });
    expect(related(tasks, "p1/first")).toEqual({ needs: new Set(), dependents: new Set(["p1/mid"]) });
    // A selection whose task has left the board highlights nothing.
    expect(related(tasks, "p1/gone")).toEqual({ needs: new Set(), dependents: new Set() });
  });
});

describe("attention selectors", () => {
  const state = (repos, repoFilter = "") => ({ repos, filters: { repo: repoFilter } });

  it("filters shownRepos, counts all findings plus unread trackers, and separates urgent rules", () => {
    const r1 = {
      key: "p1",
      name: "dotfiles",
      error: "",
      findings: [
        { uid: "p1/a", rule: "stale-claim" },
        { uid: "p1/b", rule: "missing-ticket" },
        { uid: "p1/d", rule: "reattach-failed" },
      ],
    };
    const r2 = {
      key: "p2",
      name: "other",
      error: "tracker unreadable",
      findings: [{ uid: "p2/c", rule: "closed-pull" }],
    };
    expect(SWEEP_RULES["stale-claim"]).toBeTruthy();
    expect(SWEEP_RULES["reattach-failed"]).toBeTruthy();
    expect(URGENT_RULES.has("stale-claim") && URGENT_RULES.has("closed-pull")).toBe(true);
    expect(URGENT_RULES.has("reattach-failed")).toBe(true);
    expect(shownRepos(state([r1, r2])).map((r) => r.key)).toEqual(["p1", "p2"]);
    expect(shownRepos(state([r1, r2], "p1")).map((r) => r.key)).toEqual(["p1"]);
    expect(attentionCount(state([r1, r2]))).toBe(5);
    expect(urgentCount(state([r1, r2]))).toBe(4);
    expect(attentionCount(state([r1, r2], "p1"))).toBe(3);
    expect(urgentCount(state([r1, r2], "p1"))).toBe(2);
  });
});

describe("elementOf and arranged graphWidth", () => {
  it("resolves drawn element ids using columns and store folds", () => {
    const busy = task("p1", "b1", { short: "b1", epic: "tour", column: "working" });
    const idle = task("p1", "i1", { short: "i1", epic: "old", column: "todo" });
    const epicHead = task("p1", "tour", { short: "tour", is_epic: true });
    const oldDone = task("p1", "d1", { short: "d1", column: "done", closed: ago(10) });
    const recentDone = task("p1", "d2", { short: "d2", column: "done", closed: ago(1) });
    const all = [busy, idle, epicHead, oldDone, recentDone];
    const base = {
      view: "board", group: "epic", epics: EPICS, tasks: all, rules: RULES,
      filters: { state: "", repo: "", epic: "", agent: "", time: "" }, query: "", folds: {}, graphDone: false,
    };

    expect(elementOf(base, all, busy, NOW)).toBe("card-b1");
    expect(elementOf(base, all, epicHead, NOW)).toBe("");
    expect(elementOf(base, all, oldDone, NOW)).toBe("");
    expect(elementOf(base, all, recentDone, NOW)).toBe("card-d2");
    // Idle epic lane is folded by default; explicitly unfolding it draws its card.
    expect(elementOf(base, all, idle, NOW)).toBe("");
    expect(elementOf({ ...base, folds: { old: true } }, all, idle, NOW)).toBe("card-i1");
    // Explicitly folding a busy lane hides its card.
    expect(elementOf({ ...base, folds: { tour: false } }, all, busy, NOW)).toBe("");
    // Graph hides done unless graphDone is true.
    expect(elementOf({ ...base, view: "graph" }, all, recentDone, NOW)).toBe("");
    expect(elementOf({ ...base, view: "graph", graphDone: true }, all, recentDone, NOW)).toBe("node-d2");
    // List draws every filtered task.
    expect(elementOf({ ...base, view: "list" }, all, oldDone, NOW)).toBe("row-d1");
    // Filtered-out task draws nothing.
    expect(elementOf(base, [busy], idle, NOW)).toBe("");
  });

  it("reads state.graphWidth in arranged(state) by default", () => {
    expect(arranged({ listSort: null, repos: REPOS, graphWidth: 800, graphDone: false }).graphWidth).toBe(800);
    expect(arranged({ listSort: null, repos: REPOS, graphWidth: 800, graphDone: false }, 400).graphWidth).toBe(400);
  });
});

describe("totals and needsYou", () => {
  const tasks = [
    task("p1", "a", { column: "needs_you" }),
    task("p1", "b", { column: "done", closed: ago(30) }),
    task("p2", "c", { column: "needs_you" }),
    task("p2", "d", { column: "done", closed: ago(1) }),
    task("p2", "e"),
  ];

  it("counts the tasks shown, all of them, and the shown ones that are done", () => {
    const shown = tasks.filter((one) => one.repo === "p2");
    expect(totals(tasks, shown)).toEqual({ shown: 3, total: 5, done: 1 });
    expect(totals(tasks, tasks)).toEqual({ shown: 5, total: 5, done: 2 });
  });

  it("counts the tasks in the needs you column", () => {
    expect(needsYou(tasks)).toBe(2);
    expect(needsYou([])).toBe(0);
  });
});

describe("order", () => {
  const tasks = [
    task("p1", "w", { column: "working", updated: ago(1), epic: "tour", needs: ["p1/t2"], layer: 1 }),
    task("p1", "t1", { updated: ago(3) }),
    task("p1", "d-old", { column: "done", closed: ago(10), updated: ago(10), epic: "tour" }),
    task("p1", "t2", { updated: ago(2), epic: "tour" }),
    task("p1", "d-new", { column: "done", closed: ago(1), updated: ago(1), needs: ["p1/w", "p1/t1"], layer: 2 }),
    task("p1", "tour", { is_epic: true, updated: ago(5) }),
  ];
  const ids = (view, group, list = tasks) => order(view, group, list, EPICS, NOW, RULES).map((uid) => uid.slice(3));

  it("follows the board down each column, lane by lane when grouped", () => {
    expect(ids("board", "none")).toEqual(["t1", "t2", "tour", "w", "d-new"]);
    // Grouped, the epic's bead is no card, and neither is what Done leaves out.
    expect(ids("board", "epic")).toEqual(["t2", "w", "t1", "d-new"]);
  });

  it("follows the list in bd ready order, the id breaking a tie", () => {
    // Every task here is unblocked, of one priority and made at one time: the id orders them.
    expect(ids("list", "epic")).toEqual(["d-new", "d-old", "t1", "t2", "tour", "w"]);
  });

  it("follows the graph layer by layer", () => {
    // t2 comes before w, and w before d-new; the rest wait on nothing. The layers are the
    // server's, so t2 keeps its place whether the filter shows it or not.
    expect(ids("graph", "none")).toEqual(["d-old", "t1", "t2", "tour", "w", "d-new"]);
    expect(ids("graph", "none", [tasks[0], tasks[1]])).toEqual(["t1", "w"]);
  });
});

describe("the List's groups", () => {
  const tasks = [
    task("p1", "a", { priority: 2, state: "ready", epic: "board" }),
    task("p1", "b", { priority: 0, state: "working", epic: "tour" }),
    task("p1", "c", { priority: 2, state: "ready" }),
    task("p1", "d", { priority: null, state: "waiting", epic: "board" }),
  ];
  const shape = (groups) => groups.map(({ key, title, tasks: list }) => [key, title, uids(list)]);

  it("is one flat group when nothing is asked", () => {
    expect(shape(listGroups(tasks, "none", EPICS))).toEqual([["all", "", uids(tasks)]]);
  });

  it("groups by priority, highest first, with no priority last", () => {
    expect(shape(listGroups(tasks, "priority", EPICS))).toEqual([
      ["p0", "P0", ["p1/b"]],
      ["p2", "P2", ["p1/a", "p1/c"]],
      ["p-none", "P?", ["p1/d"]],
    ]);
  });

  it("groups by epic in the epics' order, then the tasks with none", () => {
    expect(shape(listGroups(tasks, "epic", EPICS))).toEqual([
      ["board", "Board redesign", ["p1/a", "p1/d"]],
      ["tour", "Onboarding tour", ["p1/b"]],
      [NONE, "No epic", ["p1/c"]],
    ]);
  });

  it("groups by state in the workflow's order", () => {
    expect(shape(listGroups(tasks, "state", EPICS))).toEqual([
      ["working", "working", ["p1/b"]],
      ["ready", "ready", ["p1/a", "p1/c"]],
      ["waiting", "waiting", ["p1/d"]],
    ]);
  });
});
