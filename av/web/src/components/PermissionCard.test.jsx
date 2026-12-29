import { act, fireEvent, render, screen } from "@testing-library/react";

import { view } from "../test-views.js";
import { GUARD } from "./guard.js";
import { DeniedNotice, PermissionCard, SHOWN_CAP } from "./PermissionCard.jsx";

const state = { pending: {} };
const deny = { verb: "deny", label: "Deny" };
const allow = { verb: "allow", label: "Allow" };
const request = { id: 1001, wants: "Run a command", asked_at: "2026-12-05T13:00:00Z" };

function taskWith(shown, actions = [allow, deny], extra = {}) {
  return view("r1/north-7", { actions, request: { ...request, shown, ...extra } });
}

describe("DeniedNotice", () => {
  it("draws what asked and why it could not be shown, with nothing to answer", () => {
    const denied = {
      title: "Look at it",
      reason: "its content holds a block of type image, which the board cannot draw as text",
      at: "2026-12-05T13:00:00Z",
    };
    render(<DeniedNotice task={view("r1/north-7", { denied })} />);
    expect(screen.getByText("The agent asked: Look at it.")).toBeVisible();
    expect(screen.getByText(/Denied unshown: its content holds/)).toBeVisible();
    expect(screen.queryAllByRole("button")).toEqual([]);
    expect(document.querySelector("time").dateTime).toBe("2026-12-05T13:00:00.000Z");
  });
});

describe("PermissionCard", () => {
  it.each([
    ["echo ```three``` && echo `one`\ngit status\n\n{\"cwd\": \"/tmp\"}", "````"],
    [Array.from({ length: 40 }, (_, index) => `step-${index} ${"x".repeat(42)}`).join("\n"), "```"],
  ])("renders the complete command in one code block", (command, fence) => {
    render(<PermissionCard state={state} task={taskWith(`${fence}\n${command}\n${fence}`)} />);
    const block = screen.getByLabelText("What the agent asks to do");
    expect(block.tagName).toBe("PRE");
    expect([...block.children].map(({ tagName }) => tagName)).toEqual(["CODE"]);
    expect(block.textContent).toBe(command);
  });

  it("cuts over-cap text at a block boundary with a marker, and keeps the command whole", () => {
    const command = `git status\n${"y".repeat(30)}`;
    const content = Array.from({ length: 300 }, (_, index) => `line-${index} ${"z".repeat(40)}`).join("\n");
    const { rerender } = render(<PermissionCard state={state} task={taskWith(`\`\`\`\n${command}\n\n${content}\n\`\`\``)} />);
    const block = screen.getByLabelText("What the agent asks to do");
    const [kept, marker] = block.textContent.split("\n\n[");
    expect(kept).toBe(command);
    expect(kept.length).toBeLessThanOrEqual(SHOWN_CAP);
    expect(Number(marker.split(" ")[0])).toBe(command.length + content.length + 2 - kept.length);
    expect(marker).toMatch(/^\d+ characters not shown\]$/);
    expect(block.textContent).not.toContain("line-299");

    // A first block past the cap is drawn whole: the command is not cut to fit the card.
    const long = `run ${"w".repeat(SHOWN_CAP)}`;
    rerender(<PermissionCard state={state} task={taskWith(long)} />);
    expect(screen.getByLabelText("What the agent asks to do").textContent).toBe(long);
  });

  it("shows only Deny when the agent requires permanent permission", () => {
    const note = "Answer in the terminal.";
    render(<PermissionCard state={state} task={taskWith("git status", [deny], { note })} />);
    expect(screen.getAllByRole("button").map((button) => button.textContent)).toEqual(["Deny"]);
    expect(screen.getByText(note)).toBeVisible();
  });

  it("shows the replacement request's own time and guards its answer", async () => {
    const fetch = vi.fn(async () => ({ ok: true, json: async () => ({ done: true }) }));
    vi.stubGlobal("fetch", fetch);
    vi.useFakeTimers();
    try {
      const { rerender } = render(<PermissionCard state={state} task={taskWith("git status")} />);
      const answer = screen.getByRole("button", { name: "Allow once" });
      expect(document.querySelector("time").dateTime).toBe("2026-12-05T13:00:00.000Z");
      act(() => vi.advanceTimersByTime(GUARD));
      const replacement = taskWith("git log", [allow, deny], { id: 1002, asked_at: "2026-12-05T13:01:00Z" });
      rerender(<PermissionCard state={state} task={replacement} />);
      expect(document.querySelector("time").dateTime).toBe("2026-12-05T13:01:00.000Z");
      expect(screen.getByRole("alert")).toHaveTextContent("The request changed");
      fireEvent.click(answer);
      expect(fetch).not.toHaveBeenCalled();

      act(() => vi.advanceTimersByTime(GUARD));
      await act(async () => fireEvent.click(answer));
      expect(fetch).toHaveBeenCalledTimes(1);
      expect(JSON.parse(fetch.mock.calls[0][1].body)).toEqual({
        repo: "r1", bead: "north-7", verb: "allow", request: "1002",
      });
    } finally {
      vi.useRealTimers();
    }
  });
});
