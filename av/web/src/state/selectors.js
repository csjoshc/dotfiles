// What the board's views show, computed from the store's plain data. It changes no input and
// takes the time as `now` (epoch milliseconds), so tests fix it.
import { columnsOf, doneWindow } from "../rules.js";
import { layout, ROOMY, wide, withoutDone } from "./graph.js";

/** The epic and agent filters' value for a task with none, and the key of the lane of such tasks. */
export const NONE = "none";

const DAY = 24 * 60 * 60 * 1000;
/** The stamp of a task each kind of time filter reads: `active` is its last change. */
const STAMP = { created: "created", active: "updated" };
/** When each range of the time filter starts; today starts at local midnight. */
const SINCE = {
  today: (now) => new Date(now).setHours(0, 0, 0, 0),
  "7d": (now) => now - 7 * DAY,
  "30d": (now) => now - 30 * DAY,
};
/** The time filter's values, as `<stamp>-<range>`: `created-7d` is created in the last 7 days. */
export const TIMES = Object.keys(STAMP).flatMap((by) => Object.keys(SINCE).map((range) => `${by}-${range}`));

/** Whether a task falls in one of TIMES. */
function within(task, time, now) {
  const [by, range] = time.split("-");
  return Date.parse(task[STAMP[by]]) >= SINCE[range](now);
}

/** The values a task holds in each filter field. A filter passes the tasks that hold its value. */
const FACETS = {
  // A task whose request stands open waits on the owner wherever its column is: the Needs you
  // filter holds it too, so the header's count names no task a press cannot show.
  state: (task) => (task.request == null ? [task.column] : [...new Set([task.column, "needs_you"])]),
  repo: (task) => [task.repo],
  epic: (task) => [task.epic ?? NONE],
  agent: (task) => [task.agent?.harness ?? NONE],
  time: (task, now) => TIMES.filter((time) => within(task, time, now)),
};
const FIELDS = Object.keys(FACETS);
/** The fields whose values list in a fixed order, not by name: the columns' is the server's. */
const fixed = (rules) => ({ state: columnsOf(rules), time: TIMES });

const keyed = (list, name) => new Map(list.map((one) => [one.key, one[name]]));

/**
 * The one check behind the filter and its facets: for a task, the filter fields it does not pass,
 * or null when a search term does not match it.
 */
function failing(epics, repos, filters, terms, now) {
  const titles = keyed(epics, "title");
  const names = keyed(repos, "name");
  const chosen = FIELDS.filter((field) => filters[field]);
  return (task) => {
    const read = { repo: names.get(task.repo) ?? task.repo, epic: titles.get(task.epic) ?? "" };
    if (!terms.every((term) => term.matches(task, read))) return null;
    return chosen.filter((field) => !FACETS[field](task, now).includes(filters[field]));
  };
}

/**
 * The tasks that pass every filter and every search term, in their order.
 * @param {object[]} tasks the task views
 * @param {{key: string, title: string}[]} epics
 * @param {{key: string, name: string}[]} repos
 * @param {{state?: string, repo?: string, epic?: string, agent?: string, time?: string}} filters
 *   a column, a repo key, an epic key or NONE, a harness or NONE, one of TIMES; "" is no filter
 * @param {{matches: Function}[]} terms what `parseQuery` answers
 * @param {number} now
 */
export function filterTasks(tasks, epics, repos, filters, terms, now) {
  const fails = failing(epics, repos, filters, terms, now);
  return tasks.filter((task) => fails(task)?.length === 0);
}

/** Whether one task passes every filter and search term: the check behind `filterTasks`, for a
 * task the board does not hold yet (what a create will hold). */
export function passes(task, epics, repos, filters, terms, now) {
  return failing(epics, repos, filters, terms, now)(task)?.length === 0;
}

/**
 * For each filter field, the values left to choose, as `{value, name, count}`: those of the tasks
 * that pass the search terms and every other field's filter. `name` is the repo's name or the
 * epic's title, else the value. Values list by name with NONE last; columns and times keep their
 * own order, the columns' from the server's `rules`. A chosen value stays listed at 0, so its select
 * can still show it.
 */
export function facets(tasks, epics, repos, filters, terms, now, rules) {
  const fails = failing(epics, repos, filters, terms, now);
  const counts = Object.fromEntries(FIELDS.map((field) => [field, new Map()]));
  for (const task of tasks) {
    const failed = fails(task);
    if (!failed || failed.length > 1) continue;
    // A task that fails one filter alone still counts in that field: another value there passes it.
    for (const field of failed.length ? failed : FIELDS) {
      const count = counts[field];
      for (const value of FACETS[field](task, now)) count.set(value, (count.get(value) ?? 0) + 1);
    }
  }
  const names = { repo: keyed(repos, "name"), epic: keyed(epics, "title") };
  const ordered = fixed(rules);
  return Object.fromEntries(FIELDS.map((field) => {
    const count = counts[field];
    if (filters[field] && !count.has(filters[field])) count.set(filters[field], 0);
    const rank = (value) => (ordered[field] ? ordered[field].indexOf(value) : Number(value === NONE));
    const values = [...count].map(([value, n]) => ({ value, name: names[field]?.get(value) ?? value, count: n }));
    return [field, values.sort((a, b) => rank(a.value) - rank(b.value) || a.name.localeCompare(b.name))];
  }));
}

