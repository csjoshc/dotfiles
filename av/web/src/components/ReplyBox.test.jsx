// ReplyBox: reactive focus state (no impure document.activeElement reads during render) and
// eviction of stale refusal/draft entries when a task leaves the board.
import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";

import * as api from "../api.js";
import { initialState, reducer, removed, snapshot } from "../state/store.js";
import { ReplyBox, pruneReplies, useQuietReply } from "./ReplyBox.jsx";

vi.mock("../api.js", () => ({ post: vi.fn() }));

const RULES = { columns: ["todo", "working", "needs_you", "in_review", "done"], done_days: 7, text_cap: 10_000 };
const REPO = { key: "r1", name: "dotfiles", error: "", findings: [] };
const taskView = (uid, offered = true) => ({
  uid,
  repo: "r1",
  id: uid.slice(3),
  short: uid.slice(3),
  title: `Task ${uid}`,
  column: offered ? "needs_you" : "done",
  state: offered ? "needs_you" : "done",
  label: offered ? "Needs you" : "Done",
  actions: offered ? [{ verb: "reply", label: "Reply" }] : [],
  request: null,
});

function Probe({ state, task }) {
  const quiet = useQuietReply(task);
  return (
    <div data-quiet={String(quiet)}>
      <ReplyBox state={state} task={task} />
    </div>
  );
}

describe("ReplyBox", () => {
  beforeEach(() => api.post.mockReset());
  afterEach(() => {
    cleanup();
    vi.restoreAllMocks();
  });

  it("tracks focus reactively so blurring collapses useQuietReply without reading document.activeElement", () => {
    const uid = "r1/focus-1";
    const openTask = taskView(uid, true);
    const closedTask = taskView(uid, false);
    const state = reducer(initialState(), snapshot({ version: 1, repos: [REPO], tasks: [openTask], epics: [], rules: RULES }));

    const { container, rerender } = render(<Probe state={state} task={openTask} />);
    const textarea = screen.getByLabelText("Reply to the agent");
    // Fire React focus without relying on document.activeElement matching during render.
    fireEvent.focus(textarea);

    // Task stops offering reply while focus is held: stays un-quiet and keeps the textarea mounted.
    rerender(<Probe state={state} task={closedTask} />);
    expect(container.firstChild.dataset.quiet).toBe("false");
    expect(screen.getByLabelText("Reply to the agent")).toBeTruthy();

    // Blur flips focus reactively: useQuietReply becomes true and ReplyBox collapses to one line.
    fireEvent.blur(textarea);
    expect(container.firstChild.dataset.quiet).toBe("true");
    expect(screen.queryByLabelText("Reply to the agent")).toBeNull();
  });

  it("evicts stale refusal entries when a task is removed from the board", async () => {
    const uid = "r1/evict-1";
    const task = taskView(uid, true);
    api.post.mockResolvedValueOnce({ done: false, said: "Session closed" });
    let state = reducer(initialState(), snapshot({ version: 1, repos: [REPO], tasks: [task], epics: [], rules: RULES }));

    const { rerender } = render(<Probe state={state} task={task} />);
    fireEvent.change(screen.getByLabelText("Reply to the agent"), { target: { value: "hello" } });
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: "Send" }));
      await Promise.resolve();
    });
    expect(screen.getByRole("alert")).toHaveTextContent("Session closed");

    // Task is removed from the board: pruning drops the stale refusal and draft.
    state = reducer(state, removed({ uid }));
    act(() => pruneReplies(state.index));

    // Re-rendering a task with the same uid starts fresh with no stale refusal.
    const fresh = taskView(uid, false);
    state = reducer(state, snapshot({ version: 2, repos: [REPO], tasks: [fresh], epics: [], rules: RULES }));
    rerender(<Probe state={state} task={fresh} />);
    expect(screen.queryByRole("alert")).toBeNull();
    expect(screen.queryByLabelText("Reply to the agent")).toBeNull();
  });
});
