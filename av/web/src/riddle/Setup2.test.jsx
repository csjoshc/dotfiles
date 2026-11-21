// Export, in the setup bar of a riddle note's page: its menu by the mouse and by the keyboard, a copy
// that went well, one the clipboard or the server refused, one that got no answer, and the two
// downloads. The rest of the bar is in Setup.test.jsx.
import { act, within } from "@testing-library/react";

import * as words from "../../../client/riddle/words.js";
import { Setup } from "./Setup.jsx";
import { BASE, renderView } from "./testing.jsx";

const NOT_COPIED = "Could not copy: the browser refused the clipboard.";
const ITEMS = ["Copy as Markdown", "Copy as Markdown, with thoughts", "Download .md", "Download .md, with thoughts"];

// The document is where the page's and the shell's own shortcuts listen. It outlives a test, so
// what a test hears there stops being heard when the test is over.
function onDocument(type, hear) {
  document.addEventListener(type, hear);
  onTestFinished(() => document.removeEventListener(type, hear));
}

/** The keys the document hears pressed from now on, a list that grows. */
function keysHeard() {
  const heard = [];
  onDocument("keydown", ({ key: name }) => heard.push(name));
  return heard;
}

describe("Export, in the setup bar", () => {
  it("tells a reader's software that it opens a menu and whether it is open, and a second press closes it", async () => {
    const { user, getByRole, queryByRole } = renderView(Setup);
    const trigger = getByRole("button", { name: "Export" });
    expect([trigger.getAttribute("aria-haspopup"), trigger.getAttribute("aria-expanded")]).toEqual(["menu", "false"]);

    await user.click(trigger);
    expect(getByRole("menu", { name: "Export" })).toBeVisible();
    expect(trigger).toHaveAttribute("aria-expanded", "true");
    await user.click(trigger);
    expect([queryByRole("menu"), trigger.getAttribute("aria-expanded")]).toEqual([null, "false"]);
  });

  it("leaves the page behind its open menu as it was: none of it hidden from a reader's software, and it scrolls", async () => {
    const { user, getByRole } = renderView(Setup);

    await user.click(getByRole("button", { name: "Export" }));

    expect(getByRole("menu")).toBeVisible();
    expect(getByRole("button", { name: "Switch theme" })).toBeVisible();
    expect(document.querySelector(".av-doc")).not.toHaveAttribute("aria-hidden");
    // A menu that took the whole page would stop the page from scrolling under it.
    expect(document.body.style.cssText + document.documentElement.style.cssText).not.toMatch(/overflow/);
  });

  it("closes at a press outside it, and asks nothing", async () => {
    const { user, api, store, getByRole, queryByRole } = renderView(Setup);
    const before = store.get();
    await user.click(getByRole("button", { name: "Export" }));

    await user.click(document.querySelector(".av-doc"));

    expect(queryByRole("menu")).toBeNull();
    expect(api.exported).not.toHaveBeenCalled();
    expect(store.get()).toBe(before);
  });

  it.each([["Enter", "{Enter}"], ["Space", " "], ["the down arrow", "{ArrowDown}"]])("opens at %s with the keyboard on its first item", async (_, pressed) => {
    const { user, getByRole } = renderView(Setup);
    await user.tab();
    expect(getByRole("button", { name: "Export" })).toHaveFocus();

    await user.keyboard(pressed);

    expect(getByRole("menuitem", { name: ITEMS[0] })).toHaveFocus();
  });

  it("moves over its items with the arrow keys, round at each end, and to an end with Home and End", async () => {
    const { user } = renderView(Setup);
    await user.tab();
    await user.keyboard("{Enter}");

    const visited = [];
    for (const pressed of ["{ArrowDown}", "{ArrowDown}", "{ArrowDown}", "{ArrowDown}", "{ArrowUp}", "{Home}", "{End}"]) {
      await user.keyboard(pressed);
      // The item the keyboard is on is the one the stylesheet lights, and the only one.
      visited.push([...document.querySelectorAll(".rd-export-item[data-highlighted]")].map((item) => item === document.activeElement && item.textContent));
    }
    expect(visited).toEqual([1, 2, 3, 0, 3, 0, 3].map((at) => [ITEMS[at]]));
  });

  it.each([
    ["a press", (user, trigger) => user.click(trigger)],
    ["the keyboard", (user, trigger) => { act(() => trigger.focus()); return user.keyboard("{Enter}"); }],
  ])("opened by %s, closes at Esc with the keyboard back on Export", async (_, open) => {
    const { user, getByRole, queryByRole } = renderView(Setup);
    const trigger = getByRole("button", { name: "Export" });
    await open(user, trigger);
    expect(getByRole("menu")).toBeVisible();

    await user.keyboard("{Escape}");

    expect(queryByRole("menu")).toBeNull();
    expect(trigger).toHaveFocus();
    expect(trigger).toHaveAttribute("aria-expanded", "false");
  });

  it("closes at Tab, and the keyboard goes on to Theme", async () => {
    const { user, getByRole, queryByRole } = renderView(Setup);
    await user.tab();
    await user.keyboard("{Enter}");

    await user.tab();

    expect(queryByRole("menu")).toBeNull();
    expect(getByRole("button", { name: "Switch theme" })).toHaveFocus();
  });

  it.each([
    ["a press", (user, trigger) => user.click(trigger)],
    ["the keyboard", (user) => user.keyboard("{Enter}")],
  ])("opened by %s, keeps every key pressed in it from the document", async (_, open) => {
    const { user, getByRole } = renderView(Setup);
    const trigger = getByRole("button", { name: "Export" });
    act(() => trigger.focus());
    const heard = keysHeard();
    await open(user, trigger);

    // Keys the menu acts on (an arrow, a letter an item starts with, Esc) and keys it has no use for.
    await user.keyboard("{ArrowDown}/d{PageDown}{ArrowRight}{F2}{Escape}");

    expect(heard).toEqual([]);
  });

  it.each([[ITEMS[0], false], [ITEMS[1], true]])("%s asks for the export once, writes it to the clipboard as it came and says Copied.", async (name, withThoughts) => {
    const text = "# The note\n\n<b>مرحبا</b> & 🚀 `code`\n";
    const { user, api, store, getByRole, queryByRole } = renderView(Setup, { api: { exported: { ok: true, text } } });
    const sent = vi.spyOn(store, "send");

    await user.click(getByRole("button", { name: "Export" }));
    await user.click(getByRole("menuitem", { name }));

    await vi.waitFor(() => expect(sent.mock.calls).toEqual([[{ type: "say", status: "Copied." }]]));
    expect(api.exported.mock.calls).toEqual([[withThoughts]]);
    expect(await navigator.clipboard.readText()).toBe(text);
    // The menu closed behind the press and gave the keyboard back.
    expect([store.get().status, store.get().alert, queryByRole("menu")]).toEqual(["Copied.", "", null]);
    expect(getByRole("button", { name: "Export" })).toHaveFocus();
  });

  it("copies from the keyboard: Enter on an item is a press of it", async () => {
    const { user, api, store } = renderView(Setup, { api: { exported: { ok: true, text: "by keys" } } });
    await user.tab();

    await user.keyboard("{Enter}{ArrowDown}{Enter}");

    expect(api.exported.mock.calls).toEqual([[true]]);
    await vi.waitFor(() => expect(store.get().status).toBe("Copied."));
    expect(await navigator.clipboard.readText()).toBe("by keys");
  });

  it("says nothing while the export is on its way, holds nothing back, and says Copied. when it has come", async () => {
    let answer;
    const { user, store, getByRole, queryByRole } = renderView(Setup, { api: { exported: () => new Promise((resolve) => { answer = resolve; }) } });
    await user.click(getByRole("button", { name: "Export" }));
    await user.click(getByRole("menuitem", { name: ITEMS[0] }));

    expect([queryByRole("menu"), store.get().status, store.get().alert]).toEqual([null, "", ""]);
    await user.click(getByRole("button", { name: "Export" }));
    expect(within(getByRole("menu")).getAllByRole("menuitem").map((item) => item.getAttribute("aria-disabled"))).toEqual([null, null, null, null]);

    await act(async () => answer({ ok: true, text: "came late" }));
    await vi.waitFor(() => expect(store.get().status).toBe("Copied."));
    expect(await navigator.clipboard.readText()).toBe("came late");
  });

  it("says the browser refused when the clipboard does, and leaves what the clipboard held", async () => {
    const { user, store, getByRole } = renderView(Setup, { api: { exported: { ok: true, text: "never written" } } });
    // Set after the draw, here and below: the clipboard a test writes to is put in place as its view is drawn.
    await navigator.clipboard.writeText("held before");
    const write = vi.spyOn(navigator.clipboard, "writeText").mockRejectedValue(new DOMException("Write permission denied.", "NotAllowedError"));

    await user.click(getByRole("button", { name: "Export" }));
    await user.click(getByRole("menuitem", { name: ITEMS[0] }));

    await vi.waitFor(() => expect(store.get().status).toBe(NOT_COPIED));
    expect(write.mock.calls).toEqual([["never written"]]);
    expect([store.get().alert, await navigator.clipboard.readText()]).toEqual(["", "held before"]);
  });

  it("says the same on a page that has no clipboard at all", async () => {
    const { user, store, getByRole } = renderView(Setup, { api: { exported: { ok: true, text: "nowhere to go" } } });
    vi.spyOn(navigator, "clipboard", "get").mockReturnValue(undefined);

    await user.click(getByRole("button", { name: "Export" }));
    await user.click(getByRole("menuitem", { name: ITEMS[1] }));

    await vi.waitFor(() => expect(store.get().status).toBe(NOT_COPIED));
    expect(store.get().alert).toBe("");
  });

  it.each([
    ["the server's sentence when it refuses the export", { ok: false, kind: "invalid", said: "The note is gone: <b>404</b>." }, "The note is gone: <b>404</b>."],
    ["that no answer came when none did", undefined, words.unanswered()],
    ["that no answer came when a refusal has no sentence", { ok: false, kind: "invalid", said: "" }, words.unanswered()],
  ])("says %s, as an alert, and writes nothing to the clipboard", async (_, exported, said) => {
    const { user, store, getByRole } = renderView(Setup, { api: { exported } });
    await navigator.clipboard.writeText("held before");
    const write = vi.spyOn(navigator.clipboard, "writeText");
    const sent = vi.spyOn(store, "send");

    await user.click(getByRole("button", { name: "Export" }));
    await user.click(getByRole("menuitem", { name: ITEMS[0] }));

    await vi.waitFor(() => expect(sent.mock.calls).toEqual([[{ type: "press-refused", said }]]));
    expect([store.get().alert, store.get().status]).toEqual([said, ""]);
    expect(write).not.toHaveBeenCalled();
  });

  it.each([
    [ITEMS[2], 0, (user, item) => user.click(item)],
    // The last item, reached and pressed from the keyboard.
    [ITEMS[3], 1, (user) => user.keyboard("{End}{Enter}")],
  ])("leaves %s to the browser: its link is followed, and nothing is asked or said", async (name, thoughts, press) => {
    const { user, api, store, getByRole, queryByRole } = renderView(Setup);
    const before = store.get();
    // The press as the browser gets it, stopped there: this DOM would leave the page for the link.
    const followed = [];
    onDocument("click", (press) => {
      if (press.target.matches("a")) followed.push([press.target.getAttribute("href"), press.target.hasAttribute("download"), press.defaultPrevented]);
      press.preventDefault();
    });

    await user.click(getByRole("button", { name: "Export" }));
    await press(user, getByRole("menuitem", { name }));

    expect(followed).toEqual([[`${BASE}/export?thoughts=${thoughts}`, true, false]]);
    expect(api.exportUrl.mock.calls).toEqual(expect.arrayContaining([[false], [true]]));
    expect([queryByRole("menu"), api.exported.mock.calls.length, store.get() === before]).toEqual([null, 0, true]);
  });
});
