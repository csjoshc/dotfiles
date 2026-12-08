// The List's no-match and empty states drawn alone over a store state: the totals it announces, the
// Clear and Widen presses it offers, and the empty board kept apart from a filter that matched nothing.
// The rows themselves draw only in a window a virtualised table can measure: ux_views_test.py.
import { render } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { initialState, reducer, setFilter, setQuery, snapshot } from "../state/store.js";
import { RULES as rules, view } from "../test-views.js";
import { ListView } from "./ListView.jsx";

const board = {
  version: 1,
  repos: [{ key: "r1", name: "dotfiles", error: "", findings: [] }],
  tasks: [view("r1/a"), view("r1/b")],
  epics: [],
  rules,
};

const draw = (actions, tasks = []) => {
  const state = actions.reduce(reducer, initialState());
  const dispatch = vi.fn();
  return { ...render(<ListView state={state} dispatch={dispatch} tasks={tasks} now={0} />), dispatch };
};

describe("ListView", () => {
  it("says 0 of N in a live region and offers Clear and Widen when two constraints are on", async () => {
    const { container, dispatch } = draw([snapshot(board), setFilter("state", "todo"), setQuery("none")]);
    expect(container.querySelector("#list-no-match")).not.toBeNull();
    expect(container.querySelector("#list-no-match-totals").textContent).toBe("0 of 2 tasks");
    expect(container.querySelector("#list-no-match-totals")).toHaveAttribute("aria-live", "polite");
    expect(container.querySelector("#list-widen")).not.toBeNull();

    await userEvent.setup().click(container.querySelector("#list-clear"));
    for (const field of ["state", "repo", "epic", "agent", "time"]) {
      expect(dispatch).toHaveBeenCalledWith(setFilter(field, ""));
    }
    expect(dispatch).toHaveBeenCalledWith(setQuery(""));
  });

  it("offers Widen past one constraint and drops the search first", async () => {
    let { container, dispatch, unmount } = draw([snapshot(board), setQuery("none")]);
    // A search alone is a constraint too: Widen drops it, as the board's does.
    await userEvent.setup().click(container.querySelector("#list-widen"));
    expect(dispatch).toHaveBeenCalledWith(setQuery(""));
    unmount();

    ({ container, dispatch } = draw([snapshot(board), setFilter("state", "todo"), setQuery("none")]));
    await userEvent.setup().click(container.querySelector("#list-widen"));
    expect(dispatch).toHaveBeenCalledWith(setQuery(""));
    expect(dispatch).not.toHaveBeenCalledWith(setFilter("state", ""));
  });

  it("keeps the empty board apart from a filter that matched nothing", () => {
    const { container } = draw([snapshot({ ...board, tasks: [] })]);
    expect(container.querySelector("#list-empty")).not.toBeNull();
    expect(container.querySelector("#list-no-match")).toBeNull();
  });
});
