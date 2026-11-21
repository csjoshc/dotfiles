// The menu by a passage of the note, drawn alone: whose the keys are in the note after the mouse was
// used there, a press on the menu that outlasts its selection, and a press of the mouse whose release
// the page never hears. The keys of a visit the keyboard began are in Menu2.test.jsx, and what a
// selection opens in Menu.test.jsx.
import { act, fireEvent, screen } from "@testing-library/react";

import { Menu } from "./Menu.jsx";
import { renderView } from "./testing.jsx";

const NOTE = [
  '<h1 data-sourcepos="1:1-1:12">The search</h1>',
  '<p data-sourcepos="3:1-3:44">The inverted index answers a two-word query.</p>',
  '<p data-sourcepos="6:1-6:25">We could cache the index.</p>',
].join("");
const SECOND = "On: “The inverted index answers a two-word query.”";
const THIRD = "On: “We could cache the index.”";
// The keys that scroll a document, and that the note's region takes while the keys are in use in it.
const SCROLLING = [" ", "ArrowDown", "ArrowUp", "Home", "End"];

const region = () => document.querySelector(".av-doc");
const blocks = () => [...region().children];
// Lets the moment pass that the page waits before it moves focus, and React draw what that changed.
const wait = (time = 0) => act(async () => void vi.advanceTimersByTime(time));
// The name of the menu that is open, or null, and whether the place's outline is shown.
const menu = () => screen.queryByRole("toolbar")?.getAttribute("aria-label") ?? null;
const placeShown = () => document.querySelector(".rd-place") !== null;
// Whether the page took a key pressed in the note's region. One it leaves does what it does in any document.
const taken = (key) => !fireEvent.keyDown(region(), { key });

// A browser says of a focus whether the keys made it, and says no of one a press of the mouse
// made. Here every focus counts as the keys', so a test of the mouse says no for the browser.
function focusIsTheMouses() {
  const matches = Element.prototype.matches;
  vi.spyOn(Element.prototype, "matches").mockImplementation(function asked(selector) {
    return selector !== ":focus-visible" && matches.call(this, selector);
  });
}

// How long a selection made with no mouse has to be still before the page takes it.
const SETTLED = 300;

// Selects `words` of the note. No button is released.
function select(words) {
  const text = blocks().map((block) => block.firstChild).find((node) => node.data.includes(words));
  act(() => getSelection().setBaseAndExtent(text, text.data.indexOf(words), text, text.data.indexOf(words) + words.length));
}

// Selects `words` of the note and releases the mouse over it: the menu is open after.
async function choose(words) {
  select(words);
  fireEvent.mouseUp(region());
  await wait();
}

// What a touch screen may do at a tap outside the words selected: drop the selection, and tell the page.
const dropSelection = () => act(() => {
  getSelection().removeAllRanges();
  document.dispatchEvent(new Event("selectionchange"));
});

beforeEach(() => void vi.useFakeTimers());

describe("the keys in the note after the mouse was used there", () => {
  it("leaves Space, the arrows, Home, End and the page keys to the page after a click on the note's words", async () => {
    focusIsTheMouses();
    const { user } = renderView(Menu, { note: NOTE });
    await user.click(blocks()[2]);
    expect(region()).toHaveFocus();

    expect([...SCROLLING, "PageDown", "PageUp"].filter(taken)).toEqual([]);
    await wait();
    expect([menu(), placeShown()]).toEqual([null, false]);
  });

  it("makes no draft of two Spaces after a click", async () => {
    focusIsTheMouses();
    const { user, store } = renderView(Menu, { note: NOTE });
    await user.click(blocks()[2]);
    await user.keyboard(" ");
    await wait();
    await user.keyboard(" ");

    expect(store.get().drafts).toEqual([]);
    expect(menu()).toBeNull();
  });

  it("Enter after a click shows the place at the block that was clicked and opens its calls, and from then on the keys are the note's", async () => {
    focusIsTheMouses();
    const { user } = renderView(Menu, { note: NOTE });
    await user.click(blocks()[1]);
    await user.keyboard("{Enter}");
    await wait();
    expect([menu(), placeShown()]).toEqual([SECOND, true]);
    expect(screen.getByRole("button", { name: "Riddle this" })).toHaveFocus();

    // Back in the note by a focus the page set: the keys took it into the menu, so they go on.
    await user.keyboard("{Escape}");
    expect(region()).toHaveFocus();
    expect([menu(), placeShown()]).toEqual([null, true]);
    await user.keyboard("{ArrowDown} ");
    await wait();
    expect(menu()).toBe(THIRD);
  });

  it("gives the keys back to the page at a press of the mouse in the note, until Enter is pressed at the block it was in", async () => {
    const { user } = renderView(Menu, { note: NOTE });
    await user.tab();
    await user.keyboard("{ArrowDown}");
    expect(placeShown()).toBe(true);

    // The note keeps the focus it had: no focus tells the page that the mouse is in use now.
    fireEvent.mouseDown(blocks()[2]);
    expect(region()).toHaveFocus();
    expect(placeShown()).toBe(false);
    expect(SCROLLING.filter(taken)).toEqual([]);
    await wait();
    expect(menu()).toBeNull();

    await user.keyboard("{Enter}");
    await wait();
    expect([menu(), placeShown()]).toEqual([THIRD, true]);
  });

  it("still takes the keys of a visit the keyboard began", async () => {
    const { user } = renderView(Menu, { note: NOTE });
    await user.tab();

    expect([...SCROLLING, "Enter"].filter(taken)).toEqual([...SCROLLING, "Enter"]);
  });
});

