// What a merge's answer comes to in the dialog's few lines, and Retry recovery on failed /cancel-plan and /pull reads.
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import * as api from "../api.js";
import { initialState, openDialog, reducer, snapshot } from "../state/store.js";
import { view } from "../test-views.js";
import { ConfirmDialog, mergedSummary } from "./ConfirmDialog.jsx";

vi.mock("../api.js", () => ({ base: "", post: vi.fn() }));

// The passkey window stands for the owner: each challenge it is handed is recorded and answered at
// once, so a Confirm reaches its merge post without a window no test can answer.
const tickets = vi.hoisted(() => []);
vi.mock("./passkey.js", () => ({
  CHROME_FLOOR: "Merging from the board needs Chrome.",
  canPasskey: () => true,
  usePasskey: () => ({
    phase: "idle",
    open: (ticket, heard) => {
      tickets.push(ticket);
      heard({ answer: {} });
      return "";
    },
  }),
}));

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

  it("reads the pull again when Retry follows a failed merge, and confirms with the fresh ticket", async () => {
    tickets.length = 0;
    const pullAnswer = (ticket, head) => ({
      repo: "north/app",
      base: "main",
      number: 12,
      title: "Fix thing",
      state: "open",
      mergeable: "MERGEABLE",
      head,
      checks: [],
      passkey: { ready: "", registered: true, ticket, register: "" },
    });
    const freshTicket = "B".repeat(43);
    api.post
      .mockResolvedValueOnce(pullAnswer(TICKET, "a".repeat(40)))
      .mockResolvedValueOnce({ done: false, said: "gh refused: the pull is not mergeable" })
      .mockResolvedValueOnce(pullAnswer(freshTicket, "b".repeat(40)))
      .mockResolvedValueOnce({ done: true, said: "Merged pull request #12." });

    open("merge");
    const user = userEvent.setup();
    await waitFor(() => expect(document.getElementById("confirm-merge-go")).not.toHaveAttribute("aria-disabled"), { timeout: 3000 });
    await user.click(document.getElementById("confirm-merge-go"));

    const retry = await screen.findByRole("button", { name: "Retry" });
    expect(document.getElementById("confirm-merge-said").textContent).toContain("gh refused");
    await user.click(retry);

    // Retry posts /pull again: the head and ticket shown are the fresh read's, not the spent one's.
    await waitFor(() => expect(document.getElementById("confirm-merge-head").textContent).toBe("b".repeat(40)), { timeout: 3000 });
    expect(api.post.mock.calls.map(([route]) => route)).toEqual(["/pull", "/merge", "/pull"]);

    await waitFor(() => expect(document.getElementById("confirm-merge-go")).not.toHaveAttribute("aria-disabled"), { timeout: 3000 });
    await user.click(document.getElementById("confirm-merge-go"));
    await waitFor(() => expect(api.post).toHaveBeenCalledTimes(4));
    expect(api.post.mock.calls.map(([route]) => route)).toEqual(["/pull", "/merge", "/pull", "/merge"]);
    expect(api.post.mock.calls[3][1]).toMatchObject({ number: 12, ticket: freshTicket });
    expect(tickets).toEqual([TICKET, freshTicket]);
  });

  it("keeps a failed Cancel confirmable in the dialog until a press lands", async () => {
    api.post
      .mockResolvedValueOnce({ agent: false, pull: null, worktree: "", kept: [], branch: "" })
      .mockResolvedValueOnce({ done: false, said: "bd is busy: nothing was cancelled." })
      .mockResolvedValueOnce({ done: true, said: "north-1 was cancelled." });

    open("cancel");
    const user = userEvent.setup();
    // The Confirm is held for its first moment, as in the browser: wait until it takes a press.
    await waitFor(() => expect(document.getElementById("confirm-cancel-go")).not.toHaveAttribute("aria-disabled"));
    await user.click(document.getElementById("confirm-cancel-go"));

    await waitFor(() => expect(document.getElementById("confirm-cancel-said").getAttribute("role")).toBe("alert"));
    expect(document.getElementById("confirm-cancel-said").textContent).toContain("bd is busy");
    // Still in the dialog, and Confirm is offered again: the failure posts nothing final.
    await waitFor(() => expect(document.getElementById("confirm-cancel-go")).not.toHaveAttribute("aria-disabled"));
    await user.click(document.getElementById("confirm-cancel-go"));

    await waitFor(() => expect(document.getElementById("confirm-cancel-go")).toBeNull());
    expect(document.getElementById("confirm-cancel-said").textContent).toContain("north-1 was cancelled.");
    expect(api.post).toHaveBeenCalledTimes(3);
  });

  it("guards Stop behind its confirm, and posts the stop only from there", async () => {
    api.post.mockResolvedValue({ done: true, said: "The agent on north-1 was stopped." });

    open("stop");
    expect(screen.getByRole("button", { name: "Keep working" })).not.toBeNull();
    await waitFor(() => expect(document.getElementById("confirm-stop-go")).not.toHaveAttribute("aria-disabled"));
    // Reading the dialog posted nothing: only its Confirm stops the agent.
    expect(api.post).not.toHaveBeenCalled();

    await userEvent.setup().click(document.getElementById("confirm-stop-go"));
    await waitFor(() => expect(api.post).toHaveBeenCalledWith("/act", { task: expect.objectContaining({ id: "north-1" }), verb: "stop" }));
    await waitFor(() => expect(document.getElementById("confirm-stop-said").textContent).toContain("was stopped"));
  });
});
