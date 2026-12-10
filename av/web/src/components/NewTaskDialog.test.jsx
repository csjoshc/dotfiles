// NewTaskDialog: shared draft/sending state via useSyncExternalStore across reopens, and
// bringIntoView scoped to .board-canvas so non-board views never observe document.body.
import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";

import * as actions from "../actions.js";
import * as api from "../api.js";
import {
  closeDialog,
  initialState,
  openDialog,
  reducer,
  select,
  setFilter,
  setQuery,
  snapshot,
} from "../state/store.js";
import { NewTaskDialog } from "./NewTaskDialog.jsx";

vi.mock("../api.js", () => ({ post: vi.fn() }));
vi.mock("../actions.js", async (importOriginal) => {
  const actual = await importOriginal();
  return { ...actual, runAction: vi.fn() };
});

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

// Epic uids align with repos by index: the bead is the uid after the repo key.
const epicBoard = {
  version: 1,
  repos: [
    { key: "r1", name: "dotfiles", error: "", findings: [] },
    { key: "r2", name: "other", error: "", findings: [] },
  ],
  tasks: [],
  epics: [
    {
      key: "epic-one",
      title: "Epic One",
      repos: ["r1", "r2"],
      uids: ["r1/dot-1", "r2/oth-1"],
      done: 0,
      total: 2,
    },
    { key: "epic-two", title: "Epic Two", repos: ["r2"], uids: ["r2/oth-2"], done: 0, total: 1 },
    {
      key: "epic-three",
      title: "Epic Three",
      repos: ["r1"],
      uids: ["r1/dot-3"],
      done: 0,
      total: 1,
    },
  ],
};

const dialogState = (payload, extra = []) =>
  [snapshot(payload), openDialog("new-task"), ...extra].reduce(reducer, initialState());
const createBody = () => api.post.mock.calls.find(([route]) => route === "/create")?.[1];
const flush = async () => {
  await act(async () => {
    await Promise.resolve();
    await Promise.resolve();
    await Promise.resolve();
  });
};