describe("a press on the menu that outlasts its selection", () => {
  const CHOSEN = "On: “inverted index”";

  it("a tap on a call lands though the selection is dropped between the finger's touch and the click", async () => {
    const { store } = renderView(Menu, { note: NOTE });
    await choose("inverted index");
    const call = screen.getByRole("button", { name: "Riddle this" });

    fireEvent.pointerDown(call);
    dropSelection();
    fireEvent.pointerUp(call);
    expect(menu()).toBe(CHOSEN);
    fireEvent.click(call);

    expect(store.get().drafts).toEqual([expect.objectContaining({ call: "challenge", quote: "inverted index", lines: "3" })]);
    expect(menu()).toBeNull();
  });

  it.each([
    ["is cancelled, as when the finger scrolls the page", (toolbar) => fireEvent.pointerCancel(toolbar)],
    ["ends in a click beside the calls", (toolbar) => fireEvent.click(toolbar)],
    ["is followed by a press elsewhere", () => fireEvent.pointerDown(region())],
  ])("closes the menu whose selection was dropped once the press on it %s", async (_, end) => {
    const { store } = renderView(Menu, { note: NOTE });
    await choose("inverted index");
    const toolbar = screen.getByRole("toolbar");

    fireEvent.pointerDown(toolbar);
    dropSelection();
    expect(menu()).toBe(CHOSEN);
    end(toolbar);

    expect(menu()).toBeNull();
    expect(store.get().drafts).toEqual([]);
  });

  it("keeps the menu when the press on it ends with its words still selected", async () => {
    renderView(Menu, { note: NOTE });
    await choose("inverted index");
    const toolbar = screen.getByRole("toolbar");
    fireEvent.pointerDown(toolbar);
    fireEvent.pointerCancel(toolbar);

    expect(menu()).toBe(CHOSEN);
    // The next time the selection is dropped, no press is under way: the menu goes with it.
    dropSelection();
    expect(menu()).toBeNull();
  });

  it("closes the menu with its selection when the press began outside it", async () => {
    renderView(Menu, { note: NOTE });
    await choose("inverted index");
    fireEvent.pointerDown(document.body);
    dropSelection();

    expect(menu()).toBeNull();
  });
});

describe("a press of the mouse whose release the page never hears", () => {
  it.each([
    ["of the right button, whose release the context menu takes", () => fireEvent.mouseDown(region(), { button: 2 })],
    ["that opens the context menu", () => [fireEvent.mouseDown(region(), { ctrlKey: true }), fireEvent.contextMenu(region())]],
    ["that ends as a drag of the words", () => [fireEvent.mouseDown(region()), fireEvent.dragStart(region()), fireEvent.dragEnd(region())]],
    ["released in another window", () => [fireEvent.mouseDown(region()), fireEvent.blur(window)]],
  ])("a press %s leaves the page able to hear the next selection, and no timer running", async (_, press) => {
    renderView(Menu, { note: NOTE });
    press();
    select("inverted index");
    await wait(SETTLED);

    expect(menu()).toBe("On: “inverted index”");
    expect(vi.getTimerCount()).toBe(0);
  });

  it("still waits for the release of a press of the main button, and opens the menu then", async () => {
    renderView(Menu, { note: NOTE });
    fireEvent.mouseDown(region());
    select("inverted index");
    await wait(10 * SETTLED);
    expect(menu()).toBeNull();

    fireEvent.mouseUp(document.body);
    await wait(SETTLED);
    expect(menu()).toBe("On: “inverted index”");
  });
});
