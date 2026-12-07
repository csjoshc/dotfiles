// Shared useStartPlan hook: fetches plan when enabled, resets when disabled, and aborts superseded reads.
import { render, waitFor } from "@testing-library/react";

import * as actions from "../actions.js";
import { useStartPlan } from "./useStartPlan.js";

vi.mock("../actions.js", () => ({ startPlan: vi.fn() }));

function Host({ task, enabled, verb, seen }) {
  const plan = useStartPlan(task, enabled, verb);
  seen?.push({ uid: task.uid, plan });
  return <div data-testid="plan">{plan ? plan.chosen : "none"}</div>;
}

describe("useStartPlan", () => {
  beforeEach(() => actions.startPlan.mockReset());

  it("fetches when enabled and aborts the previous request on task change or unmount", async () => {
    let firstSignal;
    let resolveFirst;
    actions.startPlan.mockImplementationOnce(
      (_task, options) =>
        new Promise((resolve) => {
          firstSignal = options.signal;
          resolveFirst = resolve;
        }),
    );
    actions.startPlan.mockResolvedValueOnce({ plan: { chosen: "codex" } });

    const task1 = { uid: "r/1", repo: "r", id: "1", harness: "claude" };
    const task2 = { uid: "r/2", repo: "r", id: "2", harness: "codex" };
    const { getByTestId, rerender, unmount } = render(<Host task={task1} enabled verb="start" />);
    expect(getByTestId("plan")).toHaveTextContent("none");
    expect(firstSignal.aborted).toBe(false);

    rerender(<Host task={task2} enabled verb="start" />);
    expect(firstSignal.aborted).toBe(true);
    // A late answer from the aborted first request must not overwrite task2's plan.
    resolveFirst({ plan: { chosen: "claude" } });
    await waitFor(() => expect(getByTestId("plan")).toHaveTextContent("codex"));

    rerender(<Host task={task2} enabled={false} verb="" />);
    expect(getByTestId("plan")).toHaveTextContent("none");
    unmount();
  });

  it("draws no plan for a task it switched to, not even for the frame its own read starts in", async () => {
    let resolveSecond;
    actions.startPlan.mockResolvedValueOnce({ plan: { chosen: "codex" } });
    actions.startPlan.mockImplementationOnce(() => new Promise((resolve) => (resolveSecond = resolve)));

    const task1 = { uid: "r/1", repo: "r", id: "1", harness: "claude" };
    const task2 = { uid: "r/2", repo: "r", id: "2", harness: "claude" };
    const seen = [];
    const { getByTestId, rerender } = render(<Host task={task1} enabled verb="start" seen={seen} />);
    await waitFor(() => expect(getByTestId("plan")).toHaveTextContent("codex"));

    seen.length = 0;
    rerender(<Host task={task2} enabled verb="start" seen={seen} />);
    expect(seen[0]).toEqual({ uid: "r/2", plan: null });

    resolveSecond({ plan: { chosen: "claude" } });
    await waitFor(() => expect(getByTestId("plan")).toHaveTextContent("claude"));
  });
});
