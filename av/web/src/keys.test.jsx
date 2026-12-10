// j and k step through the tasks in the order the view shows them, and the drawer's arrows step
// the same way. The order's one owner is selectors.js `order`, which reads the list's sort and the
// graph's width from `arranged(state)` — so a move on a sorted List follows its rows.
import { useState } from "react";
import { render, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { VirtuosoMockContext } from "react-virtuoso";

import { DRAWN, MOVES, jumpFrom, stepFrom, typing, useKeys } from "./keys.js";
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

// A board that keeps its state, so a key's dispatch moves the selection as the app does.
const Live = ({ start, children }) => {
  const [state, setState] = useState(start);
  const dispatch = (action) => setState((was) => reducer(was, action));
  return children(state, dispatch);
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

it("jumpFrom pages through the order and clamps at its ends", () => {
  const state = [snapshot(board), setListSort({ by: "title", way: "ascending" })].reduce(
    reducer,
    initialState({ view: "list" }),
  );
  // By title the order runs b (Apple), c (Mango), a (Zebra).
  expect(jumpFrom(state, state.tasks, 0, "r1/b", 1)).toBe("r1/c");
  expect(jumpFrom(state, state.tasks, 0, "r1/b", 10)).toBe("r1/a");
  expect(jumpFrom(state, state.tasks, 0, "r1/a", 10)).toBe("r1/a");
  expect(jumpFrom(state, state.tasks, 0, "r1/b", "first")).toBe("r1/b");
  expect(jumpFrom(state, state.tasks, 0, "r1/b", "last")).toBe("r1/a");
  expect(jumpFrom(state, state.tasks, 0, "r1/missing", -1)).toBe("r1/a");
});

it("roving tabindex across cards and activity feed", async () => {
  const keys = userEvent.setup();
  const start = [snapshot(board), select("r1/b")].reduce(reducer, initialState({ view: "board" }));
  const { container } = render(
    <Live start={start}>
      {(state, dispatch) => (
        <>
          <div className="board-canvas">
            {state.tasks.map((task) => (
              <div key={task.uid} id={`card-${task.short}`} className="card" tabIndex={0} />
            ))}
          </div>
          <div className="feed">
            <ol className="feed-lines">
              <li>
                <span id="feed-one" tabIndex={0}>
                  one
                </span>
              </li>
              <li>
                <span id="feed-two" tabIndex={0}>
                  two
                </span>
              </li>
            </ol>
            <button type="button" id="feed-new">
              New activity
            </button>
          </div>
          <Keys state={state} dispatch={dispatch} tasks={state.tasks} now={0} />
        </>
      )}
    </Live>,
  );
  const CARDS = ".card";
  const FEED = ".feed-lines [tabindex], .feed > button";
  const tabs = (selector) => [...container.querySelectorAll(selector)].map((element) => element.tabIndex);
  // One stop per group: the selected card, and the feed's first control.
  expect(tabs(CARDS)).toEqual([-1, 0, -1]);
  expect(tabs(FEED)).toEqual([0, -1, -1]);

  // The feed's own keys patrol its controls and move the stop with the focus.
  container.querySelector("#feed-one").focus();
  await keys.keyboard("{ArrowDown}");
  expect(document.activeElement.id).toBe("feed-two");
  expect(tabs(FEED)).toEqual([-1, 0, -1]);
  await keys.keyboard("{End}");
  expect(document.activeElement.id).toBe("feed-new");
  expect(tabs(FEED)).toEqual([-1, -1, 0]);

  // j on a focused card carries the focus and the stop to the next one: the draw before the focus
  // is not the last word. The board runs down each column, so a (todo), c (todo), b (working).
  container.querySelector("#card-a").focus();
  await keys.keyboard("j");
  expect(document.activeElement.id).toBe("card-c");
  expect(tabs(CARDS)).toEqual([-1, -1, 0]);

  // A control that re-draws itself and resets its tabIndex is put back by the observer.
  container.querySelector("#card-a").tabIndex = 0;
  await waitFor(() => expect(tabs(CARDS)).toEqual([-1, -1, 0]));
});

it("roving tabindex across list rows", async () => {
  const keys = userEvent.setup();
  const start = [snapshot(board), select("r1/b"), setListSort({ by: "title", way: "ascending" })].reduce(
    reducer,
    initialState({ view: "list" }),
  );
  const { container } = render(
    <Live start={start}>
      {(state, dispatch) => (
        <>
          <div id="list-table">
            {state.tasks.map((task) => (
              <div key={task.uid} id={`row-${task.short}`} className="list-row" tabIndex={0} />
            ))}
          </div>
          <Keys state={state} dispatch={dispatch} tasks={state.tasks} now={0} />
        </>
      )}
    </Live>,
  );
  const tabs = () => [...container.querySelectorAll(".list-row")].map((element) => element.tabIndex);
  expect(tabs()).toEqual([-1, 0, -1]);
  // By title: b (Apple), c (Mango), a (Zebra). Focus b and j carries the stop to c.
  container.querySelector("#row-b").focus();
  await keys.keyboard("j");
  expect(document.activeElement.id).toBe("row-c");
  expect(tabs()).toEqual([-1, -1, 0]);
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

it("Esc in a field leaves the field only, and the selection stays", async () => {
  const start = [snapshot(board), select("r1/b")].reduce(reducer, initialState());
  const sent = [];
  const dispatch = (action) => sent.push(action);
  const user = userEvent.setup();
  render(
    <>
      <Keys state={start} dispatch={dispatch} tasks={start.tasks} now={0} />
      <input aria-label="Filter tasks" defaultValue="zeb" />
    </>,
  );

  const field = document.querySelector("input");
  field.focus();
  await user.keyboard("{Escape}");

  // The field kept its text and lost focus; nothing cleared the selection.
  expect(field.value).toBe("zeb");
  expect(document.activeElement).not.toBe(field);
  expect(sent).not.toContainEqual(select(null));
});
