// NewTaskDialog: shared draft/sending state via useSyncExternalStore across reopens, and
// bringIntoView scoped to .board-canvas so non-board views never observe document.body.
import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";

import * as api from "../api.js";
import { closeDialog, initialState, openDialog, reducer, select, snapshot } from "../state/store.js";
import { NewTaskDialog } from "./NewTaskDialog.jsx";

vi.mock("../api.js", () => ({ post: vi.fn() }));

const PLAN = {
  harnesses: [{ name: "claude", available: "" }],
  default: "claude",
  caps: { title: 200, details: 4000 },
};
const board = {
  version: 1,
  repos: [{ key: "r1", name: "dotfiles", error: "", findings: [] }],
  tasks: [],
  epics: [],
};

describe("NewTaskDialog", () => {
  beforeEach(() => {
    api.post.mockReset();
    api.post.mockImplementation(async (route) => {
      if (route === "/create-plan") return PLAN;
      return { done: true, bead: "dot-9" };
    });
  });

  afterEach(() => {
    cleanup();
    document.body.replaceChildren();
    vi.restoreAllMocks();
  });

  it("keeps typed draft and in-flight sending across close/reopen, then clears on success", async () => {
    let finishCreate;
    api.post.mockImplementation((route) => {
      if (route === "/create-plan") return Promise.resolve(PLAN);
      return new Promise((resolve) => (finishCreate = resolve));
    });
    const state = [snapshot(board), openDialog("new-task")].reduce(reducer, initialState());
    const dispatch = vi.fn();

    const first = render(<NewTaskDialog state={state} dispatch={dispatch} />);
    await act(async () => { await Promise.resolve(); });

    fireEvent.change(screen.getByLabelText("Title"), { target: { value: "Draft task" } });
    fireEvent.change(screen.getByLabelText("Details"), { target: { value: "Some details" } });
    fireEvent.click(screen.getByRole("button", { name: "Create" }));
    expect(screen.getByRole("button", { name: "Creating…" })).toBeTruthy();

    // Unmount and remount while create is still in flight: draft and sending state stay synced.
    first.unmount();
    render(<NewTaskDialog state={state} dispatch={dispatch} />);
    await act(async () => { await Promise.resolve(); });
    expect(screen.getByLabelText("Title").value).toBe("Draft task");
    expect(screen.getByLabelText("Details").value).toBe("Some details");
    expect(screen.getByRole("button", { name: "Creating…" })).toBeTruthy();

    await act(async () => finishCreate({ done: true, bead: "dot-9" }));
    expect(dispatch).toHaveBeenCalledWith(select("r1/dot-9"));
    expect(dispatch).toHaveBeenCalledWith(closeDialog());
  });

  it("creates nothing from an Enter an input method is composing, and the one after it creates once", async () => {
    const state = [snapshot(board), openDialog("new-task")].reduce(reducer, initialState());
    render(<NewTaskDialog state={state} dispatch={vi.fn()} />);
    await act(async () => { await Promise.resolve(); });
    const title = screen.getByLabelText("Title");
    fireEvent.change(title, { target: { value: "Draft task" } });

    const composing = new KeyboardEvent("keydown", { key: "Enter", bubbles: true, cancelable: true });
    Object.defineProperty(composing, "isComposing", { value: true });
    fireEvent(title, composing);
    fireEvent.keyDown(title, { key: "Enter", keyCode: 229 });
    await act(async () => { await Promise.resolve(); });
    expect(api.post.mock.calls.map(([route]) => route)).toEqual(["/create-plan"]);

    await act(async () => {
      fireEvent.keyDown(title, { key: "Enter" });
      await Promise.resolve();
    });
    expect(api.post.mock.calls.map(([route]) => route)).toEqual(["/create-plan", "/create"]);
  });

  it("creates nothing and says why when the title is empty", async () => {
    const state = [snapshot(board), openDialog("new-task")].reduce(reducer, initialState());
    render(<NewTaskDialog state={state} dispatch={vi.fn()} />);
    await act(async () => { await Promise.resolve(); });

    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: "Create" }));
      await Promise.resolve();
    });

    expect(api.post).toHaveBeenCalledTimes(1);  // the plan alone
    expect(api.post.mock.calls[0][0]).toBe("/create-plan");
    expect(screen.getByText("A new task needs a title.")).toBeTruthy();
  });

  it("does not observe document.body when no .board-canvas is mounted (e.g. List/Graph view)", async () => {
    const observe = vi.spyOn(MutationObserver.prototype, "observe");
    const state = [snapshot(board), openDialog("new-task")].reduce(reducer, initialState({ view: "list" }));
    render(<NewTaskDialog state={state} dispatch={vi.fn()} />);
    await act(async () => { await Promise.resolve(); });

    fireEvent.change(screen.getByLabelText("Title"), { target: { value: "List task" } });
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: "Create" }));
      await Promise.resolve();
    });

    for (const [target] of observe.mock.calls) {
      expect(target).not.toBe(document.body);
    }
  });

  it("observes .board-canvas, scrolls the arriving card into view, and disconnects immediately", async () => {
    const canvas = document.createElement("div");
    canvas.className = "board-canvas";
    document.body.append(canvas);

    const observe = vi.spyOn(MutationObserver.prototype, "observe");
    const disconnect = vi.spyOn(MutationObserver.prototype, "disconnect");
    const scrolled = [];
    vi.spyOn(Element.prototype, "scrollIntoView").mockImplementation(function () {
      scrolled.push(this.querySelector(".card-id")?.getAttribute("title"));
    });

    const state = [snapshot(board), openDialog("new-task")].reduce(reducer, initialState());
    render(<NewTaskDialog state={state} dispatch={vi.fn()} />);
    await act(async () => { await Promise.resolve(); });

    fireEvent.change(screen.getByLabelText("Title"), { target: { value: "Board task" } });
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: "Create" }));
      await Promise.resolve();
    });

    expect(observe).toHaveBeenCalledWith(canvas, { childList: true, subtree: true });

    // Card arrives inside .board-canvas.
    const card = document.createElement("div");
    card.className = "card";
    const id = document.createElement("code");
    id.className = "card-id";
    id.setAttribute("title", "dot-9");
    card.append(id);
    await act(async () => {
      canvas.append(card);
      await Promise.resolve();
    });

    expect(scrolled).toEqual(["dot-9"]);
    expect(disconnect).toHaveBeenCalled();
  });
});
