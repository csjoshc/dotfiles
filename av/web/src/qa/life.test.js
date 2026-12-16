// One task's life as the server tells it, from the board's load to its merge: each event applied to
// the store in order, and after each what the selectors make of it. The views are written out here
// as the server sends them for each state, so the file imports the reducer and the selectors alone.
import { columns, needsYou } from "../state/selectors.js";
import * as store from "../state/store.js";

// The closes below are inside the week the Done column shows.
const NOW = Date.parse("2026-11-20T12:00:00Z");
const REPO = { key: "north", name: "north", error: "", findings: [] };
const action = (verb, label, primary = false) => ({ verb, label, primary, disabled: "", tip: "" });
const AGENT = { harness: "codex", session: "sess-north-7", label: "codex · sess" };
const PULL = { number: 31, url: "https://github.com/north/app/pull/31", state: "open" };
const REQUEST = {
  id: 1001,
  wants: "The agent wants to run a command",
  shown: "```\nrm -rf build\n```",
  allow: "yes",
  deny: "no",
  note: "",
};
const RUNNING = [
  action("reply", "Reply", true),
  action("diff", "View changes"),
  action("open", "Open"),
  action("terminal", "Copy attach command"),
  action("stop", "Stop"),
  action("cancel", "Cancel"),
];

// What every view of the task holds, whatever its state.
const SAME = {
  uid: "north/north-7",
  repo: "north",
  id: "north-7",
  short: "7",
  title: "Make the board's empty state read well",
  harness: "codex",
  epic: null,
  is_epic: false,
  needs: [],
  dependents: [],
  summary: "",
  ticket: false,
  created: "2026-11-20T09:00:00Z",
  close_reason: null,
};
// A second task that nothing happens to: it stays where it is, the same object.
const OTHER = {
  ...SAME,
  uid: "north/north-8",
  id: "north-8",
  short: "8",
  title: "Wire the board's filter bar",
  state: "ready",
  column: "todo",
  label: "Ready",
  line: "",
  agent: null,
  actions: [action("start", "Start", true), action("cancel", "Cancel")],
  primary: "start",
  request: null,
  pr: null,
  updated: "2026-11-20T09:00:00Z",
  closed: null,
};

const READY = {
  ...SAME,
  state: "ready",
  column: "todo",
  label: "Ready",
  line: "",
  agent: null,
  actions: [action("start", "Start", true), action("cancel", "Cancel")],
  primary: "start",
  request: null,
  pr: null,
  updated: "2026-11-20T09:00:00Z",
  closed: null,
};
const STARTING = {
  ...SAME,
  state: "starting",
  column: "working",
  label: "Starting",
  line: "",
  agent: null,
  actions: [action("cancel", "Cancel")],
  primary: "",
  request: null,
  pr: null,
  updated: "2026-11-20T09:01:00Z",
  closed: null,
};
const WORKING = {
  ...SAME,
  state: "working",
  column: "working",
  label: "Working",
  line: "",
  agent: AGENT,
  actions: RUNNING,
  primary: "reply",
  request: null,
  pr: null,
  updated: "2026-11-20T09:01:05Z",
  closed: null,
};
const RUNS_A_COMMAND = {
  ...WORKING,
  label: "Working: pytest tests/board -q",
  line: "Running a command",
};
const ASKS_A_PERMISSION = {
  ...SAME,
  state: "needs_you",
  column: "needs_you",
  label: "Needs you",
  line: "",
  agent: AGENT,
  actions: [
    action("allow", "Allow", true),
    action("deny", "Deny", true),
    action("diff", "View changes"),
    action("open", "Open"),
  action("terminal", "Copy attach command"),
    action("stop", "Stop"),
    action("cancel", "Cancel"),
  ],
  primary: "answer",
  request: REQUEST,
  pr: null,
  updated: "2026-11-20T09:02:00Z",
  closed: null,
};
const ALLOWED = { ...RUNS_A_COMMAND, updated: "2026-11-20T09:03:00Z" };
const ASKS_A_QUESTION = {
  ...SAME,
  state: "needs_you",
  column: "needs_you",
  label: "Needs you",
  line: "",
  agent: AGENT,
  actions: RUNNING,
  primary: "reply",
  request: null,
  pr: null,
  updated: "2026-11-20T09:04:00Z",
  closed: null,
};
const ANSWERED = { ...WORKING, updated: "2026-11-20T09:05:00Z" };
const IN_REVIEW = {
  ...SAME,
  state: "in_review",
  column: "in_review",
  label: "In review",
  line: "",
  agent: AGENT,
  actions: [
    action("merge", "Merge", true),
    action("diff", "View changes"),
    action("reply", "Reply"),
    action("open", "Open"),
  action("terminal", "Copy attach command"),
    action("cancel", "Cancel"),
  ],
  primary: "merge",
  request: null,
  pr: PULL,
  updated: "2026-11-20T09:06:00Z",
  closed: null,
};
const ASKS_IN_REVIEW = {
  ...IN_REVIEW,
  primary: "answer",
  request: { ...REQUEST, id: 1002 },
  updated: "2026-11-20T09:06:30Z",
};
const DONE = {
  ...SAME,
  state: "done",
  column: "done",
  label: "Done",
  line: "",
  agent: AGENT,
  actions: [],
  primary: "",
  request: null,
  pr: { ...PULL, state: "merged" },
  updated: "2026-11-20T09:07:00Z",
  closed: "2026-11-20T09:07:00Z",
  close_reason: "Merged pull request #31",
};

