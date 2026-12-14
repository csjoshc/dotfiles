// The help of a riddle note's page, drawn alone: what it puts in the shell's one help modal when the
// header's help button asks for it, and how that modal holds the keyboard while open.
import { act } from "@testing-library/react";

import * as words from "../../../client/riddle/words.js";
import { Help } from "./Setup.jsx";
import { renderView } from "./testing.jsx";

const TITLE = "How to use this page";

// The shell's help button and its dialog, as pages.py writes them and shell.js drives them: a press
// says `av:help` on the document, and Close closes the dialog.
function shell() {
  const help = document.body.appendChild(document.createElement("button"));
  help.id = "av-help";
  help.textContent = "Help";
  help.addEventListener("click", () => document.dispatchEvent(new CustomEvent("av:help", { cancelable: true })));
  const dialog = document.body.appendChild(document.createElement("dialog"));
  dialog.id = "av-help-dialog";
  dialog.setAttribute("aria-labelledby", "av-help-title");
  dialog.innerHTML = '<div class="av-help-head"><h2 id="av-help-title">Keyboard shortcuts</h2>'
    + '<button class="av-button av-help-close" type="button">Close</button></div><div id="av-help-body"></div>';
  dialog.querySelector(".av-help-close").addEventListener("click", () => dialog.close());
  onTestFinished(() => { help.remove(); dialog.remove(); });
  return { help, dialog };
}

function drawn() {
  const parts = shell();
  return { ...renderView(Help), ...parts };
}

// The keys the document hears pressed from now on, a list that grows.
function keysHeard() {
  const heard = [];
  const hear = ({ key: name }) => heard.push(name);
  document.addEventListener("keydown", hear);
  onTestFinished(() => document.removeEventListener("keydown", hear));
  return heard;
}

describe("the help, opened from the shell's header", () => {
  it("draws nothing of its own, cancels av:help while mounted, and stops after unmount", () => {
    const { container, dialog, unmount } = drawn();

    expect(container.textContent).toBe("");
    expect(dialog.open).toBe(false);
    const asked = new CustomEvent("av:help", { cancelable: true });
    act(() => document.dispatchEvent(asked));
    expect(asked.defaultPrevented).toBe(true);
    expect(dialog.open).toBe(true);

    unmount();
    const after = new CustomEvent("av:help", { cancelable: true });
    act(() => document.dispatchEvent(after));
    expect(after.defaultPrevented).toBe(false);
  });

  it("opens the shell's dialog under its own title, a short list for each section and a table of keys", async () => {
    const { user, help, dialog } = drawn();

    await user.click(help);

    expect(dialog.open).toBe(true);
    expect(dialog.querySelector("#av-help-title").textContent).toBe(TITLE);
    const sections = [...dialog.querySelectorAll(".av-help-section")];
    expect(sections.map((section) => section.querySelector("h3").textContent)).toEqual(words.helpSections().map((section) => section.title));
    for (const [at, section] of sections.entries()) {
      const { title, text } = words.helpSections()[at];
      if (title === "Keys") {
        expect(section.querySelectorAll(".av-keys kbd").length).toBeGreaterThan(4);
      } else {
        // Every word of the section is there, a sentence an item.
        const items = [...section.querySelectorAll("li")].map((item) => item.textContent);
        expect(items.join(" ")).toBe(text);
        expect(items.length).toBeGreaterThan(1);
      }
    }
  });

  it("names the keys of the note, of the field and of Send", async () => {
    const { user, help, dialog } = drawn();
    await user.click(help);

    const keys = [...dialog.querySelectorAll(".av-keys kbd")].map((key) => key.textContent);
    expect(keys).toEqual(expect.arrayContaining(["Tab", "Enter", "/", "Esc", "Cmd/Ctrl+Enter"]));
    expect(dialog.textContent).toContain("“1 new thought”");
  });

  it.each([
    ["Close", ({ dialog }) => act(() => dialog.querySelector(".av-help-close").click())],
    ["the dialog's own close, as Esc or the scrim make it", ({ dialog }) => act(() => dialog.close())],
  ])("closes at %s, empties the body and hands the keyboard back", async (_, close) => {
    const parts = drawn();
    act(() => parts.help.focus());
    await parts.user.click(parts.help);

    await close(parts);

    expect(parts.dialog.open).toBe(false);
    expect(parts.dialog.querySelector("#av-help-body").childElementCount).toBe(0);
    expect(parts.help).toHaveFocus();
  });

  it("keeps every key pressed in it from the document", async () => {
    const { user, help, dialog } = drawn();
    await user.click(help);
    const heard = keysHeard();

    act(() => dialog.querySelector(".av-help-close").focus());
    await user.keyboard("/x");

    expect(heard).toEqual([]);
  });

  it("opens a second and a third time as it did the first", async () => {
    const { user, help, dialog } = drawn();

    for (let time = 0; time < 3; time += 1) {
      await user.click(help);
      expect(dialog.querySelectorAll(".av-help-section")).toHaveLength(words.helpSections().length);
      act(() => dialog.close());
      expect(dialog.querySelectorAll(".av-help-section")).toHaveLength(0);
    }
  });
});
