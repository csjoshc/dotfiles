// j and k step through the tasks in the order the view shows them, and the drawer's arrows step
// the same way. The view's own draw is the one owner of that order — the list's sort lives in the
// List view, the roomy graph's arrangement in the Graph view — so the keys read it back from the
// page (keys.js `drawn`), where `order`'s one answer cannot follow either.
import { render } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { VirtuosoMockContext } from "react-virtuoso";

import { drawn, useKeys } from "./keys.js";
import { BoardView } from "./components/BoardView.jsx";
import { ListView } from "./components/ListView.jsx";
import { layout, wide } from "./state/graph.js";
import { order } from "./state/selectors.js";
import { initialState, reducer, select, snapshot } from "./state/store.js";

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

it("a move on the list follows the rows' sort, not the unsorted order", async () => {
  const state = [snapshot(board), select("r1/b")].reduce(reducer, initialState({ view: "list" }));
  const dispatch = vi.fn();
  const { getByRole } = render(
    <VirtuosoMockContext.Provider value={{ viewportHeight: 1000, itemHeight: 30 }}>
      <ListView state={state} dispatch={() => {}} tasks={state.tasks} now={Date.parse("2026-11-04T00:00:00Z")} />
      <Keys state={state} dispatch={dispatch} tasks={state.tasks} now={0} />
    </VirtuosoMockContext.Provider>,
  );
  const user = userEvent.setup();
  await user.click(getByRole("button", { name: /Title/ }));
  // By title the rows run Apple, Mango, Zebra: b, c, a. Board order ends at b, so j did nothing.
  await user.keyboard("j");
  expect(dispatch).toHaveBeenCalledWith(select("r1/c"));
});

it("drawn answers the nodes in the order the graph shows them", () => {
  // In a roomy window the columns order each node by what it waits on, not by layer and uid.
  const shown = [
    view("r1/a", "a", "todo", ""),
    view("r1/b", "b", "todo", ""),
    { ...view("r1/w", "w", "todo", ""), needs: ["r1/b"], layer: 1 },
    { ...view("r1/x", "x", "todo", ""), needs: ["r1/a"], layer: 1 },
    { ...view("r1/lone", "lone", "todo", ""), layer: 1 },
  ];
  const { columns, loose } = wide(layout(shown));
  const wanted = [...columns.flat(), ...loose].map((node) => node.task.uid);
  const made = [...columns.flat(), ...loose].map((node) => {
    const el = document.createElement("button");
    el.id = `node-${node.task.short}`;
    document.body.appendChild(el);
    return el;
  });
  expect(order("graph", "none", shown, [], 0, undefined)).not.toEqual(wanted);
  expect(drawn("graph", shown)).toEqual(wanted);
  made.forEach((el) => el.remove());
});

it("drawn on the board walks the cards the page shows", () => {
  const state = [snapshot(board)].reduce(reducer, initialState());
  const dispatch = vi.fn();
  render(<BoardView state={state} dispatch={dispatch} tasks={state.tasks} now={0} />);
  expect(drawn("board", state.tasks)).toEqual(["r1/a", "r1/c", "r1/b"]);
});