// The rules a snapshot carries (views.py's `rules`).
const RULES = { columns: ["todo", "working", "needs_you", "in_review", "done"], done_days: 7, text_cap: 10_000 };

// The life in order: what happened, the event the server sends for it, the column the task is in
// after it, and how many tasks then wait on the owner.
const LIFE = [
  ["the board loads", store.snapshot({ version: 1, repos: [REPO], tasks: [READY, OTHER], epics: [], rules: RULES }), "todo", 0],
  ["Start is pressed", store.task({ task: STARTING }), "working", 0],
  ["its agent has a session", store.agent({ task: WORKING }), "working", 0],
  ["its agent runs a command", store.agent({ task: RUNS_A_COMMAND }), "working", 0],
  ["its agent asks a permission", store.permission({ task: ASKS_A_PERMISSION }), "needs_you", 1],
  ["Allow once is pressed", store.agent({ task: ALLOWED }), "working", 0],
  ["its agent ends its turn with a question", store.agent({ task: ASKS_A_QUESTION }), "needs_you", 1],
  ["a reply is sent", store.agent({ task: ANSWERED }), "working", 0],
  ["its agent opens a pull request", store.task({ task: IN_REVIEW }), "in_review", 0],
  ["its agent asks a permission in review", store.permission({ task: ASKS_IN_REVIEW }), "in_review", 1],
  ["the pull request is merged", store.task({ task: DONE }), "done", 0],
];

// The columns that hold the task, by the selector the Board view draws from.
const columnsOf = (state, uid) =>
  columns(state.tasks, NOW, state.rules)
    .filter((column) => column.tasks.some((task) => task.uid === uid))
    .map((column) => column.key);

describe("a task's life, as events", () => {
  it("a task's events move it through the columns", () => {
    let state = store.initialState();
    for (const [what, event, column, waiting] of LIFE) {
      state = store.reducer(state, event);
      // One column and no other: a card is never drawn twice, and never left behind.
      expect(columnsOf(state, SAME.uid), `the column after ${what}`).toEqual([column]);
      expect(needsYou(state.tasks), `Needs you after ${what}`).toBe(waiting);
      expect(state.tasks.map((task) => task.uid), `the tasks after ${what}`).toEqual([SAME.uid, OTHER.uid]);
      expect(store.taskOf(state, SAME.uid), `the view after ${what}`).toBe(event.payload.task ?? READY);
      // The task beside it is the object the snapshot brought, in the column it was in.
      expect(store.taskOf(state, OTHER.uid), `the other task after ${what}`).toBe(OTHER);
      expect(columnsOf(state, OTHER.uid), `the other task's column after ${what}`).toEqual(["todo"]);
    }
    // Each new request queued a notice; the question, which is no request, queued none.
    expect(state.notices).toEqual([
      { uid: SAME.uid, requestId: REQUEST.id },
      { uid: SAME.uid, requestId: 1002 },
    ]);
  });
});
