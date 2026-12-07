// Shared Tip and Tool primitives: aria-description, pressed/expanded switch states, and disabled focusability.
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { Tip, Tool } from "./Tool.jsx";

describe("Tip", () => {
  it("carries aria-description when tip is set and omits it when empty", () => {
    const { rerender } = render(
      <Tip tip="Explains the control" id="t1">
        Press
      </Tip>,
    );
    expect(document.getElementById("t1").getAttribute("aria-description")).toBe("Explains the control");

    rerender(
      <Tip tip="" id="t1">
        Press
      </Tip>,
    );
    expect(document.getElementById("t1").getAttribute("aria-description")).toBeNull();
  });

  it("supports controlled open state and custom popup id/class", () => {
    render(
      <Tip tip="Controlled tip" open popupId="p-tip" popupClassName="action-tip" render={<span id="t2" />}>
        Inside
      </Tip>,
    );
    const popup = document.getElementById("p-tip");
    expect(popup).not.toBeNull();
    expect(popup.className).toContain("action-tip");
    expect(popup.textContent).toBe("Controlled tip");
  });
});

describe("Tool", () => {
  it("sets aria-pressed and aria-expanded directly without DOM patching", async () => {
    const press = vi.fn();
    const user = userEvent.setup();
    const { rerender } = render(
      <Tool id="btn" icon="M0 0h8" label="Toggle" tip="Flip it" pressed={false} expanded={false} onPress={press} />,
    );
    const button = screen.getByRole("button", { name: "Toggle" });
    expect(button.getAttribute("aria-pressed")).toBe("false");
    expect(button.getAttribute("aria-expanded")).toBe("false");
    expect(button.getAttribute("aria-description")).toBe("Flip it");

    await user.click(button);
    expect(press).toHaveBeenCalledTimes(1);

    rerender(<Tool id="btn" icon="M0 0h8" label="Toggle" tip="Flip it" pressed expanded disabled onPress={press} />);
    expect(button.getAttribute("aria-pressed")).toBe("true");
    expect(button.getAttribute("aria-expanded")).toBe("true");
    expect(button.getAttribute("aria-disabled")).toBe("true");
    await user.click(button);
    expect(press).toHaveBeenCalledTimes(1);
  });

  it("omits aria-pressed and aria-expanded when not supplied", () => {
    render(<Tool id="plain" icon="M0 0h8" label="Plain" tip="Does a thing" />);
    const button = document.getElementById("plain");
    expect(button.hasAttribute("aria-pressed")).toBe(false);
    expect(button.hasAttribute("aria-expanded")).toBe(false);
  });
});
