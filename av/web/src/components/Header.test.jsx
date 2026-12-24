// The header's tools drawn alone, without the shell: grouping off where it groups nothing, and the
// attention tool's count marked only for what needs the owner now.
import { render } from "@testing-library/react";

import { initialState, reducer, setView, snapshot } from "../state/store.js";
import { Header } from "./Header.jsx";

const rules = { columns: ["todo", "working", "needs_you", "in_review", "done"], done_days: 7, text_cap: 10_000 };
const finding = (rule, uid = "r1/a") => ({ uid, rule, what: `${rule}.`, command: "", verb: "" });
const board = (findings = [], error = "") => ({
  version: 1,
  repos: [{ key: "r1", name: "dotfiles", error, findings }],
  tasks: [{ uid: "r1/a", title: "Task a", column: "todo", request: null }],
  epics: [],
  rules,
});
const draw = (actions, now = 0) => {
  const state = actions.reduce(reducer, initialState());
  return render(<Header state={state} dispatch={vi.fn()} tasks={state.tasks} now={now} />);
};
const groups = (container) =>
  ["none", "epic"].map((group) => container.querySelector(`#group-switch-${group}`));

describe("Header", () => {
  it("offers grouping on the board alone", () => {
    for (const view of ["list", "graph"]) {
      const { container, unmount } = draw([snapshot(board()), setView(view)]);
      for (const button of groups(container)) {
        expect(button.getAttribute("aria-disabled")).toBe("true");
        expect(button.getAttribute("aria-description")).toBe("Grouping applies to the board");
      }
      unmount();
    }
    const { container } = draw([snapshot(board()), setView("board")]);
    for (const button of groups(container)) expect(button.getAttribute("aria-disabled")).toBeNull();
  });

  it("keeps the attention tool at 0 and reads its count out as a live region", () => {
    let { container, unmount } = draw([snapshot(board())]);
    let tool = container.querySelector("#header-attention");
    expect(tool).not.toBeNull();
    expect(tool.dataset.count).toBe("0");
    expect(tool.querySelector(".tool-count").textContent).toBe("0");
    expect(container.querySelector("#header-attention-status").textContent).toBe("Nothing needs attention");
    unmount();

    ({ container, unmount } = draw([snapshot(board([finding("missing-ticket")]))]));
    expect(container.querySelector("#header-attention").dataset.count).toBe("1");
    expect(container.querySelector("#header-attention-status").textContent).toBe("1 finding needs attention");
    unmount();

    ({ container } = draw([snapshot(board([finding("stale-claim")]))]));
    expect(container.querySelector("#header-attention-status").textContent).toBe("1 finding needs attention, 1 now");
  });

  it("marks the attention count only for findings that need the owner now", () => {
    // Housekeeping alone: one quiet count of every finding.
    let { container, unmount } = draw([snapshot(board([finding("missing-ticket"), finding("old-closed", "")]))]);
    let tool = container.querySelector("#header-attention");
    expect(tool.dataset.count).toBe("2");
    expect(tool.dataset.urgent).toBe("0");
    expect([...tool.querySelectorAll(".tool-count")].map((pill) => [pill.textContent, pill.dataset.quiet])).toEqual([
      ["2", "true"],
    ]);
    unmount();

    // A stale claim and a pull closed unmerged need the owner now: only they are counted, marked.
    ({ container, unmount } = draw([
      snapshot(board([finding("stale-claim"), finding("missing-ticket"), finding("closed-pull")])),
    ]));
    tool = container.querySelector("#header-attention");
    expect(tool.dataset.count).toBe("3");
    expect(tool.dataset.urgent).toBe("2");
    expect([...tool.querySelectorAll(".tool-count")].map((pill) => [pill.textContent, pill.dataset.quiet])).toEqual([
      ["2", undefined],
    ]);
    expect(tool.getAttribute("aria-description")).toMatch(/^2 need you now, 1 is housekeeping/);
    unmount();

    ({ container } = draw([snapshot(board([], "Its tracker could not be read"))]));
    tool = container.querySelector("#header-attention");
    expect(tool.dataset.urgent).toBe("1");
    expect(tool.querySelectorAll(".tool-count")).toHaveLength(1);
  });

  it("shows stream staleness in the header: a dropped stream, and a newer build, each only while true", () => {
    const state = reducer(initialState(), snapshot(board()));
    const calm = render(<Header state={state} dispatch={vi.fn()} tasks={state.tasks} now={0} />);
    expect(calm.container.querySelector("#conn-status")).toBeNull();
    expect(calm.container.querySelector("#board-stale")).toBeNull();
    calm.unmount();

    const { container } = render(<Header state={state} dispatch={vi.fn()} tasks={state.tasks} now={0} down stale />);
    const header = container.querySelector("#app-header");
    expect(header.querySelector("#conn-status")?.textContent).toMatch(/out of date/);
    const built = header.querySelector("#board-stale");
    expect(built?.textContent).toMatch(/newer board has been built/);
    expect(built?.querySelector("button")?.textContent).toBe("Reload");
    // Both notices sit in one polite live region, as they did in App's old status wrapper:
    // a stream drop is announced, and the two together are announced once, not twice.
    const region = header.querySelector("#conn-status")?.closest('[role="status"]');
    expect(region?.getAttribute("aria-live")).toBe("polite");
    expect(region?.querySelector("#board-stale")).toBe(built);
  });

  it("served version skew named", () => {
    // Two versions served: a handover left a page of one and its data from the other.
    const { container } = draw([snapshot({ ...board(), serving: ["aaaa1111", "bbbb2222"] })]);
    const skew = container.querySelector("#version-skew");
    expect(skew.textContent).toMatch(/served by 2 versions/);
    expect(skew.textContent).toContain("aaaa1111");
    expect(skew.textContent).toContain("bbbb2222");
    expect(skew.textContent).toMatch(/reload/);
  });

  it("names a pending restart and the last failure with its reason", () => {
    let { container, unmount } = draw([
      snapshot({ ...board(), restart: { state: "pending", version: "abc123", reason: "" } }),
    ]);
    expect(container.querySelector("#restart-pending").textContent).toContain("abc123");
    expect(container.querySelector("#restart-failed")).toBeNull();
    unmount();

    ({ container } = draw([
      snapshot({ ...board(), restart: { state: "failed", version: "abc123", reason: "it did not start" } }),
    ]));
    expect(container.querySelector("#restart-pending")).toBeNull();
    expect(container.querySelector("#restart-failed").textContent).toContain("it did not start");
  });

  it("says how old the oldest board is, and nothing when no board has been written", () => {
    const at = 1_700_000_000;
    const repos = [
      { key: "r1", name: "fresh", error: "", findings: [], at: at + 600 },
      { key: "r2", name: "old", error: "", findings: [], at },
    ];
    const { container, unmount } = draw([snapshot({ ...board(), repos })], (at + 3 * 3600) * 1000);
    // The oldest board is the one shown: a fresher repo must not hide a stale one.
    expect(container.querySelector("#board-age").textContent).toBe("updated 3h ago");
    unmount();
    const stopped = draw(
      [snapshot({ ...board(), repos: repos.map((repo) => ({ ...repo, watcher: false })) })],
      (at + 3 * 3600) * 1000,
    );
    expect(stopped.container.querySelector("#board-age").textContent).toBe("updated 3h ago · no watcher");
    stopped.unmount();
    const plain = draw([snapshot(board())]);
    expect(plain.container.querySelector("#board-age")).toBeNull();
  });

  it("creates ResizeObserver once and does not recreate it across store re-renders", () => {
    let created = 0;
    let disconnected = 0;
    class FakeResizeObserver {
      constructor() {
        created += 1;
      }
      observe() {}
      disconnect() {
        disconnected += 1;
      }
    }
    vi.stubGlobal("ResizeObserver", FakeResizeObserver);

    const state1 = reducer(initialState(), snapshot(board()));
    const state2 = reducer(state1, setView("list"));
    const { rerender, unmount } = render(<Header state={state1} dispatch={vi.fn()} tasks={state1.tasks} now={0} />);
    expect(created).toBe(1);
    expect(disconnected).toBe(0);

    rerender(<Header state={state2} dispatch={vi.fn()} tasks={state2.tasks} now={0} />);
    expect(created).toBe(1);
    expect(disconnected).toBe(0);

    unmount();
    expect(disconnected).toBe(1);
  });
});
