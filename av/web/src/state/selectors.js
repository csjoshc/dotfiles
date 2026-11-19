// What the board's views show, computed from the store's plain data. A pure module: it imports
// nothing, changes no input, and takes the time as `now` (epoch milliseconds), so tests fix it.

/** The board's columns in order: the values of a task's `column`. */
export const COLUMNS = ["todo", "working", "needs_you", "in_review", "done"];
/** The epic and agent filters' value for a task with none, and the key of the lane of such tasks. */
export const NONE = "none";

const DAY = 24 * 60 * 60 * 1000;
/** How long the Done column keeps a closed task. */
const DONE_DAYS = 7;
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
  state: (task) => [task.column],
  repo: (task) => [task.repo],
  epic: (task) => [task.epic ?? NONE],
  agent: (task) => [task.agent?.harness ?? NONE],
  time: (task, now) => TIMES.filter((time) => within(task, time, now)),
};
const FIELDS = Object.keys(FACETS);
/** The fields whose values list in a fixed order, not by name. */
const FIXED = { state: COLUMNS, time: TIMES };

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

/**
 * For each filter field, the values left to choose, as `{value, name, count}`: those of the tasks
 * that pass the search terms and every other field's filter. `name` is the repo's name or the
 * epic's title, else the value. Values list by name with NONE last; columns and times keep their
 * own order. A chosen value stays listed at 0, so its select can still show it.
 */
export function facets(tasks, epics, repos, filters, terms, now) {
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
  return Object.fromEntries(FIELDS.map((field) => {
    const count = counts[field];
    if (filters[field] && !count.has(filters[field])) count.set(filters[field], 0);
    const rank = (value) => (FIXED[field] ? FIXED[field].indexOf(value) : Number(value === NONE));
    const values = [...count].map(([value, n]) => ({ value, name: names[field]?.get(value) ?? value, count: n }));
    return [field, values.sort((a, b) => rank(a.value) - rank(b.value) || a.name.localeCompare(b.name))];
  }));
}

/**
 * The five columns of the tasks given, as `{key, tasks, older}`, each with its tasks in their order.
 * Done holds what closed in the last DONE_DAYS, newest first, and `older` counts what it leaves out.
 */
export function columns(tasks, now) {
  return COLUMNS.map((key) => {
    const all = tasks.filter((task) => task.column === key);
    if (key !== "done") return { key, tasks: all, older: 0 };
    const closed = (task) => Date.parse(task.closed);
    const recent = all.filter((task) => closed(task) >= now - DONE_DAYS * DAY);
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

/** How many tasks wait in the needs you column. */
export function needsYou(tasks) {
  return tasks.filter((task) => task.column === "needs_you").length;
}

/** How many steps come before each task: its longest chain of prerequisites among the tasks given. */
function layers(tasks) {
  const needs = new Map(tasks.map((task) => [task.uid, task.needs]));
  const depth = new Map();
  const path = new Set();
  const walk = (uid) => {
    if (!depth.has(uid)) {
      // In a cycle the edge back counts as no step, so the walk ends (as the server's board.layers).
      path.add(uid);
      const before = needs.get(uid).filter((need) => needs.has(need) && !path.has(need));
      depth.set(uid, Math.max(0, ...before.map((need) => walk(need) + 1)));
      path.delete(uid);
    }
    return depth.get(uid);
  };
  for (const task of tasks) walk(task.uid);
  return depth;
}

/**
 * The uids of the tasks given, in the order a view shows them, for the keys that step through tasks.
 * The board runs down each column, lane by lane when `group` is "epic"; the list runs by column,
 * then by the last change, newest first; the graph runs layer by layer.
 */
export function order(view, group, tasks, epics, now) {
  let shown;
  if (view === "list") {
    const rank = (task) => COLUMNS.indexOf(task.column);
    shown = [...tasks].sort((a, b) => rank(a) - rank(b) || Date.parse(b.updated) - Date.parse(a.updated));
  } else if (view === "graph") {
    const depth = layers(tasks);
    shown = [...tasks].sort((a, b) => depth.get(a.uid) - depth.get(b.uid));
  } else {
    const groups = group === "epic" ? lanes(tasks, epics).map((lane) => lane.tasks) : [tasks];
    shown = groups.flatMap((cards) => columns(cards, now)).flatMap((column) => column.tasks);
  }
  return shown.map((task) => task.uid);
}

/**
 * `fn` with its last answer kept: called again with the same arguments (each `===`), it answers
 * that same object, so a view that compares props by identity is not drawn again. One memo per
 * place of use, and a `now` that moves seldom: a new value of any argument computes again.
 */
export function memo(fn) {
  let last;
  let answer;
  return (...args) => {
    if (!last || last.length !== args.length || args.some((arg, i) => arg !== last[i])) {
      answer = fn(...args);
      last = args;
    }
    return answer;
  };
}
