// The help of a riddle note's page, drawn alone: the `?` button, the tooltip that says how the page
// is used in one sentence, and the dialog that says it in full and holds the keyboard while open.
import { act, waitFor, within } from "@testing-library/react";

import * as words from "../../../client/riddle/words.js";
import { Help } from "./Help.jsx";
import { renderView } from "./testing.jsx";

const TITLE = "How to use this page";
// The tooltip is drawn only while shown.
const tip = () => document.querySelector(".rd-tip");
// Time passing under a clock the test faked: the tooltip waits a moment under the pointer.
const pass = (wait) => act(async () => { await vi.advanceTimersByTimeAsync(wait); });

// The help drawn alone, and its one button.
function drawn() {
  const view = renderView(Help);
  return { ...view, help: view.getByRole("button", { name: TITLE }) };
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

// A browser reads `preventScroll` when it is asked to focus, and the dialog hands the keyboard back
// after a press outside it only where that is read. This DOM does not read it, so a test that is
// about such a browser reads it here.
function focusWithoutScrolling() {
  const focus = HTMLElement.prototype.focus;
  vi.spyOn(HTMLElement.prototype, "focus").mockImplementation(function focused(options) {
    void options?.preventScroll;
    focus.call(this);
  });
}

describe("the help button", () => {
  it("is one button, ?, named by what it opens and described by the sentence its tooltip says", () => {
    const { help, container, queryByRole } = drawn();

    expect(within(container).getAllByRole("button")).toEqual([help]);
    expect([help.textContent, help.type, help.className]).toEqual(["?", "button", "av-button rd-setup-control"]);
    // The sentence is on the page while the tooltip is not, for a reader's software.
    expect(help).toHaveAccessibleDescription(words.help());
    expect([help.getAttribute("aria-haspopup"), help.getAttribute("aria-expanded")]).toEqual(["dialog", "false"]);
    expect([queryByRole("dialog"), tip()]).toEqual([null, null]);
  });

  it("says how the page is used a moment after the pointer comes to it, and no longer once it has left", async () => {
    vi.useFakeTimers();
    const { user, help } = drawn();

    await user.hover(help);
    expect(tip()).toBeNull();
    await pass(1000);
    expect(tip().textContent).toBe(words.help());
    expect(tip().parentElement).toHaveClass("rd-tip-place");

    await user.unhover(help);
    await waitFor(() => expect(tip()).toBeNull());
  });

  it("says it at once when the keyboard comes to it, and no longer once the keyboard has left", async () => {
    const { user, help } = drawn();

    await user.tab();
    expect(help).toHaveFocus();
    expect(tip().textContent).toBe(words.help());

    await user.tab();
    expect(help).not.toHaveFocus();
    expect(tip()).toBeNull();
  });

  it("shuts the tooltip at Esc, opens nothing, and the keyboard stays on the button", async () => {
    const { user, help, queryByRole } = drawn();
    await user.tab();

    await user.keyboard("{Escape}");

    expect([tip(), queryByRole("dialog")]).toEqual([null, null]);
    expect(help).toHaveFocus();
  });

  it.each([
    ["a press", (user, help) => user.click(help)],
    ["Enter", (user) => user.keyboard("{Enter}")],
    ["Space", (user) => user.keyboard(" ")],
  ])("opens the dialog at %s, and the tooltip it showed is shut", async (_, open) => {
    const { user, help, getByRole } = drawn();
    await user.tab();
    expect(tip()).not.toBeNull();

    await open(user, help);

    expect(getByRole("dialog", { name: TITLE })).toBeVisible();
    expect(tip()).toBeNull();
    expect(help).toHaveAttribute("aria-expanded", "true");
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
    const { user, help, queryByRole } = drawn();
    const note = document.querySelector(".av-doc");

    await user.click(help);
    expect(queryByRole("button", { name: TITLE })).toBeNull();
    expect(note).toHaveAttribute("aria-hidden", "true");

    await user.keyboard("{Escape}");
    expect(queryByRole("button", { name: TITLE })).toBe(help);
    expect(note).not.toHaveAttribute("aria-hidden");
  });

  it.each([
    ["Esc", (user) => user.keyboard("{Escape}")],
    ["a press of Close", (user, close) => user.click(close)],
    ["Enter on Close", (user) => user.keyboard("{Enter}")],
    ["Space on Close", (user) => user.keyboard(" ")],
  ])("closes at %s, hands the keyboard back to the button, and the tooltip stays shut", async (_, close) => {
    const { user, help, getByRole, queryByRole } = drawn();
    await user.click(help);

    await close(user, getByRole("button", { name: "Close" }));

    expect(queryByRole("dialog")).toBeNull();
    expect(help).toHaveFocus();
    expect(help).toHaveAttribute("aria-expanded", "false");
    // Nobody went to the button to ask: the keyboard was handed to it.
    expect(tip()).toBeNull();
  });

  it("closes at a press outside it, and the keyboard is back on the button with the tooltip shut", async () => {
    focusWithoutScrolling();
    const { user, help, queryByRole } = drawn();
    await user.click(help);

    await user.click(document.querySelector(".rd-help-backdrop"));

    expect(queryByRole("dialog")).toBeNull();
    expect(help).toHaveFocus();
    expect(tip()).toBeNull();
  });

  it("shows the tooltip again once the keyboard has left the button and come back", async () => {
    const { user, help } = drawn();
    await user.click(help);
    await user.keyboard("{Escape}");
    expect(help).toHaveFocus();
    expect(tip()).toBeNull();

    await user.tab();
    expect(help).not.toHaveFocus();
    await user.tab({ shift: true });

    expect(help).toHaveFocus();
    expect(tip().textContent).toBe(words.help());
  });

  it("shows the tooltip under the pointer after it closed, though the keyboard never left the button", async () => {
    const { user, help, queryByRole } = drawn();
    await user.tab();
    await user.keyboard("{Enter}{Escape}");
    expect([queryByRole("dialog"), tip()]).toEqual([null, null]);
    expect(help).toHaveFocus();

    vi.useFakeTimers();
    await user.hover(help);
    await pass(1000);

    expect(tip().textContent).toBe(words.help());
  });

  it("shows the tooltip at the keyboard's next visit when a press outside closed it and handed nothing back", async () => {
    const { user, help, queryByRole } = drawn();
    await user.click(help);
    await user.click(document.querySelector(".rd-help-backdrop"));
    expect(queryByRole("dialog")).toBeNull();
    expect(help).not.toHaveFocus();

    await user.tab();

    expect(help).toHaveFocus();
    expect(tip()).not.toBeNull();
  });

  it("keeps the tooltip shut while the keyboard stays on the button it was handed back to, whatever key is pressed there", async () => {
    const { user, help } = drawn();
    await user.click(help);
    await user.keyboard("{Escape}x{Shift}");

    expect(help).toHaveFocus();
    expect(tip()).toBeNull();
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
    expect(document.querySelectorAll(".rd-help, .rd-help-backdrop, .rd-tip")).toHaveLength(0);
  });
});
