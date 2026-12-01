// A view another plan shapes, with labels, actions and fields this client has no word for, goes
// through the reducer and the selectors as it came: the task the store holds is that same object,
// and the board places it by its column alone. The views are written out here, so the file imports
// the reducer and the selectors alone.
import { columns, filterTasks } from "../state/selectors.js";
import * as store from "../state/store.js";
// The rules a snapshot carries (views.py's `rules`).
import { RULES, view as makeView } from "../test-views.js";

const NOW = Date.parse("2026-11-20T12:00:00Z");
const REPO = { key: "p1", name: "north", error: "", findings: [] };
const view = (id, more = {}) =>
  makeView(`p1/${id}`, {
    state: "working",
    column: "working",
    label: "Working",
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
