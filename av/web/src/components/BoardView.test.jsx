// The Board view drawn alone, over a store state and a dispatch spy: what a press inside it asks.
import { render } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { initialState, reducer, select, snapshot } from "../state/store.js";
import { BoardView } from "./BoardView.jsx";

const view = (uid) => ({ uid, title: `Task ${uid}`, column: "todo", request: null });
const rules = { columns: ["todo", "working", "needs_you", "in_review", "done"], done_days: 7, text_cap: 10_000 };
const board = { version: 1, repos: [{ key: "r1", name: "dotfiles", error: "", findings: [] }], tasks: [view("r1/a")], epics: [], rules };

describe("BoardView", () => {
  it("leaves Esc to the page's keys, which know a field, a dialog and the drawer", async () => {
    const state = [snapshot(board), select("r1/a")].reduce(reducer, initialState());
    const dispatch = vi.fn();
    const { getByRole } = render(<BoardView state={state} dispatch={dispatch} tasks={state.tasks} now={0} />);
    const user = userEvent.setup();

    // Esc in the quick-add only leaves the field (keys.js): the selection stays.
    await user.click(getByRole("textbox", { name: "Add a task to dotfiles" }));
    await user.keyboard("{Escape}");

    expect(dispatch).not.toHaveBeenCalledWith(select(null));
  });
});
