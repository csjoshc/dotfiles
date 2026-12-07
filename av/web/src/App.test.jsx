// An address read again goes through the store's own actions: Back and a hand-edited hash alike.
// The List's sort is the store's, so an address that names none puts it back to the default.
// A failing board.json retries along a bounded exponential backoff schedule and stops once exhausted.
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

  it("backs off exponentially along RETRY_WAITS and stops once exhausted, resetting on manual Retry", async () => {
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

    // Once exhausted, no more automatic retries fire even after a long wait.
    const total = 1 + RETRY_WAITS.length;
    await act(async () => { await vi.advanceTimersByTimeAsync(600_000); });
    expect(board).toHaveBeenCalledTimes(total);

    // Pressing Retry resets the backoff and starts a fresh attempt.
    fireEvent.click(getByRole("button", { name: "Retry" }));
    await act(async () => { await Promise.resolve(); });
    expect(board).toHaveBeenCalledTimes(total + 1);
    await act(async () => { await vi.advanceTimersByTimeAsync(RETRY_WAITS[0]); });
    expect(board).toHaveBeenCalledTimes(total + 2);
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
