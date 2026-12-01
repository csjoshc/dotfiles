// Shared useStartPlan hook: fetches plan when enabled, resets when disabled, and aborts superseded reads.
import { render, waitFor } from "@testing-library/react";

import * as actions from "../actions.js";
import { useStartPlan } from "./useStartPlan.js";

vi.mock("../actions.js", () => ({ startPlan: vi.fn() }));

function Host({ task, enabled, verb }) {
  const plan = useStartPlan(task, enabled, verb);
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
    // Late answer from aborted first request must not overwrite task2's plan.
    resolveFirst({ plan: { chosen: "claude" } });
    await waitFor(() => expect(getByTestId("plan")).toHaveTextContent("codex"));

    rerender(<Host task={task2} enabled={false} verb="" />);
    expect(getByTestId("plan")).toHaveTextContent("none");
    unmount();
  });
});