describe("NewTaskDialog", () => {
  beforeEach(() => {
    api.post.mockReset();
    api.post.mockImplementation(async (route) => {
      if (route === "/create-plan") return PLAN;
      return { done: true, bead: "dot-9" };
    });
    actions.runAction.mockReset();
    actions.runAction.mockResolvedValue({ done: true });
  });

  afterEach(async () => {
    // The landed message is held state: press Done when one shows, or it leaks into the next test.
    const done = screen.queryByRole("button", { name: "Done" });
    if (done) {
      fireEvent.click(done);
      await flush();
    }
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
    expect(dispatch).not.toHaveBeenCalledWith(closeDialog());
    // The remounted dialog shows the landed message for the create that finished across the
    // reopen, and the shared draft is cleared behind it.
    expect(screen.getByText(/Created dot-9 in/)).toBeTruthy();
    expect(screen.queryByLabelText("Title")).toBeNull();
  });

  it("takes focus itself when it lands, where Create stood", async () => {
    const state = dialogState(board);
    render(<NewTaskDialog state={state} dispatch={vi.fn()} />);
    await flush();

    fireEvent.change(screen.getByLabelText("Title"), { target: { value: "Plain task" } });
    fireEvent.click(screen.getByRole("button", { name: "Create" }));
    await flush();

    // Create unmounted for the landed line: Done holds the focus, not the page body.
    expect(document.activeElement).toBe(document.getElementById("new-task-done"));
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

  it("offers only the picked repo's epics as parents and posts the picked bead", async () => {
    render(<NewTaskDialog state={dialogState(epicBoard)} dispatch={vi.fn()} />);
    await flush();

    const parent = screen.getByLabelText("Epic / parent");
    const options = [...parent.querySelectorAll("option")].map((option) => [
      option.value,
      option.textContent,
    ]);
    expect(options).toEqual([
      ["", "No epic"],
      ["dot-1", "Epic One"],
      ["dot-3", "Epic Three"],
    ]);

    fireEvent.change(parent, { target: { value: "dot-1" } });
    fireEvent.change(screen.getByLabelText("Title"), { target: { value: "Child task" } });
    fireEvent.click(screen.getByRole("button", { name: "Create" }));
    await flush();

    expect(createBody()).toEqual(
      expect.objectContaining({ repo: "r1", title: "Child task", parent: "dot-1" }),
    );
  });

  it("resets a parent the new repo cannot offer when the repo changes", async () => {
    render(<NewTaskDialog state={dialogState(epicBoard)} dispatch={vi.fn()} />);
    await flush();

    fireEvent.change(screen.getByLabelText("Epic / parent"), { target: { value: "dot-1" } });
    fireEvent.change(screen.getByLabelText("Repo"), { target: { value: "r2" } });
    await flush();

    const parent = screen.getByLabelText("Epic / parent");
    expect(parent.value).toBe("");
    expect([...parent.querySelectorAll("option")].map((option) => option.value)).toEqual([
      "",
      "oth-1",
      "oth-2",
    ]);

    fireEvent.change(screen.getByLabelText("Title"), { target: { value: "Other task" } });
    fireEvent.click(screen.getByRole("button", { name: "Create" }));
    await flush();
    expect(createBody()).toEqual(expect.objectContaining({ repo: "r2", parent: "" }));
  });

  it("preselects the seed repo and parent, and posts them", async () => {
    const seeded = {
      ...dialogState(epicBoard),
      dialog: { name: "new-task", uid: null, seed: { repo: "r2", parent: "oth-2" } },
    };
    render(<NewTaskDialog state={seeded} dispatch={vi.fn()} />);
    await flush();

    expect(screen.getByLabelText("Repo").value).toBe("r2");
    expect(screen.getByLabelText("Epic / parent").value).toBe("oth-2");

    fireEvent.change(screen.getByLabelText("Title"), { target: { value: "Seeded task" } });
    fireEvent.click(screen.getByRole("button", { name: "Create" }));
    await flush();
    expect(createBody()).toEqual(expect.objectContaining({ repo: "r2", parent: "oth-2" }));
  });

  it("starts the new task through runAction when asked and says so when landed", async () => {
    const dispatch = vi.fn();
    render(<NewTaskDialog state={dialogState(board)} dispatch={dispatch} />);
    await flush();

    fireEvent.click(screen.getByLabelText("Start it when created"));
    fireEvent.change(screen.getByLabelText("Title"), { target: { value: "Started task" } });
    fireEvent.click(screen.getByRole("button", { name: "Create" }));
    await flush();

    expect(actions.runAction).toHaveBeenCalledTimes(1);
    expect(actions.runAction).toHaveBeenCalledWith(
      { uid: "r1/dot-9", repo: "r1", id: "dot-9" },
      "start",
      { harness: "claude", inline: true },
    );
    const landed = document.getElementById("new-task-landed");
    expect(landed?.getAttribute("role")).toBe("status");
    expect(landed?.textContent).toContain("Created dot-9 in dotfiles. Started with claude.");
    expect(dispatch).not.toHaveBeenCalledWith(closeDialog());
  });

  it("lands with the refusal when the start it asked for is refused", async () => {
    actions.runAction.mockResolvedValue({ done: false, said: "Needs a passkey first" });
    const dispatch = vi.fn();
    render(<NewTaskDialog state={dialogState(board)} dispatch={dispatch} />);
    await flush();

    fireEvent.click(screen.getByLabelText("Start it when created"));
    fireEvent.change(screen.getByLabelText("Title"), { target: { value: "Refused start" } });
    fireEvent.click(screen.getByRole("button", { name: "Create" }));
    await flush();

    expect(document.getElementById("new-task-landed")?.textContent).toContain(
      "Created dot-9 in dotfiles. Not started: Needs a passkey first",
    );
    expect(dispatch).not.toHaveBeenCalledWith(closeDialog());
  });

  it("says when a repo filter hides the new task and clears every filter on request", async () => {
    const state = dialogState(epicBoard, [setFilter("repo", "r2"), setQuery("alpha")]);
    const dispatch = vi.fn();
    render(<NewTaskDialog state={state} dispatch={dispatch} />);
    await flush();

    fireEvent.change(screen.getByLabelText("Repo"), { target: { value: "r1" } });
    fireEvent.change(screen.getByLabelText("Title"), { target: { value: "Alpha task" } });
    fireEvent.click(screen.getByRole("button", { name: "Create" }));
    await flush();

    expect(document.getElementById("new-task-landed")?.textContent).toContain(
      "It is hidden by the current filter.",
    );
    fireEvent.click(document.getElementById("new-task-clear-filters"));
    for (const field of Object.keys(state.filters)) {
      expect(dispatch).toHaveBeenCalledWith(setFilter(field, ""));
    }
    expect(dispatch).toHaveBeenCalledWith(setQuery(""));
  });

  it("says when the search hides the new task", async () => {
    const state = dialogState(board, [setQuery("missingterm")]);
    render(<NewTaskDialog state={state} dispatch={vi.fn()} />);
    await flush();

    fireEvent.change(screen.getByLabelText("Title"), { target: { value: "Alpha task" } });
    fireEvent.change(screen.getByLabelText("Details"), { target: { value: "some details" } });
    fireEvent.click(screen.getByRole("button", { name: "Create" }));
    await flush();

    expect(document.getElementById("new-task-landed")?.textContent).toContain(
      "It is hidden by the current filter.",
    );
  });

  it("says when an epic filter hides the new task", async () => {
    const state = dialogState(epicBoard, [setFilter("epic", "epic-three")]);
    render(<NewTaskDialog state={state} dispatch={vi.fn()} />);
    await flush();

    fireEvent.change(screen.getByLabelText("Title"), { target: { value: "Loose task" } });
    fireEvent.click(screen.getByRole("button", { name: "Create" }));
    await flush();

    expect(document.getElementById("new-task-landed")?.textContent).toContain(
      "It is hidden by the current filter.",
    );
  });

  it("lands a plain create naming the bead and repo, and Done closes", async () => {
    const dispatch = vi.fn();
    render(<NewTaskDialog state={dialogState(board)} dispatch={dispatch} />);
    await flush();

    fireEvent.change(screen.getByLabelText("Title"), { target: { value: "Plain task" } });
    fireEvent.click(screen.getByRole("button", { name: "Create" }));
    await flush();

    expect(actions.runAction).not.toHaveBeenCalled();
    expect(document.getElementById("new-task-landed")?.textContent).toContain(
      "Created dot-9 in dotfiles.",
    );
    expect(screen.queryByText(/Started with/)).toBeNull();
    fireEvent.click(document.getElementById("new-task-done"));
    expect(dispatch).toHaveBeenCalledWith(closeDialog());
  });

  it("says when the state filter hides the new task, as the board would", async () => {
    // A fresh task stands in To do with no request, so a Needs-you state filter holds it out.
    const state = dialogState(board, [setFilter("state", "needs_you")]);
    render(<NewTaskDialog state={state} dispatch={vi.fn()} />);
    await flush();

    fireEvent.change(screen.getByLabelText("Title"), { target: { value: "Plain task" } });
    fireEvent.click(screen.getByRole("button", { name: "Create" }));
    await flush();

    expect(document.getElementById("new-task-landed")?.textContent).toContain(
      "It is hidden by the current filter.",
    );
  });

  it("does not say hidden when the epic filter is the no-epic lane and the task is loose", async () => {
    const state = dialogState(board, [setFilter("epic", "none")]);
    render(<NewTaskDialog state={state} dispatch={vi.fn()} />);
    await flush();

    fireEvent.change(screen.getByLabelText("Title"), { target: { value: "Loose task" } });
    fireEvent.click(screen.getByRole("button", { name: "Create" }));
    await flush();

    expect(document.getElementById("new-task-landed")?.textContent).not.toContain(
      "hidden by the current filter",
    );
  });

  it("reads a field-qualified search term as the board does, not as a bare word", async () => {
    // `repo:dotfiles` matches the new task by its repo's name: not hidden.
    const state = dialogState(board, [setQuery("repo:dotfiles")]);
    render(<NewTaskDialog state={state} dispatch={vi.fn()} />);
    await flush();

    fireEvent.change(screen.getByLabelText("Title"), { target: { value: "Plain task" } });
    fireEvent.click(screen.getByRole("button", { name: "Create" }));
    await flush();

    expect(document.getElementById("new-task-landed")?.textContent).not.toContain(
      "hidden by the current filter",
    );
  });
});