const waits = (task) => Number(task.state === "waiting");

/**
 * The columns of the tasks given, in the order of the server's `rules`, as `{key, tasks, older}`, each
 * with its tasks in their order, ready before waiting. Done holds what closed inside the rules' Done window, newest first,
 * and `older` counts what it leaves out.
 */
export function columns(tasks, now, rules) {
  return columnsOf(rules).map((key) => {
    const all = tasks.filter((task) => task.column === key);
    // A column's ready cards come before the ones that wait on another task; the sort is stable.
    if (key !== "done") return { key, tasks: all.toSorted((a, b) => waits(a) - waits(b)), older: 0 };
    const closed = (task) => Date.parse(task.closed);
    const recent = all.filter((task) => closed(task) >= now - doneWindow(rules));
    return { key, tasks: recent.sort((a, b) => closed(b) - closed(a)), older: all.length - recent.length };
  });
}

/**
 * The epic lanes of the tasks given, as `{key, title, done, total, fraction, tasks}`: one for each
 * epic with a task among them, in the order of `epics`, then the tasks with no epic, under NONE.
 * An epic's own bead heads its lane and is no card. Progress counts the epic's tasks in `all`, so
 * a filter on `tasks` leaves it whole.
 */
export function lanes(tasks, epics, all = tasks) {
  const grouped = (list) => Map.groupBy(list.filter((task) => !task.is_epic), (task) => task.epic ?? NONE);
  const shown = grouped(tasks);
  const whole = grouped(all);
  const titles = keyed(epics, "title");
  // An epic made since the last snapshot is in no list yet: its lane follows, titled by its key.
  const groups = [...new Set([...titles.keys(), ...shown.keys()])].filter((group) => group !== NONE);
  return [...groups, NONE].filter((group) => shown.has(group)).map((group) => {
    const children = whole.get(group) ?? [];
    const done = children.filter((task) => task.column === "done").length;
    const fraction = children.length ? done / children.length : 0;
    const title = titles.get(group) ?? group;
    return { key: group, title, done, total: children.length, fraction, tasks: shown.get(group) };
  });
}

/** The columns that hold a task at work: an epic with none of them is idle. */
const BUSY_COLS = new Set(["working", "needs_you", "in_review"]);

/** The epics with a task at work among all the board's tasks: an epic without one is idle. */
export const busyEpics = (tasks) => new Set(tasks.filter((task) => BUSY_COLS.has(task.column)).map((task) => task.epic));

/**
 * Whether a lane is open on the board: `folds` is the persisted map from the store, `during` the
 * active search's transient folds. A lane the owner never folded is open unless its epic is
 * finished or idle; the loose lane is open; while searching or filtering every shown lane starts open.
 */
export function laneOpened(lane, folds, busy, { search = "", during = {} } = {}) {
  if (search) return Object.hasOwn(during, lane.key) ? during[lane.key] : true;
  if (folds && Object.hasOwn(folds, lane.key)) return Boolean(folds[lane.key]);
  const finished = lane.total > 0 && lane.done === lane.total;
  return lane.key === NONE || !(finished || !busy.has(lane.key));
}

/** The uids a task waits on and the uids that wait on it, as two sets, closed tasks included. */
export function related(tasks, uid) {
  const task = tasks.find((one) => one.uid === uid);
  return { needs: new Set(task?.needs), dependents: new Set(task?.dependents) };
}

/** The filter bar's counts: the tasks shown, all tasks, and the shown ones in the done column. */
export function totals(tasks, visible) {
  const done = visible.filter((task) => task.column === "done").length;
  return { shown: visible.length, total: tasks.length, done };
}

/** Whether a task waits on the owner: it sits in Needs you, or a request of it stands open. */
export const waitsOnOwner = (task) => task.column === "needs_you" || task.request != null;

/** How many tasks wait on the owner, whatever column shows them. */
export function needsYou(tasks) {
  return tasks.filter(waitsOnOwner).length;
}

/**
 * The List's sorts, by the name its address and its store keep: the value a row sorts by (`value(task,
 * names)`, "" for none; state's is the board's column order) and the way a first press sorts.
 */
