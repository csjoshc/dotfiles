// A view another plan shapes, with labels, actions and fields this client has no word for, goes
// through the reducer and the selectors as it came: the task the store holds is that same object,
// and the board places it by its column alone. The views are written out here, so the file imports
// the reducer and the selectors alone.
import { columns, filterTasks } from "../state/selectors.js";
import * as store from "../state/store.js";

const NOW = Date.parse("2026-11-20T12:00:00Z");
// The rules a snapshot carries (routes/board_api.py).
const RULES = { columns: ["todo", "working", "needs_you", "in_review", "done"], done_days: 7, text_cap: 10_000 };
const REPO = { key: "p1", name: "north", error: "", findings: [] };
const view = (id, more = {}) => ({
  uid: `p1/${id}`,
  repo: "p1",
  id,
  title: `Task ${id}`,
  state: "working",
  column: "working",
  label: "Working",
  agent: null,
  epic: null,
  is_epic: false,
  request: null,
  actions: [],
  primary: "",
  created: "2026-11-20T09:00:00Z",
  updated: "2026-11-20T09:00:00Z",
  ...more,
});

describe("a view shaped by another plan", () => {
  it("a view the client does not know passes through the reducer and the selectors", () => {
    const strange = view("p1-1", {
      state: "stopped",
      column: "in_review",
      label: "In review, reviewing",
      actions: [{ verb: "review", label: "Request review", primary: false, disabled: "", tip: "Ask a reviewer" }],
      review: { round: 2, findings: ["one"] },
      behind: { base: "main", merges: 3 },
    });
    const plain = view("p1-2");
    let state = store.reducer(store.initialState(), store.snapshot({ version: 1, repos: [REPO], tasks: [plain], epics: [], rules: RULES }));
    state = store.reducer(state, store.task({ task: strange }));

    expect(store.taskOf(state, strange.uid)).toBe(strange);
    const shown = filterTasks(state.tasks, state.epics, state.repos, state.filters, [], NOW);
    expect(shown).toContain(strange);
    const placed = Object.fromEntries(columns(shown, NOW, state.rules).map(({ key, tasks }) => [key, tasks.map((task) => task.uid)]));
    expect(placed.in_review).toEqual([strange.uid]);
    expect(placed.working).toEqual([plain.uid]);
  });
});
