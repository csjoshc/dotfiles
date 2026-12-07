// What a merge's answer comes to in the dialog's few lines, and Retry recovery on failed /cancel-plan and /pull reads.
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import * as api from "../api.js";
import { initialState, openDialog, reducer, snapshot } from "../state/store.js";
import { view } from "../test-views.js";
import { ConfirmDialog, mergedSummary } from "./ConfirmDialog.jsx";

vi.mock("../api.js", () => ({ base: "", post: vi.fn() }));

const pull = { repo: "csjoshc/dotfiles", number: 7, base: "main" };
const TICKET = "A".repeat(43);

describe("mergedSummary", () => {
  it("warns of a worktree nothing was removed of, and says no removal", () => {
    // runs.teardown's answer when it stops before it removes anything.
    const said = "Merged pull request #7. Its agent was stopped. Nothing was removed: /w is, or is reached through, a symbolic link. The branch task/x was deleted on origin.";

    expect(mergedSummary(pull, said)).toEqual([
      { line: "Pull request csjoshc/dotfiles #7 merged into main.", warns: false },
      { line: "Nothing was removed: /w is, or is reached through, a symbolic link.", warns: true },
    ]);
  });

  it("warns of a branch nothing was deleted of on origin", () => {
    const said = "Merged pull request #7. Its agent was stopped. The worktree at /w was removed and its branch task/x deleted. Nothing was deleted on origin: the branch task/x is gone.";

    expect(mergedSummary(pull, said)).toEqual([
      { line: "Pull request csjoshc/dotfiles #7 merged into main.", warns: false },
      { line: "Nothing was deleted on origin: the branch task/x is gone.", warns: true },
    ]);
  });
});

describe("ConfirmDialog retry", () => {
  beforeEach(() => api.post.mockReset());

  const open = (name) => {
    const task = view("r1/north-1", {
      title: "Task 1",
      column: "in_review",
      state: "in_review",
      label: "In review",
      actions: [{ verb: "merge", label: "Merge", primary: true, disabled: "", tip: "Merges PR" }],
    });
    const board = { version: 1, repos: [{ key: "r1", name: "north", error: "", findings: [] }], tasks: [task], epics: [] };
    const state = [snapshot(board), openDialog(name, task.uid)].reduce(reducer, initialState());
    return render(<ConfirmDialog state={state} dispatch={vi.fn()} />);
  };

  it("offers Retry when /cancel-plan fails and recovers when Retry succeeds", async () => {
    api.post
      .mockResolvedValueOnce({ done: false, said: "tracker busy" })
      .mockResolvedValueOnce({ agent: false, pull: null, worktree: "", kept: [], branch: "" });

    open("cancel");
    const retry = await screen.findByRole("button", { name: "Retry" });
    expect(document.getElementById("confirm-cancel-said").textContent).toContain("tracker busy");
    expect(document.getElementById("confirm-cancel-go")).toBeNull();

    await userEvent.setup().click(retry);
    await waitFor(() => expect(document.getElementById("confirm-cancel-go")).not.toBeNull());
    expect(screen.queryByRole("button", { name: "Retry" })).toBeNull();
    expect(api.post).toHaveBeenCalledTimes(2);
  });

  it("offers Retry when /pull fails and recovers when Retry succeeds", async () => {
    api.post
      .mockResolvedValueOnce({ done: false, said: "gh timed out" })
      .mockResolvedValueOnce({
        repo: "north/app",
        base: "main",
        number: 12,
        title: "Fix thing",
        state: "open",
        passkey: { ready: "", registered: true, ticket: TICKET, register: "" },
      });

    open("merge");
    const retry = await screen.findByRole("button", { name: "Retry" });
    expect(document.getElementById("confirm-merge-said").textContent).toContain("gh timed out");
    expect(document.getElementById("confirm-merge-go")).toBeNull();

    await userEvent.setup().click(retry);
    await waitFor(() => expect(document.getElementById("confirm-merge-go")).not.toBeNull());
    expect(screen.queryByRole("button", { name: "Retry" })).toBeNull();
    expect(api.post).toHaveBeenCalledTimes(2);
  });
});
