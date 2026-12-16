// The board's one store: what the server last said (repos, tasks, epics, activity) and what the owner
// is looking at (view, filters, selection, drawer, dialog). `reducer` is pure: an action in, a state
// out, the state it was given untouched. It imports only rules.js and reads no page, so node runs it.
//
// An action is `{type, ...}` and its type is its creator's name. A server event's action carries the
// payload as the server sent it, `{type: "task", payload: {task: view}}`, so one listener serves all.
// No value is checked here: the app dispatches its own, and url.js checks what the address holds, but
// for the state filter, which a snapshot checks against the columns its rules name.
import { columnsOf } from "../rules.js";
import { keep, kept } from "./kept.js";

// Where the owner's lane folds are kept, `{<lane key>: open}`; a lane not in it takes its default.
const FOLDS_KEY = "av-board-lanes";
const parseFolds = (raw) => {
  const held = JSON.parse(raw);
  return held && typeof held === "object" && !Array.isArray(held) ? held : undefined;
};
export const readFolds = () => kept(FOLDS_KEY, parseFolds, {});
export const saveFolds = (folds) => keep(FOLDS_KEY, JSON.stringify(folds));

// The List's grouping is the browser's own, kept apart from the board's: the List starts flat.
const LIST_GROUP_KEY = "av-board-list-group";
export const readListGroup = () => kept(LIST_GROUP_KEY, (raw) => raw || undefined, undefined);
export const saveListGroup = (group) => keep(LIST_GROUP_KEY, group);

/** Stable key for one finding row: repo, task uid ("" for tracker-level), and rule. */
export const findingKey = (repoKey, finding) => `${repoKey}|${finding.uid || ""}|${finding.rule}`;

// A fresh page. `fromUrl` is what url.js decodes: view, group, list sort, the Graph's done tasks
// and fit, filters, query and drawer.
export const initialState = (fromUrl = {}) => ({
  repos: [], // {key, name, error, findings}, in the snapshot's order
  tasks: [], // task views in board order; an update swaps one object and keeps every other
  index: new Map(), // uid -> its place in tasks
  epics: [], // {key, title, repos, done, total} as of the last snapshot: no event carries an epic
  rules: null, // the server's rules (rules.js reads them), as of the last snapshot that held them
  revision: 0, // the sequence last applied; a snapshot at or below it is older news and is dropped
  activity: {}, // uid -> the entries heard since the page loaded, the last 200
  detail: null, // task.json of the open drawer's task, and of no other
  view: "board", // board, list or graph
  group: "epic", // none or epic; a first visit groups by epic
  folds: readFolds(), // lane key -> open; persisted in localStorage
  listSort: null, // {by, way}: the List's header sort (selectors.LIST_SORTS); null is bd ready order
  graphDone: false, // whether the Graph shows the done tasks
  graphFit: false, // whether the Graph draws as small as it takes to show the whole
  graphWidth: 0, // measured clientWidth of the Graph view; 0 when not mounted
  filters: { state: "", repo: "", epic: "", agent: "", time: "" }, // "" filters nothing
  query: "",
  filterContext: null, // {filters, query} before Needs you, put back by one press; null when none
  selected: null, // a uid
  bulk: [], // uids checked for a bulk action
  hovered: null, // a uid
  drawer: null, // {uid, part}: part is the drawer part to scroll to, or null
  dialog: null, // {name, uid, seed}: name is new-task, cancel, merge, stop, help or attention
  zoom: 100, // per cent; the app loads and saves it, and alerts, in localStorage
  alerts: true, // the owner's switch, not whether the browser allows a notification
  pending: {}, // uid -> the verbs pressed and not yet answered
  refusals: [], // {uid, verb, said, done?}: a press's answer in the server's words; refusals are toasted, a done one confirms inline
  notices: [], // {uid, requestId}: permission requests not yet shown as a notification
  restart: { state: "idle", version: "", reason: "" }, // what the server says of a restart
  serving: [], // versions that served recently: more than one is a page and its data apart
  ...fromUrl,
});

// The server's log keeps as many entries per agent.
const KEPT = 200;

const places = (tasks) => new Map(tasks.map((view, at) => [view.uid, at]));

// A task's view by its uid, or undefined: the address can name a task before the board has loaded.
export const taskOf = (state, uid) => state.tasks[state.index.get(uid)];

