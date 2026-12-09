// The Board view drawn alone, over a store state and a dispatch spy: what a press inside it asks.
import { render } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { initialState, reducer, snapshot } from "../state/store.js";
import { RULES as rules, view } from "../test-views.js";
import { BoardView } from "./BoardView.jsx";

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
});
