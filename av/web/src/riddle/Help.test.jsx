// The help of a riddle note's page, drawn alone: the dialog the help button of the shell's header
// opens, which says how the page is used in full and holds the keyboard while open.
import { act, within } from "@testing-library/react";

import * as words from "../../../client/riddle/words.js";
import { Help } from "./Help.jsx";
import { renderView } from "./testing.jsx";

const TITLE = "How to use this page";

// The shell's help button, as the header holds it: a press says `av:help` on the document (shell.js).
function shellButton() {
  const help = document.body.appendChild(document.createElement("button"));
  help.id = "av-help";
  help.textContent = "Help";
  help.addEventListener("click", () => document.dispatchEvent(new CustomEvent("av:help", { cancelable: true })));
  onTestFinished(() => help.remove());
  return help;
}

// The help drawn alone, and the shell's button that opens it.
function drawn() {
  const help = shellButton();
  return { ...renderView(Help), help };
}

// The keys the document hears pressed from now on, a list that grows. The page's and the shell's own
// shortcuts listen there. The document outlives a test, so the listening ends with the test.
function keysHeard() {
  const heard = [];
  const hear = ({ key: name }) => heard.push(name);
  document.addEventListener("keydown", hear);
  onTestFinished(() => document.removeEventListener("keydown", hear));
  return heard;
}

describe("the help, opened from the shell's header", () => {
  it("draws no button and no dialog of its own, says the page has help, and takes the header's press", () => {
    const { container, queryByRole, unmount } = drawn();

    expect(within(container).queryAllByRole("button")).toEqual([]);
    expect(queryByRole("dialog")).toBeNull();
    expect(document.documentElement.dataset.avHelp).toBe("riddle");
    const asked = new CustomEvent("av:help", { cancelable: true });
    act(() => document.dispatchEvent(asked));
    expect(asked.defaultPrevented).toBe(true);

    unmount();
    expect(document.documentElement.dataset.avHelp).toBeUndefined();
  });
});

describe("the help dialog", () => {
  it("is named by its title and holds every section of the help, a heading and its text each, in order", async () => {
    const { user, help, getByRole } = drawn();

    await user.click(help);

    const dialog = getByRole("dialog", { name: TITLE });
    expect(within(dialog).getByRole("heading", { level: 2 }).textContent).toBe(TITLE);
    const sections = [...dialog.querySelectorAll("section")].map((section) => {
      expect([...section.children].map((part) => part.tagName)).toEqual(["H3", "P"]);
      return { title: within(section).getByRole("heading", { level: 3 }).textContent, text: section.querySelector("p").textContent };
    });
    expect(sections).toEqual(words.helpSections());
    expect(sections.length).toBeGreaterThan(0);
  });

  it("names the keys of the note, of the field and of Send, and the bar's line for new thoughts", async () => {
    const { user, help, getByRole } = drawn();
    await user.click(help);

    const said = getByRole("dialog", { name: TITLE }).textContent;
    for (const named of ["Tab to the note", "arrow keys", "Enter for the calls", "Press / to go to the field", "Esc to go back", "Cmd or Ctrl with Enter sends", "“1 new thought”"]) {
      expect(said).toContain(named);
    }
  });

  it("carries the classes its stylesheet places and styles it by", async () => {
    const { user, help, getByRole } = drawn();
    await user.click(help);

    const dialog = getByRole("dialog");
    const named = (part) => `${part.tagName} ${part.className}`;
    expect(dialog).toHaveClass("rd-help");
    expect(document.querySelectorAll(".rd-help-backdrop")).toHaveLength(1);
    // The title and Close are a head of their own, above the sections.
    const [head, ...sections] = dialog.children;
    expect([named(head), ...[...head.children].map(named)]).toEqual(["DIV rd-help-head", "H2 rd-help-title", "BUTTON av-button rd-help-close"]);
    expect(sections.map(named)).toEqual(words.helpSections().map(() => "SECTION rd-help-section"));
  });

  it("gives the keyboard to Close when it opens, and Tab and Shift+Tab keep it inside", async () => {
    const { user, help, getByRole } = drawn();

    await user.click(help);

    const dialog = getByRole("dialog");
    expect(within(dialog).getByRole("button", { name: "Close" })).toHaveFocus();
    for (const shift of [false, false, true, true]) {
      await user.tab({ shift });
      expect(dialog).toContainElement(document.activeElement);
    }
  });

  it("hides the page behind it from a reader's software while open, and no longer once closed", async () => {
    const { user, help } = drawn();
    const note = document.querySelector(".av-doc");

    await user.click(help);
    expect(note).toHaveAttribute("aria-hidden", "true");

    await user.keyboard("{Escape}");
    expect(note).not.toHaveAttribute("aria-hidden");
  });

  it.each([
    ["Esc", (user) => user.keyboard("{Escape}")],
    ["a press of Close", (user, close) => user.click(close)],
    ["Enter on Close", (user) => user.keyboard("{Enter}")],
    ["Space on Close", (user) => user.keyboard(" ")],
  ])("closes at %s, and hands the keyboard back to the button", async (_, close) => {
    const { user, help, getByRole, queryByRole } = drawn();
    await user.click(help);

    await close(user, getByRole("button", { name: "Close" }));

    expect(queryByRole("dialog")).toBeNull();
    expect(help).toHaveFocus();
  });

  it("closes at a press outside it", async () => {
    const { user, help, queryByRole } = drawn();
    await user.click(help);

    await user.click(document.querySelector(".rd-help-backdrop"));

    expect(queryByRole("dialog")).toBeNull();
  });

  it("keeps Esc, and every other key pressed in it, from the document", async () => {
    const { user, help, queryByRole } = drawn();
    await user.click(help);
    const heard = keysHeard();

    // The page's own shortcut to its field, a letter, Tab, and Esc, which closes it.
    await user.keyboard("/x{Tab}{Escape}");

    expect(queryByRole("dialog")).toBeNull();
    expect(heard).toEqual([]);
  });

  it("opens a second and a third time as it did the first, one dialog each time", async () => {
    const { user, help, getAllByRole, queryByRole } = drawn();

    for (const close of ["{Escape}", "{Enter}", "{Escape}"]) {
      await user.click(help);
      const [dialog, ...more] = getAllByRole("dialog");
      expect(more).toEqual([]);
      expect(dialog.querySelectorAll("section")).toHaveLength(words.helpSections().length);
      expect(within(dialog).getByRole("button", { name: "Close" })).toHaveFocus();
      await user.keyboard(close);
      expect(queryByRole("dialog")).toBeNull();
      expect(help).toHaveFocus();
    }
    // Nothing of it is left on the page behind the last one.
    expect(document.querySelectorAll(".rd-help, .rd-help-backdrop")).toHaveLength(0);
  });
});