// One task checked or unchecked for a bulk action, and all of them cleared.
const checkBulk = (state, uid) => {
  const at = state.bulk.indexOf(uid);
  return put(state, "bulk", at < 0 ? [...state.bulk, uid] : state.bulk.filter((each) => each !== uid));
};
const clearAllBulk = (state) => (state.bulk.length ? put(state, "bulk", []) : state);

// The same state when nothing changed, so React draws nothing again.
const put = (state, key, value) => (state[key] === value ? state : { ...state, [key]: value });

// One task's new view in the place of its old one. A task the board has not seen goes last.
const upsert = (state, view) => {
  const at = state.index.get(view.uid);
  if (at !== undefined) return { ...state, tasks: state.tasks.with(at, view) };
  const index = new Map(state.index).set(view.uid, state.tasks.length);
  return { ...state, tasks: [...state.tasks, view], index };
};

// A permission event: the task's new view, and a notice only when it holds a request it did not
// already. A snapshot's requests never are news.
const withPermission = (state, view) => {
  const asked = view.request?.id;
  const next = upsert(state, view);
  if (asked == null || asked === taskOf(state, view.uid)?.request?.id) return next;
  return { ...next, notices: [...next.notices, { uid: view.uid, requestId: asked }] };
};

// The task uid of either a plain task key or a findingKey (`<repo>|<uid>|<rule>`).
const taskUidOf = (key) => (typeof key === "string" && key.includes("|") ? key.split("|")[1] : key);

const pruneMap = (map, drop) => {
  const keys = Object.keys(map);
  if (!keys.some(drop)) return map;
  return Object.fromEntries(keys.filter((key) => !drop(key)).map((key) => [key, map[key]]));
};

const pruneList = (list, drop) => {
  const next = list.filter((each) => !drop(each));
  return next.length === list.length ? list : next;
};

// Drop inline finding refusals belonging to any repo in `repos` whose finding is no longer present.
const pruneFindingRefusals = (refusals, repos) => {
  const prefixes = repos.map((each) => `${each.key}|`);
  const live = new Set(repos.flatMap((each) => (each.findings ?? []).map((f) => findingKey(each.key, f))));
  return pruneList(
    refusals,
    (each) => each.inline && prefixes.some((prefix) => each.uid.startsWith(prefix)) && !live.has(each.uid),
  );
};

// Clear references to tasks the board lost, not a deep link it has never seen.
const forget = (state, gone) => ({
  selected: gone(state.selected) ? null : state.selected,
  bulk: state.bulk.filter((uid) => !gone(uid)),
  hovered: gone(state.hovered) ? null : state.hovered,
  drawer: gone(state.drawer?.uid) ? null : state.drawer,
  detail: gone(state.drawer?.uid) ? null : state.detail,
  dialog: gone(state.dialog?.uid) ? null : state.dialog,
  pending: pruneMap(state.pending, (key) => gone(taskUidOf(key))),
  refusals: pruneList(state.refusals, (each) => gone(taskUidOf(each.uid))),
  notices: pruneList(state.notices, (each) => gone(each.uid)),
  activity: pruneMap(state.activity, (uid) => gone(uid)),
});

// A snapshot's replacement: only what the server holds changes, so a reconnect replays it and the
// owner's place stays.
function snapshotInto(state, payload) {
  const { repos, tasks, epics, rules = state.rules, restart = state.restart, serving = state.serving } = payload;
  const index = places(tasks);
  // An address names its state filter before any column is known: one the rules lack filters nothing.
  const named = !rules || !state.filters.state || columnsOf(rules).includes(state.filters.state);
  const filters = named ? state.filters : { ...state.filters, state: "" };
  const gone = forget(state, (uid) => state.index.has(uid) && !index.has(uid));
  const refusals = pruneFindingRefusals(gone.refusals, repos);
  return { ...state, repos, tasks, epics, rules, filters, index, restart, serving, ...gone, refusals };
}

// A filter or search typed by hand is a new context: the one Needs you kept is no longer what to restore.
const filtering = (state, { field, value }) =>
  state.filters[field] === value
    ? state
    : { ...state, filters: { ...state.filters, [field]: value }, filterContext: null };
const querying = (state, query) => (state.query === query ? state : { ...state, query, filterContext: null });

// The Needs you press layers its state filter on what is chosen and keeps that context; Restore puts
// the filters and text back in one press, once.
function context(state, back) {
  if (back) {
    if (!state.filterContext) return state;
    const { filters, query } = state.filterContext;
    return { ...state, filters, query, filterContext: null };
  }
  const filterContext = state.filterContext ?? { filters: state.filters, query: state.query };
  return { ...state, filterContext, filters: { ...state.filters, state: "needs_you" } };
}

