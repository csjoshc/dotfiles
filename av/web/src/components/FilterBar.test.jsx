// The filter bar drawn alone: Clear only while something is filtered, the State facet as the
// board's five columns, and counts that agree with the board's column heads.
import { render, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { parseQuery } from "../state/query.js";
import { facets, filterTasks } from "../state/selectors.js";
import { initialState, reducer, setFilter, setGroup, setView, snapshot } from "../state/store.js";
import { FilterBar } from "./FilterBar.jsx";

const rules = { columns: ["todo", "working", "needs_you", "in_review", "done"], done_days: 7, text_cap: 10_000 };
const task = (uid, column, extra = {}) => ({ uid, title: `Task ${uid}`, column, request: null, ...extra });
const repo = (key) => ({ key, name: key, error: "", findings: [] });
const TASKS = [
  task("r1/e", "todo", { is_epic: true }),
  task("r1/a", "todo", { epic: "e" }),
  task("r1/b", "todo"),
  task("r1/c", "done", { epic: "e" }),
  task("r1/d", "in_review"),
];
const board = (repos = [repo("r1")]) => ({ version: 1, repos, tasks: TASKS, epics: [{ key: "e", title: "E", repos: ["r1"], uids: ["r1/e"] }], rules });

// The bar with the props App gives it.
const draw = (actions) => {
  const state = actions.reduce(reducer, initialState());
  const inputs = [state.tasks, state.epics, state.repos, state.filters, parseQuery(state.query), 0];
  const props = { state, dispatch: vi.fn(), tasks: filterTasks(...inputs), facets: facets(...inputs, rules), now: 0 };
  return render(<FilterBar {...props} />);
};
// The State facet's items, as its open menu lists them.
const states = async (container) => {
  await userEvent.setup().click(container.querySelector("#filter-state"));
  const items = () => [...document.querySelectorAll("#filter-state-menu .filter-option")];
  await waitFor(() => expect(items().length).toBeGreaterThan(0));
  return items().map((item) => [item.dataset.value, item.textContent]);
};

describe("FilterBar", () => {
  it("shows Clear only while something is filtered", () => {
    let { container, unmount } = draw([snapshot(board())]);
    expect(container.querySelector("#filter-clear")).toBeNull();
    unmount();
    // The one repo there is filters nothing.
    ({ container, unmount } = draw([snapshot(board()), setFilter("repo", "r1")]));
    expect(container.querySelector("#filter-clear")).toBeNull();
    unmount();
    ({ container, unmount } = draw([snapshot(board([repo("r1"), repo("r2")])), setFilter("repo", "r1")]));
    expect(container.querySelector("#filter-clear")).not.toBeNull();
    unmount();
    ({ container } = draw([snapshot(board()), setFilter("state", "todo")]));
    expect(container.querySelector("#filter-clear")).not.toBeNull();
  });

  it("lists the five columns by name, with the count each column head shows", async () => {
    // By epic, the epic's own bead heads its lane and is no card.
    let { container, unmount } = draw([snapshot(board()), setGroup("epic")]);
    expect(await states(container)).toEqual([
      ["", "Any"],
      ["todo", "To do (2)"],
      ["working", "Working (0)"],
      ["needs_you", "Needs you (0)"],
      ["in_review", "In review (1)"],
      ["done", "Done (1)"],
    ]);
    expect(container.querySelector("#filter-totals").textContent).toBe("4 of 4 tasks");
    unmount();
    // Ungrouped, and in the list, it is a card like any other.
    for (const actions of [[setGroup("none")], [setGroup("epic"), setView("list")]]) {
      ({ container, unmount } = draw([snapshot(board()), ...actions]));
      expect((await states(container))[1]).toEqual(["todo", "To do (3)"]);
      expect(container.querySelector("#filter-totals").textContent).toBe("5 of 5 tasks");
      unmount();
    }
    ({ container } = draw([snapshot(board()), setGroup("epic"), setFilter("state", "todo")]));
    expect(container.querySelector("#filter-totals").textContent).toBe("2 of 4 tasks");
  });
});
