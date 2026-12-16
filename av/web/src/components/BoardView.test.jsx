// The Board view drawn alone, over a store state and a dispatch spy: what a press inside it asks.
import { render, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import * as api from "../api.js";
import { initialState, reducer, snapshot, toggleBulk } from "../state/store.js";
import { RULES as rules, view } from "../test-views.js";
import { BoardView } from "./BoardView.jsx";

vi.mock("../api.js", () => ({ post: vi.fn(() => ({ done: true, said: "The agent was stopped." })) }));

const board = { version: 1, repos: [{ key: "r1", name: "dotfiles", error: "", findings: [] }], tasks: [view("r1/a")], epics: [], rules };

describe("BoardView", () => {
  it("draws an add button on the flat board, with no inline field, that opens the seeded dialog", async () => {
    const state = [snapshot(board)].reduce(reducer, initialState());
    const dispatch = vi.fn();
    const { getByRole, queryByRole } = render(<BoardView state={state} dispatch={dispatch} tasks={state.tasks} now={0} />);
    const user = userEvent.setup();

    expect(document.querySelector(".quick-add")).toBeNull();
    expect(queryByRole("textbox")).toBeNull();
    const button = getByRole("button", { name: "+ Add task" });
    expect(button.id).toBe("col-todo-add");

    await user.click(button);

    expect(dispatch).toHaveBeenCalledWith({
      type: "openDialog",
      name: "new-task",
      uid: null,
      seed: { repo: "r1", parent: "" },
    });
  });

  it("guards a bulk Stop behind its inline confirm, like a bulk Cancel", async () => {
    const loaded = [snapshot(board)].reduce(reducer, initialState());
    const state = reducer(loaded, toggleBulk(loaded.tasks[0].uid));
    render(<BoardView state={state} dispatch={vi.fn()} tasks={state.tasks} now={0} />);
    const user = userEvent.setup();

    await user.click(document.getElementById("bulk-stop"));
    expect(api.post).not.toHaveBeenCalled();
    await user.click(document.getElementById("bulk-stop-confirm"));

    await waitFor(() => expect(api.post).toHaveBeenCalledTimes(1));
    expect(api.post).toHaveBeenCalledWith("/act", { task: loaded.tasks[0], verb: "stop" }, undefined);
    await waitFor(() => expect(document.getElementById("bulk-answers")?.textContent).toContain("done"));
  });
});