// The dialog an openDialog action names: `uid` for cancel and merge, `seed` for a seeded New task.
const dialogOf = (action) => ({ name: action.name, uid: action.uid ?? null, seed: action.seed ?? null });

// The settled case of the reducer below: a refusal keeps the server's words, and `inline` when the view
// that was pressed tells it, so the toasts leave it out. A success with a sentence is kept marked done,
// so the pressed view confirms inline beside its button; the toasts leave a done one out too. A success
// with no sentence (Open, Copy) by design clears the task's confirmed entries across verbs, or an
// earlier press's sentence would stay as the latest confirmation.
function settledOf(state, { uid, verb, said, done, inline }) {
  const { [uid]: out = [], ...pending } = state.pending;
  const still = out.filter((each) => each !== verb);
  if (still.length) pending[uid] = still;
  if (done && !said) return { ...state, pending, refusals: pruneList(state.refusals, (each) => each.done && each.uid === uid) };
  const refusal = { uid, verb, said, ...(done ? { done: true } : {}), ...(inline ? { inline } : {}) };
  const kept = done ? state.refusals.filter((each) => !(each.done && each.uid === uid && each.verb === verb)) : state.refusals;
  return { ...state, pending, refusals: [...kept, refusal] };
}

function reducer(state, action) {
  switch (action.type) {
    case "snapshot":
      return snapshotInto(state, action.payload);
    case "epics":
      // A lane's first child: the server sends the lanes whole, so an epic appears without a reload.
      return put(state, "epics", action.payload.epics);
    case "task":
    case "agent":
      return upsert(state, action.payload.task);
    case "permission":
      return withPermission(state, action.payload.task);
    case "removed": {
      const { uid } = action.payload;
      if (!state.index.has(uid)) return state;
      const tasks = state.tasks.filter((view) => view.uid !== uid);
      return { ...state, tasks, index: places(tasks), ...forget(state, (ref) => ref === uid) };
    }
    case "repo": {
      const entry = action.payload.repo;
      const at = state.repos.findIndex((each) => each.key === entry.key);
      const repos = at < 0 ? [...state.repos, entry] : state.repos.with(at, entry);
      const refusals = pruneFindingRefusals(state.refusals, [entry]);
      return { ...state, repos, refusals };
    }
    case "activity": {
      const { uid, entry } = action.payload;
      const entries = state.activity[uid] ?? [];
      const at = entries.findIndex((each) => each.id === entry.id);
      const next = at < 0 ? [...entries, entry].slice(-KEPT) : entries.with(at, entry);
      return { ...state, activity: { ...state.activity, [uid]: next } };
    }
    case "detail":
      // An answer that comes back after the drawer closed or moved to another task is dropped.
      return state.drawer?.uid === action.uid ? { ...state, detail: action.detail } : state;

    case "setView":
      return put(state, "view", action.view);
    case "setGroup":
      return put(state, "group", action.group);
    case "setFolds":
      return put(state, "folds", action.folds);
    case "setListSort": {
      const was = state.listSort;
      const same = was ? was.by === action.sort?.by && was.way === action.sort?.way : action.sort == null;
      return same ? state : { ...state, listSort: action.sort };
    }
    case "setGraphDone":
      return put(state, "graphDone", action.on);
    case "setGraphFit":
      return put(state, "graphFit", action.on);
    case "setGraphWidth":
      return put(state, "graphWidth", action.width);
    case "setFilter":
      return filtering(state, action);
    case "setQuery":
      return querying(state, action.query);
    case "filterContext":
      return context(state, action.back);
    case "select":
      return put(state, "selected", action.uid);
    case "toggleBulk":
      return checkBulk(state, action.uid);
    case "clearBulk":
      return clearAllBulk(state);
    case "hover":
      return put(state, "hovered", action.uid);
    case "openDrawer": {
      // A new drawer object on every press, also for the place it is at: the drawer scrolls on each.
      const same = state.drawer?.uid === action.uid;
      const drawer = { uid: action.uid, part: action.part ?? null };
      return { ...state, drawer, detail: same ? state.detail : null };
    }
    case "closeDrawer":
      return state.drawer ? { ...state, drawer: null, detail: null } : state;
    case "openDialog":
      return { ...state, dialog: dialogOf(action) };
    case "closeDialog":
      return put(state, "dialog", null);
    case "setZoom":
      return put(state, "zoom", action.zoom);
    case "setAlerts":
      return put(state, "alerts", action.alerts);
    case "pending": {
      const { uid, verb } = action;
      const out = state.pending[uid] ?? [];
      if (out.includes(verb)) return state;
      // Pressing a refused button again answers its refusal, so that one goes.
      const refusals = state.refusals.filter((each) => each.uid !== uid || each.verb !== verb);
      return { ...state, pending: { ...state.pending, [uid]: [...out, verb] }, refusals };
    }
    case "settled":
      return settledOf(state, action);
    case "dismissNotice": {
      const others = (each) => each !== action.notice;
      return { ...state, notices: state.notices.filter(others), refusals: state.refusals.filter(others) };
    }
    default:
      return state;
  }
}

