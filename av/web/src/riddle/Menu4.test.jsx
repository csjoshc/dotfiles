// The menu by a passage of the note, drawn alone: whose the keys are in the note after the mouse was
// used there. The keys of a visit the keyboard began are in Menu2.test.jsx.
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
