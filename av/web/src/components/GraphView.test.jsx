// The Graph drawn alone over a store state: the done tasks it hides, the count on the task that
// needs them, its short ids, and the Show done switch, which says how many and asks the store to draw
// them. The List's rows draw only in a window a virtualised table can measure: ux_views_test.py.
import { render } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { initialState, reducer, setFilter, setGraphDone, setQuery, snapshot } from "../state/store.js";
import { RULES as rules, view as makeView } from "../test-views.js";
import { GraphView } from "./GraphView.jsx";

const view = (id, over = {}) => makeView(`r1/dotfiles-${id}`, { title: `Task ${id}`, ...over });
const tasks = [
  view("1", { column: "done", state: "done", label: "Done" }),
  view("2.1", { needs: ["r1/dotfiles-1"], layer: 1, state: "waiting", label: "Waiting on 3 +2" }),
];
const board = { version: 1, repos: [{ key: "r1", name: "dotfiles", error: "", findings: [] }], tasks, epics: [], rules };
const state = reducer(initialState(), snapshot(board));

describe("GraphView", () => {
  it("hides the done tasks, counts them on their dependent and on the switch", async () => {
    const dispatch = vi.fn();
    const { container, getByLabelText } = render(<GraphView state={state} dispatch={dispatch} tasks={state.tasks} />);
    expect([...container.querySelectorAll(".graph-node")].map((node) => node.id)).toEqual(["node-2-1"]);
    expect(container.querySelector("#node-2-1 .graph-folded").textContent).toBe("+1 done");
    expect(container.querySelector("#node-2-1 .graph-id").textContent).toBe("2.1");
    // The state line shows the server's label directly; the description names hidden prerequisites.
    expect(container.querySelector("#node-2-1 .graph-state").textContent).toBe("Waiting on 3 +2");
    expect(container.querySelector("#node-2-1 .graph-waits").textContent).toBe("1 done prerequisite hidden");
    await userEvent.setup().click(getByLabelText("Show done (1)"));
    expect(dispatch).toHaveBeenCalledWith(setGraphDone(true));
  });

  it("shortens the ids when the other repo's tasks are all done and hidden", () => {
    const two = [...tasks, view("9", { uid: "r2/dotfiles-9", repo: "r2", column: "done", state: "done", label: "Done" })];
    const repos = [...board.repos, { key: "r2", name: "other", error: "", findings: [] }];
    const both = reducer(initialState(), snapshot({ ...board, repos, tasks: two }));
    const { container } = render(<GraphView state={both} dispatch={vi.fn()} tasks={both.tasks} />);
    expect(container.querySelector("#node-2-1 .graph-id").textContent).toBe("2.1");
  });

  it("draws every task once the done ones are shown and lists blockers from waits in the description", () => {
    const shown = reducer(state, setGraphDone(true));
    const { container } = render(<GraphView state={shown} dispatch={vi.fn()} tasks={shown.tasks} />);
    expect(container.querySelectorAll(".graph-node")).toHaveLength(2);
    expect(container.querySelector(".graph-folded")).toBeNull();
    expect(container.querySelector("#node-2-1 .graph-state").textContent).toBe("Waiting on 3 +2");
    expect(container.querySelector("#node-2-1 .graph-waits").textContent).toBe("waits on dotfiles-1");
  });

  it("says 0 of N in a live region and offers Clear and Widen when two constraints are on", async () => {
    const filtered = [snapshot(board), setFilter("state", "todo"), setQuery("none")].reduce(reducer, initialState());
    const dispatch = vi.fn();
    const { container } = render(<GraphView state={filtered} dispatch={dispatch} tasks={[]} />);
    expect(container.querySelector("#graph-no-match")).not.toBeNull();
    expect(container.querySelector("#graph-no-match-totals").textContent).toBe("0 of 2 tasks");
    expect(container.querySelector("#graph-no-match-totals")).toHaveAttribute("aria-live", "polite");
    expect(container.querySelector("#graph-widen")).not.toBeNull();

    await userEvent.setup().click(container.querySelector("#graph-clear"));
    for (const field of ["state", "repo", "epic", "agent", "time"]) {
      expect(dispatch).toHaveBeenCalledWith(setFilter(field, ""));
    }
    expect(dispatch).toHaveBeenCalledWith(setQuery(""));
  });

  it("offers Widen past one constraint and drops the search first", async () => {
    // A search alone is a constraint too: Widen drops it, as the board's does.
    const one = render(<GraphView state={reducer(state, setQuery("none"))} dispatch={vi.fn()} tasks={[]} />);
    expect(one.container.querySelector("#graph-widen")).not.toBeNull();
    one.unmount();

    const dispatch = vi.fn();
    const two = [setFilter("state", "todo"), setQuery("none")].reduce(reducer, state);
    const { container } = render(<GraphView state={two} dispatch={dispatch} tasks={[]} />);
    await userEvent.setup().click(container.querySelector("#graph-widen"));
    expect(dispatch).toHaveBeenCalledWith(setQuery(""));
    expect(dispatch).not.toHaveBeenCalledWith(setFilter("state", ""));
  });

  it("keeps the empty board apart from a filter that matched nothing", () => {
    const empty = reducer(initialState(), snapshot({ ...board, tasks: [] }));
    const { container } = render(<GraphView state={empty} dispatch={vi.fn()} tasks={[]} />);
    expect(container.querySelector("#graph-empty")).not.toBeNull();
    expect(container.querySelector("#graph-no-match")).toBeNull();
  });
});
