// The drawer's action bar drawn alone over one task view: the order the view gives, which button is
// filled, the tip that says what a press changes, and the one post a press makes. The journey that
// asserted these in Chrome now reads its view here and its route in routes_board_posts_test.py.
import { fireEvent, render, waitFor } from "@testing-library/react";

import * as api from "../api.js";
import { view } from "../test-views.js";
import { ActionBar } from "./ActionBar.jsx";

vi.mock("../api.js", () => ({ post: vi.fn(() => ({ done: true })), board: vi.fn(), task: vi.fn() }));

// An in-review task's two, as avlib/views.py orders them: Request review right after View changes.
const ACTIONS = [
  { verb: "diff", label: "View changes", primary: false, tip: "Show the task's changes", disabled: "" },
  { verb: "review", label: "Request review", primary: false, tip: "Ask an agent to review the pull request", disabled: "" },
];
const task = view("r1/north-7", {
  state: "in_review",
  column: "in_review",
  label: "In review",
  primary: "merge",
  actions: ACTIONS,
});

const drawn = (shown = task) => render(<ActionBar state={{ pending: {} }} task={shown} />).container;

describe("ActionBar", () => {
  afterEach(() => vi.clearAllMocks());

  it("draws the view's actions in its order, with its words on each", () => {
    const bar = drawn();
    const buttons = [...bar.querySelectorAll(".action-button")];
    expect(buttons.map((button) => button.querySelector(".action-label").textContent)).toEqual([
      "View changes",
      "Request review",
    ]);
    // The tip says what a press changes, so the bar does not repeat the words in the button.
    expect(bar.querySelector("#drawer-7-action-review").getAttribute("aria-description")).toBe(
      "Ask an agent to review the pull request",
    );
    expect(buttons.every((button) => button.dataset.variant === undefined)).toBe(true);
  });

  it("fills the one action the view makes primary", () => {
    const filled = { ...task, actions: [ACTIONS[0], { ...ACTIONS[1], primary: true }] };
    expect(drawn(filled).querySelector("#drawer-7-action-review").dataset.variant).toBe("primary");
  });

  it("posts the action it names once, and nothing else", async () => {
    fireEvent.click(drawn().querySelector("#drawer-7-action-review"));

    await waitFor(() => expect(api.post).toHaveBeenCalledTimes(1));
    expect(api.post).toHaveBeenCalledWith("/act", { task, verb: "review" });
  });

  it("confirms a successful press inline, beside the buttons and not as a toast", () => {
    const state = {
      pending: {},
      refusals: [{ uid: task.uid, verb: "review", said: "Review was requested.", done: true }],
    };
    const bar = render(<ActionBar state={state} task={task} />).container;
    expect(bar.querySelector(".action-status")?.textContent).toBe("Review was requested.");
  });

  it("says why an action area is empty", () => {
    const empty = view("r1/north-9", { state: "cancelled", column: "done", label: "Cancelled", actions: [] });
    expect(drawn(empty).querySelector(".action-none").textContent).toBe("No action is available: Cancelled.");
  });

  it("blocks Start with the enrolment prompt until a passkey is registered", async () => {
    api.post.mockResolvedValue({
      harnesses: [{ name: "claude", available: "" }],
      chosen: "claude",
      trust: {},
      verbs: { start: { label: "Start", tip: "Starts the agent" }, trust_start: { label: "Trust and start", tip: "Trusts and starts" } },
      passkey: { registered: false },
    });
    const startable = view("r1/north-8", {
      state: "open",
      column: "ready",
      label: "Ready",
      primary: "start",
      actions: [{ verb: "start", label: "Start", primary: true, tip: "Starts the agent", disabled: "" }],
    });
    const bar = drawn(startable);
    await waitFor(() => expect(bar.querySelector(".action-why")?.textContent).toContain("av passkey register"));
    expect(bar.querySelector("#drawer-8-action-start").getAttribute("aria-disabled")).toBe("true");
  });
});
