// ReplyBox: reactive focus state (no impure document.activeElement reads during render) and
// eviction of stale refusal/draft entries when a task leaves the board.
import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";

import * as api from "../api.js";
import { initialState, reducer, removed, snapshot } from "../state/store.js";
import { ReplyBox, pruneReplies, useQuietReply } from "./ReplyBox.jsx";

vi.mock("../api.js", () => ({ post: vi.fn(), task: vi.fn(() => new Promise(() => {})), board: () => new Promise(() => {}) }));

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
  beforeEach(() => {
    api.post.mockReset();
    localStorage.clear();
  });
  afterEach(() => {
    cleanup();
    act(() => pruneReplies(new Set()));
    localStorage.clear();
    vi.restoreAllMocks();
  });

  it("sent confirmation clears draft", async () => {
    const uid = "r1/sent-1";
    const task = taskView(uid, true);
    const state = reducer(initialState(), snapshot({ version: 1, repos: [REPO], tasks: [task], epics: [], rules: RULES }));
    api.post.mockResolvedValue({ done: true });
    render(<Probe state={state} task={task} />);

    const area = screen.getByLabelText("Reply to the agent");
    fireEvent.change(area, { target: { value: "ship it" } });
    expect(localStorage.getItem(`av-reply:${uid}`)).toBe("ship it");

    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: "Send" }));
      await Promise.resolve();
    });

    expect(screen.getByText("Sent")).toBeTruthy();
    expect(area.value).toBe("");
    expect(localStorage.getItem(`av-reply:${uid}`)).toBeNull();
  });

  it("keeps the draft when the send is refused", async () => {
    const uid = "r1/refused-1";
    const task = taskView(uid, true);
    const state = reducer(initialState(), snapshot({ version: 1, repos: [REPO], tasks: [task], epics: [], rules: RULES }));
    api.post.mockResolvedValue({ done: false, said: "Session closed" });
    render(<Probe state={state} task={task} />);

    const area = screen.getByLabelText("Reply to the agent");
    fireEvent.change(area, { target: { value: "still mine" } });
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: "Send" }));
      await Promise.resolve();
    });

    expect(screen.getByRole("alert")).toHaveTextContent("Session closed");
    expect(area.value).toBe("still mine");
    expect(localStorage.getItem(`av-reply:${uid}`)).toBe("still mine");
  });

  it("keys a draft by uid, so one bead id in two repos shares none", () => {
    const first = taskView("r1/shared-1", true);
    const second = { ...taskView("r2/shared-1", true), repo: "r2" };
    const repos = [REPO, { ...REPO, key: "r2", name: "other" }];
    const state = reducer(
      initialState(),
      snapshot({ version: 1, repos, tasks: [first, second], epics: [], rules: RULES }),
    );

    const one = render(<Probe state={state} task={first} />);
    fireEvent.change(screen.getByLabelText("Reply to the agent"), { target: { value: "mine" } });
    one.unmount();

    render(<Probe state={state} task={second} />);
    expect(screen.getByLabelText("Reply to the agent").value).toBe("");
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

  it("keeps a draft for its task when the box is closed and opened again", () => {
    const uid = "r1/draft-1";
    const task = taskView(uid, true);
    const state = reducer(initialState(), snapshot({ version: 1, repos: [REPO], tasks: [task], epics: [], rules: RULES }));

    const first = render(<Probe state={state} task={task} />);
    fireEvent.change(screen.getByLabelText("Reply to the agent"), { target: { value: "finish the trim" } });
    first.unmount();

    render(<Probe state={state} task={task} />);
    expect(screen.getByLabelText("Reply to the agent").value).toBe("finish the trim");
    act(() => pruneReplies(new Set()));
  });

  it("sends nothing for an empty or blank reply", () => {
    const uid = "r1/empty-1";
    const task = taskView(uid, true);
    const state = reducer(initialState(), snapshot({ version: 1, repos: [REPO], tasks: [task], epics: [], rules: RULES }));
    render(<Probe state={state} task={task} />);

    fireEvent.click(screen.getByRole("button", { name: "Send" }));
    fireEvent.change(screen.getByLabelText("Reply to the agent"), { target: { value: "   " } });
    fireEvent.click(screen.getByRole("button", { name: "Send" }));

    expect(api.post).not.toHaveBeenCalled();
  });

  it("leaves an Enter an input method is composing to the method, and sends the one after it", async () => {
    const uid = "r1/ime-1";
    const task = taskView(uid, true);
    const state = reducer(initialState(), snapshot({ version: 1, repos: [REPO], tasks: [task], epics: [], rules: RULES }));
    api.post.mockResolvedValue({ done: true });
    render(<Probe state={state} task={task} />);
    const area = screen.getByLabelText("Reply to the agent");
    fireEvent.change(area, { target: { value: "送る" } });

    const composing = new KeyboardEvent("keydown", { key: "Enter", metaKey: true, bubbles: true, cancelable: true });
    Object.defineProperty(composing, "isComposing", { value: true });
    fireEvent(area, composing);
    fireEvent.keyDown(area, { key: "Enter", metaKey: true, keyCode: 229 });
    expect(api.post).not.toHaveBeenCalled();

    fireEvent.keyDown(area, { key: "Enter", metaKey: true });
    await act(async () => { await Promise.resolve(); });
    expect(api.post).toHaveBeenCalledTimes(1);
    expect(api.post.mock.calls[0][0]).toBe("/reply");
    act(() => pruneReplies(new Set()));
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
