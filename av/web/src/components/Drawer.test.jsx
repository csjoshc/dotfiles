// The drawer drawn alone over a store state: which parts lead, what a related task's line says, and
// how the head's Copy reads. task.json is never fetched: the test hands the detail to the store.
import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import * as api from "../api.js";
import { severalRepos, shortId } from "../state/names.js";
import { detail, initialState, openDrawer, reducer, snapshot } from "../state/store.js";
import { RULES as rules, view as makeView } from "../test-views.js";
import { bindActions } from "../actions.js";
import { Drawer } from "./Drawer.jsx";
import { Toasts } from "./Toasts.jsx";
import { Merge } from "./MergeDialog.jsx";

vi.mock("../api.js", () => ({ task: vi.fn(() => new Promise(() => {})), board: () => new Promise(() => {}), post: vi.fn() }));

const repo = (key) => ({ key, name: key, error: "", findings: [] });
const view = (n, extra = {}) => makeView(`r1/north-${n}`, { short: String(n), title: `Task number ${n}`, ...extra });
const empty = (task) => ({ id: task.id, description_html: "", notes_html: "", fields: {}, activity: [], history: [] });

function drawn(tasks, open, json, repos = [repo("r1")]) {
  const board = { version: 1, repos, tasks, epics: [], rules };
  const steps = [snapshot(board), openDrawer(open.uid)];
  if (json) steps.push(detail(open.uid, json));
  const state = steps.reduce(reducer, initialState());
  return render(<Drawer state={state} dispatch={vi.fn()} tasks={state.tasks} now={0} />);
}