export const LIST_SORTS = {
  // bd ready order: what nothing blocks first, then priority, then the oldest.
  priority: {
    // The id breaks a tie, so the order does not depend on the board's own order.
    value: (task) => [task.blocked ? 1 : 0, task.priority ?? 5, Date.parse(task.created || "") || 0, task.id],
    first: "ascending",
  },
  state: { value: null, first: "ascending" }, // by WORKFLOW
  id: { value: (task) => task.id, first: "ascending" },
  title: { value: (task) => task.title, first: "ascending" },
  repo: { value: (task, names) => names.repos.get(task.repo) ?? task.repo, first: "ascending" },
  epic: { value: (task, names) => (task.epic && names.epics.get(task.epic)) || "", first: "ascending" },
  agent: { value: (task) => task.agent?.label ?? "", first: "ascending" },
  activity: { value: (task) => Date.parse(task.updated || "") || 0, first: "descending" },
};
/** The List's sort on a fresh page: bd ready order, so what can start comes first. */
export const LIST_SORT = { by: "priority", way: "ascending" };

/** The List's groupings, the first being the flat list it shows by default. */
export const LIST_GROUPS = ["none", "priority", "epic", "state"];

/**
 * The List's rows grouped for display, as `{key, title, tasks}`: by priority (`P0`-`P4`, then `P?`),
 * by epic (the epics' titles in their order, then the tasks with none), or by state (the workflow's
 * order). `none` is one group with every row, so the flat list is the same shape.
 */
export function listGroups(tasks, by, epics) {
  if (by === "none") return [{ key: "all", title: "", tasks }];
  const titles = keyed(epics, "title");
  const groups = new Map();
  const add = (key, title, task) => {
    if (!groups.has(key)) groups.set(key, { key, title, tasks: [] });
    groups.get(key).tasks.push(task);
  };
  for (const task of tasks) {
    if (by === "priority") {
      const at = task.priority;
      add(at == null ? "p-none" : `p${at}`, at == null ? "P?" : `P${at}`, task);
    } else if (by === "epic") {
      const key = task.epic ?? NONE;
      add(key, key === NONE ? "No epic" : titles.get(key) ?? key, task);
    } else {
      add(task.state, task.state, task);
    }
  }
  const order = (group) => {
    if (by === "priority") return group.key === "p-none" ? 99 : Number(group.key.slice(1));
    if (by === "epic") return group.key === NONE ? 1e9 : [...titles.keys()].indexOf(group.key);
    // The workflow's states first, then the rest the board knows.
    return [...WORKFLOW, "starting", "held", "stopped", "failed", "cancelled"].indexOf(group.key);
  };
  return [...groups.values()].sort((a, b) => order(a) - order(b));
}

/**
 * The List's order by state: what waits on the owner, then what runs, what is in review, what is
 * ready to start, what waits on another task, and what is finished.
 */
const WORKFLOW = ["needs_you", "working", "in_review", "ready", "waiting", "done"];
const workflow = (task) => {
  if (waitsOnOwner(task)) return 0;
  if (task.column === "todo") return WORKFLOW.indexOf(task.state === "ready" ? "ready" : "waiting");
  return WORKFLOW.indexOf(task.column);
};

const compare = (a, b) => {
  // A sort value may be a tuple (priority sorts by blocked, then priority, then age): compare it in order.
  if (Array.isArray(a) || Array.isArray(b)) {
    const [left, right] = [Array.isArray(a) ? a : [a], Array.isArray(b) ? b : [b]];
    for (let at = 0; at < Math.max(left.length, right.length); at += 1) {
      const step = compare(left[at] ?? 0, right[at] ?? 0);
      if (step) return step;
    }
    return 0;
  }
  return typeof a === "number" ? a - b : String(a).localeCompare(String(b), undefined, { numeric: true, sensitivity: "base" });
};

/**
 * The List's rows in the order its header asks, from rows in board order: that order (or its
 * reverse) by state, else by the column's value, an empty one last whichever the way, and board
 * order between equal values.
 */
function sortRows(rows, sort, names) {
  const value = LIST_SORTS[sort.by]?.value;
  const flip = sort.way === "descending" ? -1 : 1;
  if (!value) return flip === 1 ? rows : [...rows].reverse();
  const at = new Map(rows.map((task, index) => [task.uid, index]));
  const of = new Map(rows.map((task) => [task.uid, value(task, names)]));
  return [...rows].sort((a, b) => {
    const va = of.get(a.uid);
    const vb = of.get(b.uid);
    if ((va === "") !== (vb === "")) return va === "" ? 1 : -1;
    return flip * compare(va, vb) || at.get(a.uid) - at.get(b.uid);
  });
}

/**
 * What `order` needs of the page beyond the tasks: the List's sort and the repos' names from the
 * store, the width the Graph has (0 when it is not drawn), which says whether it is roomy, and
 * whether the Graph hides its finished tasks.
 */
