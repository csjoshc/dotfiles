// An address read again goes through the store's own actions: Back and a hand-edited hash alike.
// The List's sort is the store's, so an address that names none puts it back to the default.
// A failing board.json retries along an exponential backoff capped at 30s, for the page's lifetime.
import { act, cleanup, fireEvent, render } from "@testing-library/react";

import * as api from "./api.js";
import * as live from "./live.js";
import { App, RETRY_WAITS, apply } from "./App.jsx";
import { decode } from "./state/url.js";
import { initialState, setListSort } from "./state/store.js";

describe("the address applied", () => {
  it("restores the List's default sort when the address names none", () => {
    const dispatch = vi.fn();
    const state = { ...initialState({ view: "list" }), listSort: { by: "title", way: "descending" } };

    apply(decode("view=list"), state, dispatch);

    expect(dispatch).toHaveBeenCalledWith(setListSort(null));
  });

  it("applies the sort the address names", () => {
    const dispatch = vi.fn();

    apply(decode("view=list&sort=-title"), initialState(), dispatch);

    expect(dispatch).toHaveBeenCalledWith(setListSort({ by: "title", way: "descending" }));
  });
});

describe("board.json retry backoff", () => {
  beforeEach(() => {
    vi.useFakeTimers();
    localStorage.clear();
    vi.spyOn(live, "listen").mockImplementation(() => () => {});
    vi.spyOn(api, "build").mockResolvedValue("");
  });

  afterEach(() => {
    cleanup();
    vi.useRealTimers();
    vi.restoreAllMocks();
  });

  it("backs off along RETRY_WAITS, caps at 30s and keeps trying, resetting on manual Retry", async () => {
    expect(Math.max(...RETRY_WAITS)).toBeLessThanOrEqual(30_000);
    const board = vi.spyOn(api, "board").mockRejectedValue(new Error("down"));
    const { getByRole } = render(<App />);

    // Initial attempt fails immediately.
    await act(async () => { await Promise.resolve(); });
    expect(board).toHaveBeenCalledTimes(1);

    // Each retry fires at its backoff delay, not before.
    for (let i = 0; i < RETRY_WAITS.length; i++) {
      await act(async () => { await vi.advanceTimersByTimeAsync(RETRY_WAITS[i] - 1); });
      expect(board).toHaveBeenCalledTimes(i + 1);
      await act(async () => { await vi.advanceTimersByTimeAsync(1); });
      expect(board).toHaveBeenCalledTimes(i + 2);
    }

    // Past the ladder the wait holds at the 30s cap and retries keep coming, for the page's lifetime.
    let total = 1 + RETRY_WAITS.length;
    for (let cycle = 0; cycle < 3; cycle++) {
      await act(async () => { await vi.advanceTimersByTimeAsync(29_999); });
      expect(board).toHaveBeenCalledTimes(total);
      await act(async () => { await vi.advanceTimersByTimeAsync(1); });
      total += 1;
      expect(board).toHaveBeenCalledTimes(total);
    }

    // Pressing Retry resets the backoff and starts a fresh attempt.
    fireEvent.click(getByRole("button", { name: "Retry" }));
    await act(async () => { await Promise.resolve(); });
    expect(board).toHaveBeenCalledTimes(total + 1);
    await act(async () => { await vi.advanceTimersByTimeAsync(RETRY_WAITS[0]); });
    expect(board).toHaveBeenCalledTimes(total + 2);
  });

  it("refetches board.json when the stream reopens after a drop, and says so in the header while down", async () => {
    let connected;
    vi.spyOn(live, "listen").mockImplementation((_dispatch, up) => {
      connected = up;
      return () => {};
    });
    const board = vi.spyOn(api, "board").mockResolvedValue({ version: 1, repos: [], tasks: [], epics: [] });
    const { container } = render(<App />);
    await act(async () => { await Promise.resolve(); });
    expect(board).toHaveBeenCalledTimes(1);

    // A first open is not a reopen: the mount read already covers it.
    await act(async () => { connected(true); });
    expect(board).toHaveBeenCalledTimes(1);

    // The drop is shown in the header, where the tools stand.
    await act(async () => { connected(false); });
    const notice = container.querySelector("#app-header #conn-status");
    expect(notice?.textContent).toMatch(/out of date/);

    // Reopening refetches the whole board; a second open with no drop between does not.
    await act(async () => { connected(true); });
    await act(async () => { await Promise.resolve(); });
    expect(board).toHaveBeenCalledTimes(2);
    expect(container.querySelector("#conn-status")).toBeNull();
    await act(async () => { connected(true); });
    expect(board).toHaveBeenCalledTimes(2);
  });
});

describe("initial preference seeding", () => {
  beforeEach(() => {
    localStorage.clear();
    history.replaceState(null, "", "#");
    vi.spyOn(live, "listen").mockImplementation(() => () => {});
    vi.spyOn(api, "build").mockResolvedValue("");
    vi.spyOn(api, "board").mockImplementation(() => new Promise(() => {}));
  });

  afterEach(() => {
    cleanup();
    localStorage.clear();
    history.replaceState(null, "", "#");
    document.documentElement.style.fontSize = "";
    vi.restoreAllMocks();
  });

  it("seeds valid zoom, group and alerts from localStorage on the first draw without flashing defaults", () => {
    localStorage.setItem("av-board-zoom", "120");
    localStorage.setItem("av-board-group", "none");
    localStorage.setItem("av-board-alerts", "false");

    const { container } = render(<App />);

    expect(container.querySelector("#zoom-reset")?.textContent).toBe("120%");
    expect(container.querySelector("#group-switch-none")?.getAttribute("aria-pressed")).toBe("true");
    expect(document.documentElement.style.fontSize).toBe("120%");
  });

  it("lets a grouping named in the hash win over localStorage without overwriting it", () => {
    localStorage.setItem("av-board-group", "none");
    history.replaceState(null, "", "#group=epic");

    const { container } = render(<App />);

    expect(container.querySelector("#group-switch-epic")?.getAttribute("aria-pressed")).toBe("true");
    expect(localStorage.getItem("av-board-group")).toBe("none");
  });
});
