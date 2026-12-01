// Shared clipboard hooks (useFlash, useCopy), command Copy button, and unified PathText.
import { act, fireEvent, render, screen } from "@testing-library/react";

import { COPIED_MS, Copy, PathText, useFlash } from "./Copy.jsx";

function FlashHost({ ms }) {
  const { on, flash, reset } = useFlash(ms);
  return (
    <div>
      <span data-testid="state">{on ? "on" : "off"}</span>
      <button type="button" onClick={flash}>
        flash
      </button>
      <button type="button" onClick={reset}>
        reset
      </button>
    </div>
  );
}

describe("useFlash", () => {
  afterEach(() => vi.useRealTimers());

  it("flashes for ms, extends on re-flash, and clears on reset or unmount", () => {
    vi.useFakeTimers();
    const { unmount } = render(<FlashHost ms={COPIED_MS} />);
    expect(screen.getByTestId("state")).toHaveTextContent("off");

    fireEvent.click(screen.getByRole("button", { name: "flash" }));
    expect(screen.getByTestId("state")).toHaveTextContent("on");

    act(() => vi.advanceTimersByTime(COPIED_MS - 200));
    fireEvent.click(screen.getByRole("button", { name: "flash" }));
    act(() => vi.advanceTimersByTime(COPIED_MS - 200));
    expect(screen.getByTestId("state")).toHaveTextContent("on");

    act(() => vi.advanceTimersByTime(200));
    expect(screen.getByTestId("state")).toHaveTextContent("off");

    fireEvent.click(screen.getByRole("button", { name: "flash" }));
    expect(screen.getByTestId("state")).toHaveTextContent("on");
    fireEvent.click(screen.getByRole("button", { name: "reset" }));
    expect(screen.getByTestId("state")).toHaveTextContent("off");

    fireEvent.click(screen.getByRole("button", { name: "flash" }));
    unmount();
    act(() => vi.advanceTimersByTime(COPIED_MS));
  });
});

describe("Copy", () => {
  afterEach(() => vi.useRealTimers());

  it("copies a command, flashes Copied., and clears after COPIED_MS", async () => {
    vi.useFakeTimers();
    const writeText = vi.fn(() => Promise.resolve());
    Object.defineProperty(navigator, "clipboard", { configurable: true, value: { writeText } });

    render(<Copy id="c1" command="bd release a" />);
    const btn = document.getElementById("c1");
    await act(async () => {
      fireEvent.click(btn);
    });
    expect(writeText).toHaveBeenCalledWith("bd release a");
    expect(btn.dataset.copied).toBe("true");
    expect(screen.getByRole("status")).toHaveTextContent("Copied.");

    act(() => vi.advanceTimersByTime(COPIED_MS));
    expect(btn.dataset.copied).toBeUndefined();
    expect(screen.queryByRole("status")).toBeNull();
  });

  it("shows the selectable command when clipboard write is denied", async () => {
    const writeText = vi.fn(() => Promise.reject(new Error("denied")));
    Object.defineProperty(navigator, "clipboard", { configurable: true, value: { writeText } });

    render(<Copy id="c2" command="bd close x" />);
    await act(async () => {
      fireEvent.click(document.getElementById("c2"));
    });
    expect(screen.getByRole("status")).toHaveTextContent("Could not copy. It stays here to select:");
    expect(document.querySelector(".attention-command").textContent).toBe("bd close x");
  });
});

describe("PathText", () => {
  it("middle-cuts paths and copies on click by default", async () => {
    const writeText = vi.fn(() => Promise.resolve());
    Object.defineProperty(navigator, "clipboard", { configurable: true, value: { writeText } });

    render(<PathText id="p1" path="/Users/joshc/dotfiles/.worktrees/feat" />);
    const btn = document.getElementById("p1");
    expect(btn.tagName).toBe("BUTTON");
    expect(btn.querySelector(".path-text-head").textContent).toBe("/Users/joshc/dotfiles");
    expect(btn.querySelector(".path-text-tail").textContent).toBe("/.worktrees/feat");

    await act(async () => {
      fireEvent.click(btn);
    });
    expect(writeText).toHaveBeenCalledWith("/Users/joshc/dotfiles/.worktrees/feat");
    expect(btn.textContent).toBe("Copied");
  });

  it("head-cuts paths without copy button when cut='head' and copy={false}", () => {
    const { container } = render(
      <PathText path=".agent-local/tickets/a/file.md" cut="head" copy={false} className="attention-path" />,
    );
    const span = container.querySelector(".attention-path");
    expect(span.tagName).toBe("SPAN");
    expect(span.title).toBe(".agent-local/tickets/a/file.md");
    expect(span.querySelector(".attention-path-head").textContent).toBe(".agent-local/tickets/a/");
    expect(span.querySelector(".attention-path-tail").textContent).toBe("file.md");
  });
});