export const arranged = (state, graphWidth = state.graphWidth ?? 0) => ({
  sort: state.listSort,
  repos: state.repos,
  graphWidth,
  hideDone: !state.graphDone,
});

/**
 * The uids of the tasks given, in the order a view shows them, for the keys that step through tasks.
 * The board runs down each column, lane by lane when `group` is "epic"; the list runs by the sort
 * its header holds (`on.sort`; bd ready order by default); the
 * graph runs as Tab walks it: in a roomy one (`on.graphWidth` at least ROOMY) the linked columns,
 * then the unlinked rows, and in a narrow one layer by layer, without the done tasks when
 * `on.hideDone`.
 */
export function order(view, group, tasks, epics, now, rules, on = {}) {
  let shown;
  if (view === "list") {
    const byColumn = [...tasks].sort((a, b) => workflow(a) - workflow(b) || Date.parse(b.updated) - Date.parse(a.updated));
    const names = {
      repos: new Map((on.repos ?? []).map(({ key, name }) => [key, name])),
      epics: new Map(epics.map(({ key, title }) => [key, title])),
    };
    shown = sortRows(byColumn, on.sort ?? LIST_SORT, names);
  } else if (view === "graph") {
    const placed = layout(on.hideDone ? withoutDone(tasks).tasks : tasks);
    const nodes = (on.graphWidth ?? 0) >= ROOMY ? wide(placed) : null;
    shown = (nodes ? [...nodes.columns.flat(), ...nodes.loose] : placed.nodes).map((node) => node.task);
  } else {
    const groups = group === "epic" ? lanes(tasks, epics).map((lane) => lane.tasks) : [tasks];
    shown = groups.flatMap((cards) => columns(cards, now, rules)).flatMap((column) => column.tasks);
  }
  return shown.map((task) => task.uid);
}

/** The element prefix a view draws for a task, by view. */
const ELEMENT = { board: "card", list: "row", graph: "node" };

/**
 * The element id the active view draws for `task`, or "" when the view draws none:
 * a filtered-out task is in no view; in the board, an epic under epic grouping heads its lane,
 * a done task outside the rules' Done window is folded out by `columns`, and a task in a folded
 * epic lane has no visible card; in the graph, a done task is hidden unless `graphDone` is on.
 */
export function elementOf(state, tasks, task, now) {
  if (!task || !tasks.some((one) => one.uid === task.uid)) return "";
  if (state.view === "graph") {
    if (!state.graphDone && task.column === "done") return "";
    return `${ELEMENT.graph}-${task.short}`;
  }
  if (state.view === "list") return `${ELEMENT.list}-${task.short}`;
  if (state.group === "epic") {
    if (task.is_epic) return "";
    const filtering =
      (state.query ?? "").trim() !== "" ||
      Object.entries(state.filters ?? {}).some(([field, value]) => value && field !== "repo");
    const all = state.tasks ?? tasks;
    const lane = lanes(tasks, state.epics ?? [], all).find((one) => one.key === (task.epic ?? NONE));
    if (lane && !laneOpened(lane, state.folds, busyEpics(all), { search: filtering ? "1" : "" })) {
      return "";
    }
  }
  if (state.rules) {
    const col = columns([task], now, state.rules).find((one) => one.key === task.column);
    if (!col || !col.tasks.some((one) => one.uid === task.uid)) return "";
  }
  return `${ELEMENT.board}-${task.short}`;
}

// What a folded attention row calls the findings of a rule (sweep.py's rules); one not here goes by its name.
export const RULES = {
  "missing-ticket": "ticket names no file in the project",
  "stale-claim": "claimed, with no recent update",
  "reattach-failed": "agent could not be reattached",
  merged: "pull request merged, task not closed",
  landed: "ticket landed, task not closed",
  "closed-pull": "pull request closed unmerged",
  "parent-done": "all children closed, task still open",
};

// The findings that need the owner now (sweep.py names the rules): a claim nobody works holds its
// task, a pull request closed unmerged leaves its task's work to a decision, and an agent a handover
// could not reattach waits for a Resume.
export const NOW = new Set(["stale-claim", "closed-pull", "reattach-failed"]);

/** The repos the repo filter leaves on the board, in the snapshot's order. */
export const shownRepos = (state) =>
  state.repos.filter((repo) => !state.filters.repo || repo.key === state.filters.repo);

/** What the attention tool counts: each finding of a shown repo, and a repo whose tracker cannot be read. */
export const attentionCount = (state) =>
  shownRepos(state).reduce((count, repo) => count + repo.findings.length + (repo.error ? 1 : 0), 0);

/** How many findings of the shown repos need the owner now, plus each unreadable tracker. */
export const urgentCount = (state) =>
  shownRepos(state).reduce(
    (count, repo) => count + repo.findings.filter((finding) => NOW.has(finding.rule)).length + (repo.error ? 1 : 0),
    0,
  );
