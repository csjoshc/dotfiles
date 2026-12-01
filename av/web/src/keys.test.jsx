// j and k step through the tasks in the order the view shows them, and the drawer's arrows step
// the same way. The order's one owner is selectors.js `order`, which reads the list's sort and the
// graph's width from `arranged(state)` — so a move on a sorted List follows its rows.
import { render } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { VirtuosoMockContext } from "react-virtuoso";

import { useKeys } from "./keys.js";
import { ListView } from "./components/ListView.jsx";
import { initialState, reducer, select, setGraphWidth, setListSort, snapshot } from "./state/store.js";

const rules = { columns: ["todo", "working", "needs_you", "in_review", "done"], done_days: 7, text_cap: 10_000 };
const view = (uid, title, column, updated) => ({
  uid,
  id: uid.slice(3),
  short: uid.slice(3),
  title,
  column,
  updated,
  repo: "r1",
  request: null,
});
const tasks = [
  view("r1/a", "Zebra", "todo", "2026-11-01T00:00:00Z"),
  view("r1/b", "Apple", "working", "2026-11-02T00:00:00Z"),
  view("r1/c", "Mango", "todo", "2026-11-03T00:00:00Z"),
];
const board = {
  version: 1,
  repos: [{ key: "r1", name: "dotfiles", error: "", findings: [] }],
  tasks,
  epics: [],
  rules,
};

const Keys = ({ state, dispatch, tasks: shown, now }) => {
  useKeys({ state, dispatch, tasks: shown, now });
  return null;
};

it("a move on the list follows the rows' sort, not the unsorted order", () => {
  const state = [snapshot(board), select("r1/b"), setListSort({ by: "title", way: "ascending" })].reduce(
    reducer,
    initialState({ view: "list" }),
  );
  const dispatch = vi.fn();
  render(
    <VirtuosoMockContext.Provider value={{ viewportHeight: 1000, itemHeight: 30 }}>
      <ListView state={state} dispatch={() => {}} tasks={state.tasks} now={Date.parse("2026-11-04T00:00:00Z")} />
      <Keys state={state} dispatch={dispatch} tasks={state.tasks} now={0} />
    </VirtuosoMockContext.Provider>,
  );
  // By title the rows run Apple, Mango, Zebra: b, c, a. Board order ends at b, so j did nothing.
  return userEvent
    .setup()
    .keyboard("j")
    .then(() => expect(dispatch).toHaveBeenCalledWith(select("r1/c")));
});

it("a move on the graph reads state.graphWidth from the store without querying the DOM", async () => {
  // a -> b is linked; z is unlinked. Roomy order is a, b, z; narrow layer order is a, z, b.
  const linked = [
    { ...view("r1/a", "A", "todo", "2026-11-01T00:00:00Z"), needs: [], layer: 0 },
    { ...view("r1/z", "Z", "todo", "2026-11-02T00:00:00Z"), needs: [], layer: 0 },
    { ...view("r1/b", "B", "todo", "2026-11-03T00:00:00Z"), needs: ["r1/a"], layer: 1 },
  ];
  const graphBoard = { ...board, tasks: linked };
  const roomy = [snapshot(graphBoard), select("r1/a"), setGraphWidth(900)].reduce(
    reducer,
    initialState({ view: "graph" }),
  );
  const dispatch = vi.fn();
  render(<Keys state={roomy} dispatch={dispatch} tasks={roomy.tasks} now={0} />);
  await userEvent.setup().keyboard("j");
  expect(dispatch).toHaveBeenCalledWith(select("r1/b"));
});