describe("Drawer", () => {
  afterEach(() => {
    vi.useRealTimers();
    vi.clearAllMocks();
  });

  it("folds every empty part into one quiet line after the parts that say something", () => {
    const task = view(1);
    const { container } = drawn([task], task, empty(task));
    const line = container.querySelector(".drawer-empties");
    expect(line.textContent).toBe("No description · No activity yet · Ready: this task offers no reply. · No history yet");
    // The empty parts keep their places, by id, for the address and the keys; none has a heading.
    for (const part of ["description", "activity", "reply", "history"]) {
      expect(line.querySelector(`#drawer-1-${part}`)).not.toBeNull();
    }
    expect([...container.querySelectorAll(".drawer-name")].map((h) => h.textContent)).toEqual(["Fields"]);
    expect(container.querySelector("#drawer-1-fields").compareDocumentPosition(line) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  });

  it("gives a part with content its own heading, ahead of the empty ones", () => {
    const task = view(1);
    const json = { ...empty(task), description_html: "<p>What it is.</p>", history: [{ at: "2026-11-20T10:00:00Z", field: "status", from: "open", to: "closed" }] };
    const { container } = drawn([task], task, json);
    expect([...container.querySelectorAll(".drawer-name")].map((h) => h.textContent)).toEqual(["Description", "Fields", "History"]);
    expect(container.querySelector(".drawer-empties").textContent).toBe("No activity yet · Ready: this task offers no reply.");
  });

  it("keeps each part whole while its detail loads", () => {
    const task = view(1);
    const { container } = drawn([task], task, null);
    expect(container.querySelector("#drawer-1-description").textContent).toContain("Loading the description");
    expect(container.querySelector(".drawer-empties")).toBeNull();
  });

  it("names a handed task's delivery channel and held count on its hand-off chip", () => {
    const task = view(1, {
      state: "stopped",
      column: "working",
      handoff: { at: "", age: 300, aged: false, channel: "the codex queue", held: 2 },
    });
    const { container } = drawn([task], task, empty(task));
    expect(container.querySelector("#drawer-1-handoff").textContent).toContain("Replies by the codex queue: 2 held");
  });

  it("shows 0 held for a handed task with nothing waiting", () => {
    const task = view(1, {
      state: "stopped",
      column: "working",
      handoff: { at: "", age: 300, aged: false, channel: "the codex queue", held: 0 },
    });
    const { container } = drawn([task], task, empty(task));
    expect(container.querySelector("#drawer-1-handoff").textContent).toContain("Replies by the codex queue: 0 held");
  });

  it("hides the held suffix when the count was never filled", () => {
    const task = view(1, {
      state: "stopped",
      column: "working",
      handoff: { at: "", age: 300, aged: false, channel: "the codex queue" },
    });
    const { container } = drawn([task], task, empty(task));
    const chip = container.querySelector("#drawer-1-handoff").textContent;
    expect(chip).toContain("Handed to a terminal");
    expect(chip).not.toContain("Replies by");
    expect(chip).not.toContain("held");
  });

  it("names each prerequisite and dependent by short id, title and state, one a line", () => {
    const done = view(2, { column: "done", state: "done", label: "Done" });
    const after = view(3, { state: "waiting", label: "Waiting on north-1" });
    const task = view(1, { needs: [done.uid], dependents: [after.uid] });
    const { container } = drawn([task, done, after], task, empty(task));
    const lines = (name) =>
      [...container.querySelectorAll("#drawer-1-fields dt")]
        .find((dt) => dt.textContent === name)
        .nextElementSibling.querySelectorAll(".drawer-rel");
    const [need] = lines("Needs");
    expect(need.querySelector(".drawer-rel-id").textContent).toBe("2");
    expect(need.querySelector(".drawer-rel-title").textContent).toBe("Task number 2");
    expect(need.querySelector(".drawer-rel-state").textContent).toBe("Done");
    expect(need.querySelector(".drawer-link").dataset.uid).toBe(done.uid);
    const [block] = lines("Blocks");
    expect(block.textContent).toBe("3Task number 3Waiting on north-1");
  });

  it("shows a copyable take command for every state", () => {
    const task = view(1, { state: "done", column: "done", label: "Done" });
    const { container } = drawn([task], task, empty(task));
    const row = [...container.querySelectorAll("#drawer-1-fields dt")].find((dt) => dt.textContent === "Take");
    expect(row.nextElementSibling.textContent).toContain("av tb take north-1");
    expect(row.nextElementSibling.querySelector("button").getAttribute("aria-label")).toBe("Copy command: av tb take north-1");
  });

  it("reads task.json once for a burst of live events and at once on a switch", async () => {
    vi.useFakeTimers();
    const boardOf = (tasks) => ({ version: 1, repos: [repo("r1")], tasks, epics: [], rules });
    const draw = (tasks, open) => {
      const state = [snapshot(boardOf(tasks)), openDrawer(open.uid)].reduce(reducer, initialState());
      return <Drawer state={state} dispatch={vi.fn()} tasks={state.tasks} now={0} />;
    };
    const first = view(1);
    const second = view(2);
    api.task.mockClear();

    const { rerender } = render(draw([first, second], first));
    expect(api.task).toHaveBeenCalledTimes(1);
    // Two events for the open task inside the quiet window land as one read.
    rerender(draw([view(1, { title: "First title" }), second], first));
    rerender(draw([view(1, { title: "Second title" }), second], first));
    await act(() => vi.advanceTimersByTime(200));
    expect(api.task).toHaveBeenCalledTimes(2);
    await act(() => vi.advanceTimersByTime(1000));
    expect(api.task).toHaveBeenCalledTimes(2);

    // A task switched to reads at once, not after the window.
    rerender(draw([view(1, { title: "Second title" }), second], second));
    expect(api.task).toHaveBeenCalledTimes(3);
  });

  it("puts Reply outside the scrolling parts as the drawer's footer, printing the send chord", () => {
    const task = view(1, {
      request: { id: 1001, wants: "Run a command", shown: "rm -rf build", asked_at: "2026-12-05T13:00:00Z" },
      actions: [
        { verb: "reply", label: "Reply" },
        { verb: "allow", label: "Allow" },
        { verb: "deny", label: "Deny" },
      ],
    });
    const { container } = drawn([task], task, empty(task));
    const aside = container.querySelector(".drawer");
    const scroll = container.querySelector(".drawer-scroll");
    const reply = container.querySelector("#drawer-1-reply");
    expect(scroll.contains(reply)).toBe(false);
    expect(aside.lastElementChild).toBe(reply);
    expect(reply.classList.contains("drawer-reply-footer")).toBe(true);
    expect(reply.textContent).toContain("Cmd/Ctrl + Enter");
  });
  it("saves edited fields through the task write service", async () => {
    const task = view(1);
    const json = {
      ...empty(task),
      title: "The old title",
      fields: { description: "The old details", epic: "", priority: 2, harness: "" },
    };
    api.post.mockResolvedValue({ ok: true, said: "Changed north-1: title, details." });
    const { container } = drawn([task], task, json);
    fireEvent.change(container.querySelector("#drawer-1-edit-title"), { target: { value: "The new title" } });
    fireEvent.change(container.querySelector("#drawer-1-edit-details"), { target: { value: "The new details" } });
    fireEvent.click(container.querySelector("#drawer-1-edit-save"));
    await waitFor(() => expect(container.querySelector("#drawer-1-edit-said").textContent).toBe("Saved."));
    expect(api.post).toHaveBeenCalledWith(
      "/task",
      expect.objectContaining({
        task,
        verb: "edit",
        title: "The new title",
        details: "The new details",
        epic: "",
        priority: "2",
        harness: "",
      }),
    );
  });

  it("shows bd's refusal when a dependency is refused", async () => {
    const task = view(1);
    api.post.mockResolvedValue({ done: false, said: "Error: dependency cycle: north-1 cannot wait on north-2" });
    const { container } = drawn([task], task, empty(task));
    fireEvent.change(container.querySelector("#drawer-1-dep-other"), { target: { value: "north-2" } });
    fireEvent.click(container.querySelector("#drawer-1-dep-add"));
    await waitFor(() => expect(container.querySelector("#drawer-1-deps-said").textContent).toContain("dependency cycle"));
    expect(container.querySelector("#drawer-1-deps-said").getAttribute("role")).toBe("alert");
  });

  it("launches the attach link Open answers with, beside Copy attach command", async () => {
    const task = view(1, {
      state: "working",
      column: "working",
      label: "Working",
      actions: [
        { verb: "reply", label: "Reply", primary: true, disabled: "", tip: "Sends your text." },
        { verb: "open", label: "Open", primary: false, disabled: "", tip: "Opens a terminal on this conversation." },
        { verb: "terminal", label: "Copy attach command", primary: false, disabled: "", tip: "Copies the attach command." },
      ],
    });
    const link = "av-attach://open?v=1&machine=0123456789abcdef0123456789abcdef&host=mac.tail1.ts.net&user=josh&cwd=/tmp/wt&harness=codex&session=abc123";
    const opened = vi.fn(() => ({}));
    window.open = opened;
    api.post.mockResolvedValueOnce({ done: false, said: "its agent is still held" });
    const { container } = drawn([task], task, empty(task));
    expect(container.querySelector("#drawer-1-action-open")?.textContent).toContain("Open");
    expect(container.querySelector("#drawer-1-action-terminal")?.textContent).toContain("Copy attach command");

    // A refusal launches nothing: no link left the server, so no terminal opens on a held session.
    fireEvent.click(container.querySelector("#drawer-1-action-open"));
    await waitFor(() => expect(api.post).toHaveBeenCalledWith("/act", expect.objectContaining({ verb: "open" })));
    expect(opened).not.toHaveBeenCalled();

    api.post.mockResolvedValueOnce({ done: true, said: link });
    fireEvent.click(container.querySelector("#drawer-1-action-open"));
    await waitFor(() => expect(opened).toHaveBeenCalledWith(link, "_blank", "noopener"));
  });

  it("names the Copy attach fallback when the browser blocks the Open launch", async () => {
    const task = view(1, {
      state: "working",
      column: "working",
      label: "Working",
      actions: [
        { verb: "reply", label: "Reply", primary: true, disabled: "", tip: "Sends your text." },
        { verb: "open", label: "Open", primary: false, disabled: "", tip: "Opens a terminal on this conversation." },
        { verb: "terminal", label: "Copy attach command", primary: false, disabled: "", tip: "Copies the attach command." },
      ],
    });
    const link = "av-attach://open?v=1&machine=0123456789abcdef0123456789abcdef&host=mac.tail1.ts.net&user=josh&cwd=/tmp/wt&harness=codex&session=abc123";
    // The hand-off lands server-side, then the browser refuses the window: no window came back.
    const opened = vi.fn(() => null);
    window.open = opened;
    const sent = [];
    bindActions((action) => sent.push(action));
    api.post.mockResolvedValue({ done: true, said: link });
    const { container } = drawn([task], task, empty(task));

    fireEvent.click(container.querySelector("#drawer-1-action-open"));

    await waitFor(() => expect(opened).toHaveBeenCalledWith(link, "_blank", "noopener"));
    const settledOpen = sent.filter((action) => action.type === "settled" && action.verb === "open");
    expect(settledOpen).toHaveLength(1);
    expect(settledOpen[0].done).toBe(false);
    expect(settledOpen[0].said).toContain("blocked");
    expect(settledOpen[0].said).toContain("Copy attach command");
    // The refusal renders where every refusal does: a toast naming the same-link fallback.
    const state = sent.reduce(reducer, initialState());
    const toasts = render(<Toasts state={state} dispatch={vi.fn()} />);
    const alert = toasts.container.querySelector('[role="alert"]');
    expect(alert?.textContent).toContain("blocked");
    expect(alert?.textContent).toContain("Copy attach command");
  });

  it("copies by an icon button that names itself in its label", () => {
    const task = view(1);
    const { container } = drawn([task], task, empty(task));
    const copy = container.querySelector("#drawer-1-head .drawer-mini");
    expect(copy.getAttribute("aria-label")).toBe("Copy id north-1");
    expect(copy.querySelector("svg")).not.toBeNull();
    expect(copy.textContent).toBe("");
  });
});

describe("Merge preflight", () => {
  afterEach(() => api.post.mockReset());

  it("merge retry re-reads PR head", async () => {
    const task = view(1, { actions: [{ verb: "merge", label: "Merge", tip: "" }] });
    const passkey = { ready: "", registered: true, ticket: "A".repeat(43), register: "" };
    const first = { repo: "o/r", base: "main", number: 7, title: "t", state: "open", mergeable: "CONFLICTING",
      head: "a".repeat(40), checks: [{ name: "tests", state: "fail" }],
      blocked: "pull request #7 has failing checks: tests.", passkey };
    const second = { ...first, mergeable: "MERGEABLE", head: "b".repeat(40), checks: [], blocked: "" };
    api.post.mockResolvedValueOnce(first).mockResolvedValueOnce(second);

    render(<Merge task={task} dispatch={vi.fn()} />);

    await waitFor(() => expect(document.getElementById("confirm-merge-head").textContent).toBe(first.head));
    expect(document.getElementById("confirm-merge-go").getAttribute("aria-disabled")).toBe("true");
    await userEvent.setup().click(screen.getByRole("button", { name: "Retry" }));
    await waitFor(() => expect(document.getElementById("confirm-merge-head").textContent).toBe(second.head));
    await waitFor(() => expect(document.getElementById("confirm-merge-go").getAttribute("aria-disabled")).toBeNull());
    // Retry reads the pull again, so the head it shows is the one the server answered last.
    expect(api.post.mock.calls.map(([route]) => route)).toEqual(["/pull", "/pull"]);
  });
});

describe("shortId", () => {
  const state = (repos, filter = "") => ({ repos: repos.map(repo), filters: { repo: filter } });
  it("drops the repo's prefix while one repo is shown", () => {
    expect(shortId(view(1), severalRepos(state(["r1"])))).toBe("1");
    expect(shortId(view("839-6", { id: "dotfiles-839.6" }), severalRepos(state(["r1"])))).toBe("839.6");
    expect(shortId(view(1), severalRepos(state(["r1", "r2"], "r1")))).toBe("1");
  });
  it("keeps the whole id with two repos shown, or when the short is no tail of it", () => {
    expect(shortId(view(1), severalRepos(state(["r1", "r2"])))).toBe("north-1");
    expect(shortId(view(1, { short: "r1/north-1" }), severalRepos(state(["r1"])))).toBe("north-1");
  });
});