// The reducer the app dispatches to. A snapshot at or below the revision already applied is older
// news than an event that landed while it was in flight, so it is dropped. Anything applied carries
// the server's sequence forward.
function revisioned(state, action) {
  switch (action.type) {
    // The restart notice and the versions serving are not board data: each event replaces both whole.
    case "restart":
      return { ...state, restart: action.payload.restart, serving: action.payload.serving };
  }
  const { revision } = action.payload ?? {};
  if (action.type === "snapshot" && state.revision > 0 && Number.isFinite(revision) && revision <= state.revision) {
    return state;
  }
  const next = reducer(state, action);
  return next !== state && Number.isFinite(revision) && revision > next.revision ? { ...next, revision } : next;
}
export { revisioned as reducer };

// The server's events under the server's own names (views.EVENTS). Each takes the event's payload.
const event = (type) => (payload) => ({ type, payload });
export const snapshot = event("snapshot");
export const task = event("task");
export const agent = event("agent");
export const permission = event("permission");
export const removed = event("removed");
export const repo = event("repo");
export const activity = event("activity");
export const epics = event("epics");
export const restart = event("restart");
// task.json as answered for `uid`.
export const detail = (uid, json) => ({ type: "detail", uid, detail: json });

export const setView = (view) => ({ type: "setView", view });
export const setGroup = (group) => ({ type: "setGroup", group });
export const setFolds = (folds) => ({ type: "setFolds", folds });
// `sort` is {by, way}: a name of selectors.LIST_SORTS and "ascending" or "descending"; null is by state.
export const setListSort = (sort) => ({ type: "setListSort", sort });
export const setGraphDone = (on) => ({ type: "setGraphDone", on });
export const setGraphFit = (on) => ({ type: "setGraphFit", on });
export const setGraphWidth = (width) => ({ type: "setGraphWidth", width });
// `field` is state, repo, epic, agent or time, and "" clears it.
export const setFilter = (field, value) => ({ type: "setFilter", field, value });
export const setQuery = (query) => ({ type: "setQuery", query });
// Needs you on top of the current filters, and back to them: the header tool's press and the
// filter bar's Restore.
export const layerNeedsYou = () => ({ type: "filterContext", back: false });
export const restoreFilters = () => ({ type: "filterContext", back: true });
export const select = (uid) => ({ type: "select", uid });
export const toggleBulk = (uid) => ({ type: "toggleBulk", uid });
export const clearBulk = () => ({ type: "clearBulk" });
export const hover = (uid) => ({ type: "hover", uid });
export const openDrawer = (uid, part) => ({ type: "openDrawer", uid, part });
export const closeDrawer = () => ({ type: "closeDrawer" });
// `uid` is the task a cancel or a merge is about; the other dialogs have none.
// `seed` ({repo, parent}) seeds the New task dialog from a lane add; null otherwise.
export const openDialog = (name, uid, seed = null) => ({ type: "openDialog", name, uid, seed });
export const closeDialog = () => ({ type: "closeDialog" });
export const setZoom = (zoom) => ({ type: "setZoom", zoom });
export const setAlerts = (alerts) => ({ type: "setAlerts", alerts });
// A press sent to the server, then its answer: `said` is the server's sentence, `done` whether it ran,
// `inline` whether the view that was pressed tells the refusal itself.
export const pending = (uid, verb) => ({ type: "pending", uid, verb });
export const settled = (uid, verb, said, done, inline = false) => ({ type: "settled", uid, verb, said, done, inline });
// `notice` is one object of `notices` or of `refusals`, once the owner has been shown it.
export const dismissNotice = (notice) => ({ type: "dismissNotice", notice });
