// j and k step through the tasks in the order the view shows them, and the drawer's arrows step
// the same way. The order's one owner is selectors.js `order`, which reads the list's sort and the
// graph's width from `arranged(state)` — so a move on a sorted List follows its rows.
import { render } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { VirtuosoMockContext } from "react-virtuoso";

import { DRAWN, MOVES, stepFrom, typing, useKeys } from "./keys.js";
import { ListView } from "./components/ListView.jsx";
import { initialState, reducer, select, setGraphWidth, setListSort, snapshot } from "./state/store.js";
import { RULES as rules, view as makeView } from "./test-views.js";

const view = (uid, title, column, updated) => makeView(uid, { title, column, updated });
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

it("stepFrom steps within order and respects enter flag when absent", () => {
  const state = [snapshot(board), setListSort({ by: "title", way: "ascending" })].reduce(
    reducer,
    initialState({ view: "list" }),
  );
  expect(MOVES).toEqual({ j: 1, ArrowDown: 1, k: -1, ArrowUp: -1 });
  expect(DRAWN).toEqual({ board: "card", list: "row", graph: "node" });
  expect(typeof typing).toBe("function");
  expect(stepFrom(state, state.tasks, 0, "r1/b", 1)).toBe("r1/c");
  expect(stepFrom(state, state.tasks, 0, "r1/missing", 1)).toBeUndefined();
  expect(stepFrom(state, state.tasks, 0, "r1/missing", 1, { enter: true })).toBe("r1/b");
  expect(stepFrom(state, state.tasks, 0, "r1/missing", -1, { enter: true })).toBe("r1/a");
});

it("useKeys binds its keydown listener once across re-renders and reads latest state", async () => {
  const add = vi.spyOn(document, "addEventListener");
  const remove = vi.spyOn(document, "removeEventListener");
  const first = [snapshot(board), select("r1/b"), setListSort({ by: "title", way: "ascending" })].reduce(
    reducer,
    initialState({ view: "list" }),
  );
  const second = reducer(first, select("r1/c"));
  const dispatch = vi.fn();
  const { rerender, unmount } = render(<Keys state={first} dispatch={dispatch} tasks={first.tasks} now={0} />);
  const keydownAdds = () => add.mock.calls.filter(([name]) => name === "keydown").length;
  expect(keydownAdds()).toBe(1);

  rerender(<Keys state={second} dispatch={dispatch} tasks={second.tasks} now={0} />);
  expect(keydownAdds()).toBe(1);
  expect(remove.mock.calls.filter(([name]) => name === "keydown")).toHaveLength(0);

  await userEvent.setup().keyboard("j");
  expect(dispatch).toHaveBeenCalledWith(select("r1/a"));
  unmount();
  expect(remove.mock.calls.filter(([name]) => name === "keydown")).toHaveLength(1);
});
