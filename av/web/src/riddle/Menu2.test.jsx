// The menu by a passage of the note, drawn alone: the note's region and the place the keys hold in
// it, the menu the keys open, the toolbar's own keys, and where the menu and the place's outline
// stand. What a selection opens and what a call makes of a passage are in Menu.test.jsx.
import { act, fireEvent, render } from "@testing-library/react";

import { initial, reduce, store as makeStore } from "../../../client/riddle/state.js";
import { Menu } from "./Menu.jsx";
import { Page } from "./page.jsx";
import { LIMITS, renderView } from "./testing.jsx";

const LABEL = "The note. Arrow keys move between passages; Enter opens the calls for one.";
// Four places: a list is none itself, and each of its items is one. Its pieces meet at a space, so
// the text is as a browser shows it though no stylesheet says here that a link is a piece of a line.
const NOTE = [
  '<h1 data-sourcepos="1:1-1:12">The search</h1>',
  '<p data-sourcepos="3:1-4:20">The new search is faster: see <a href="#bench">the benchmark</a> for more.</p>',
  '<ul data-sourcepos="6:1-7:10"><li data-sourcepos="6:1-6:17">Cache the index</li><li data-sourcepos="7:1-7:10">Shard it</li></ul>',
].join("");
const SECOND = "The new search is faster: see the benchmark for more.";

const region = () => document.querySelector(".av-doc");
const blocks = () => [...region().querySelectorAll("[data-sourcepos]")].filter((block) => !block.querySelector("[data-sourcepos]"));
// Lets the moment pass that the page waits before it moves focus or reads a selection, and React draw
// what that changed: a press by `user` lets the moment pass on its own, with React not yet looked at again.
const wait = (time = 0) => act(async () => void vi.advanceTimersByTime(time));
const box = (left, top, width, height) => ({ left, top, width, height, right: left + width, bottom: top + height });
const placed = (element) => [element.style.left, element.style.top];

// Nothing is laid out here: every block is given a box, block n at 100n down a window of 1024 by 768
// that shows a menu 200 wide.
function layOut() {
  vi.spyOn(Element.prototype, "getBoundingClientRect").mockImplementation(function measured() {
    return box(40, 100 * blocks().indexOf(this), 600, 20);
  });
  vi.spyOn(document.documentElement, "clientWidth", "get").mockReturnValue(1024);
  vi.spyOn(document.documentElement, "clientHeight", "get").mockReturnValue(768);
  vi.spyOn(HTMLElement.prototype, "offsetWidth", "get").mockReturnValue(200);
}

// The number of the block the place's outline is around, on a page that is not scrolled; null when no place is shown.
function place() {
  const outline = document.querySelector(".rd-place");
  return outline && !outline.hidden ? (Number.parseFloat(outline.style.top) + 4) / 100 : null;
}

// Draws the view by the note laid out, and goes to the note as Tab does.
async function walk(options = {}) {
  layOut();
  const drawn = renderView(Menu, { note: NOTE, ...options });
  await drawn.user.tab();
  return drawn;
}

// Selects `words` of the note and releases the mouse over it.
async function choose(words) {
  const text = [...region().querySelectorAll("*")].flatMap((element) => [...element.childNodes]).find((node) => node.data?.includes(words));
  act(() => getSelection().setBaseAndExtent(text, text.data.indexOf(words), text, text.data.indexOf(words) + words.length));
  fireEvent.mouseUp(region());
  await wait();
}

beforeEach(() => void vi.useFakeTimers());

// The window's scroll outlives a test.
afterEach(() => window.scrollTo(0, 0));

describe("the note's region and the place the keys hold", () => {
  it("gives the note's region a tab stop and a name while it is drawn, takes both off after, and listens no more", async () => {
    const limits = { ...LIMITS, args: { riddle: { ...LIMITS.args.riddle, selection: 3 } } };
    const { store, unmount, getByRole } = renderView(Menu, { note: NOTE, limits });
    expect(getByRole("main", { name: LABEL })).toHaveAttribute("tabindex", "0");

    // A selection the page was still waiting on: over the cap, so it would be spoken of.
    act(() => getSelection().selectAllChildren(region()));
    unmount();
    fireEvent.mouseUp(region());
    await wait(1000);

    expect([region().getAttribute("tabindex"), region().getAttribute("aria-label")]).toEqual([null, null]);
    expect(store.get().status).toBe("");
  });

  it("shows the place around the first block once the note has focus, and not after focus leaves it", async () => {
    const { container } = await walk();
    expect(region()).toHaveFocus();
    expect(place()).toBe(0);

    act(() => region().blur());
    expect(container).toBeEmptyDOMElement();
  });

  it("shows no place when the note takes focus from the mouse, until a key is pressed in it", async () => {
    // Every focus counts as the keys' here; a browser says so only of a focus the keys made.
    const matches = Element.prototype.matches;
    vi.spyOn(Element.prototype, "matches").mockImplementation(function asked(selector) {
      return selector !== ":focus-visible" && matches.call(this, selector);
    });
    const { user, container } = await walk();
    expect(container).toBeEmptyDOMElement();

    await user.keyboard("{ArrowDown}");
    expect(place()).toBe(1);
  });

  it("Arrow Down and Arrow Up move the place a block at a time, stop at the ends, and scroll its block into view", async () => {
    const { user } = await walk();
    const shown = vi.spyOn(Element.prototype, "scrollIntoView");

    await user.keyboard("{ArrowDown}");
    expect(place()).toBe(1);
    expect([shown.mock.contexts.at(-1), shown.mock.lastCall]).toEqual([blocks()[1], [{ block: "nearest" }]]);
    await user.keyboard("{ArrowDown}{ArrowDown}{ArrowDown}{ArrowDown}");
    expect(place()).toBe(3);
    await user.keyboard("{ArrowUp}");
    expect(place()).toBe(2);
    await user.keyboard("{ArrowUp}{ArrowUp}{ArrowUp}{ArrowUp}");
    expect(place()).toBe(0);
  });

  it("End and Home go to the last and the first block: each item of a list is a place, and the list is none", async () => {
    const { user, getByRole } = await walk();

    await user.keyboard("{End}");
    expect(place()).toBe(3);
    await user.keyboard("{Enter}");
    expect(getByRole("toolbar")).toHaveAccessibleName("On: “Shard it”");
    await user.keyboard("{Escape}{Home}");
    expect(place()).toBe(0);
  });

  it("leaves a key pressed with Shift, Ctrl, Alt or Cmd to the page", async () => {
    const { user, queryByRole } = await walk();
    for (const held of ["Shift", "Control", "Alt", "Meta"]) await user.keyboard(`{${held}>}{ArrowDown}{Enter}{/${held}}`);

    expect(place()).toBe(0);
    expect(queryByRole("toolbar")).toBeNull();
  });

  it("takes from the page the keys it uses in the note, and leaves every other key its effect", async () => {
    await walk();
    const taken = (key) => !fireEvent.keyDown(region(), { key });
    const used = ["ArrowDown", "ArrowUp", "Home", "End", "Enter", " "];

    expect([...used, "Tab", "PageDown", "c", "Escape"].filter(taken)).toEqual(used);
  });

  it("leaves the keys of a link inside the note to the link", async () => {
    const { queryByRole, getByRole } = await walk();
    const taken = (key) => !fireEvent.keyDown(getByRole("link", { name: "the benchmark" }), { key });

    expect(["ArrowDown", "Enter", " "].filter(taken)).toEqual([]);
    expect(place()).toBe(0);
    expect(queryByRole("toolbar")).toBeNull();
  });

  it.each([["Enter", "{Enter}"], ["Space", " "]])("%s opens the calls for the block at the place, with focus on the first", async (_, key) => {
    const { user, getByRole, getAllByRole } = await walk();
    await user.keyboard(`{ArrowDown}${key}`);
    await wait();

    expect(getByRole("toolbar", { name: `On: “${SECOND}”` })).toBeVisible();
    expect(getAllByRole("button").map((call) => [call.textContent, call.className])).toEqual([
      ["Riddle this", "av-button rd-call"], ["Ask", "av-button rd-call"], ["Draw", "av-button rd-call"],
    ]);
    expect(getByRole("button", { name: "Riddle this" })).toHaveFocus();
    // The place stays shown though focus has left the note for the menu.
    expect(place()).toBe(1);
  });

  it("Esc in the menu closes it and gives focus back to the note, at the same place", async () => {
    const { user, queryByRole } = await walk();
    await user.keyboard("{ArrowDown}{Enter}");
    await wait();
    await user.keyboard("{Escape}");

    expect(queryByRole("toolbar")).toBeNull();
    expect(region()).toHaveFocus();
    expect(place()).toBe(1);
  });

  it("Ask from the keys points the bar at the whole block and goes on to the field", async () => {
    const { user, store } = await walk();
    const typedIn = document.body.appendChild(document.createElement("textarea"));
    typedIn.id = "rd-field";
    await user.keyboard("{End}{Enter}");
    await wait();
    await user.keyboard("{ArrowRight}{Enter}");

    expect(store.get().target).toEqual({ kind: "passage", quote: "Shard it", prefix: expect.stringMatching(/ Cache the index $/), suffix: "", lines: "7" });
    // The Enter that pressed Ask is not typed into the field it went to.
    expect(typedIn).toHaveFocus();
    expect(typedIn.value).toBe("");
  });

  it("Enter on a block one character over the cap opens none and says to select less; on the longest allowed it opens", async () => {
    const longest = "word ".repeat(600);
    const note = `<p data-sourcepos="1:1-1:9">${longest}!</p><p data-sourcepos="3:1-3:9">${longest}</p>`;
    const { user, store, queryByRole, getByRole } = await walk({ note });

    await user.keyboard("{Enter}");
    expect(queryByRole("toolbar")).toBeNull();
    expect(store.get().status).toBe("This passage is over 3,000 characters. Select less.");
    expect(region()).toHaveFocus();

    await user.keyboard("{ArrowDown}{Enter}");
    expect(getByRole("toolbar")).toBeVisible();
    expect(store.get().status).toBe("");
  });

  it("Enter on a block that shows no words opens none", async () => {
    const { user, queryByRole } = await walk({ note: '<hr data-sourcepos="1:1-1:3"><p data-sourcepos="3:1-3:4">One.</p>' });
    await user.keyboard("{Enter}");
    await wait();

    expect(place()).toBe(0);
    expect(queryByRole("toolbar")).toBeNull();
  });

  it("shows no place and opens nothing from the keys in a note where no block names its lines", async () => {
    const { user, container, queryByRole } = await walk({ note: "<p>Words from no line of a file.</p>" });
    await user.keyboard("{ArrowDown}{End}{Enter}");
    await wait();

    expect(container.querySelector(".rd-place")).not.toBeVisible();
    expect(queryByRole("toolbar")).toBeNull();
  });

  it("after the note is drawn again with fewer blocks, the place is the last block there is", async () => {
    const { user, store, getByRole } = await walk();
    await user.keyboard("{End}");
    expect(place()).toBe(3);

    // As the shell does on a change: the blocks are replaced, and the page hears that the note was drawn.
    act(() => {
      region().innerHTML = NOTE.slice(0, NOTE.indexOf("<ul"));
      store.send({ type: "doc" });
    });
    expect(place()).toBe(1);
    await user.keyboard("{ArrowDown}{Enter}");
    expect(getByRole("toolbar")).toHaveAccessibleName(`On: “${SECOND}”`);
  });

  it("a press of the mouse in a block moves the place there, and one beside the blocks leaves it", async () => {
    const { user, getByRole } = await walk();

    fireEvent.mouseDown(blocks()[2]);
    await user.keyboard("{ArrowDown}");
    expect(place()).toBe(3);
    // A press on what a block holds is a press in the block.
    fireEvent.mouseDown(getByRole("link", { name: "the benchmark" }));
    expect(place()).toBe(1);
    fireEvent.mouseDown(region());
    expect(place()).toBe(1);
  });

  it("Enter in the note goes into the menu a selection opened, so the call is on the words selected", async () => {
    const { user, store, getByRole } = await walk();
    await choose("faster");
    await user.keyboard("{Enter}");

    expect(getByRole("toolbar")).toHaveAccessibleName("On: “faster”");
    expect(getByRole("button", { name: "Riddle this" })).toHaveFocus();
    await user.keyboard("{Enter}");
    expect(store.get().drafts).toEqual([expect.objectContaining({ call: "challenge", text: "Riddle this", quote: "faster", lines: "3-4" })]);
    // The keys go on in the note, where they were.
    expect(region()).toHaveFocus();
  });

  it("keeps the menu the keys opened when a selection is dropped, and closes it on a press outside", async () => {
    const { user, queryByRole, getByRole } = await walk();
    await user.keyboard("{Enter}");
    await wait();
    act(() => {
      getSelection().selectAllChildren(blocks()[1]);
      getSelection().removeAllRanges();
    });
    expect(getByRole("toolbar")).toHaveAccessibleName("On: “The search”");

    fireEvent.mouseDown(document.body);
    expect(queryByRole("toolbar")).toBeNull();
  });

  it("closes the menu the keys opened when the note is drawn again, and gives focus back to the note", async () => {
    const { user, store, queryByRole, getByRole } = await walk();
    await user.keyboard("{Enter}");
    await wait();
    expect(getByRole("button", { name: "Riddle this" })).toHaveFocus();
    act(() => store.send({ type: "doc" }));

    expect(queryByRole("toolbar")).toBeNull();
    expect(region()).toHaveFocus();
  });

  it("draws nothing and takes no key on a page that has no note", () => {
    const page = { store: makeStore(reduce, initial()), limits: LIMITS };
    const { container } = render(<Page.Provider value={page}><Menu /></Page.Provider>);
    act(() => page.store.send({ type: "doc" }));

    expect(fireEvent.keyDown(document.body, { key: "Enter" })).toBe(true);
    expect(container).toBeEmptyDOMElement();
  });
});

describe("the menu's own keys", () => {
  it("Arrow Right and Arrow Left move between the buttons, which are one tab stop", async () => {
    const { user, getAllByRole } = await walk();
    await user.keyboard("{Enter}");
    await wait();
    const focused = async (keys) => {
      await user.keyboard(keys);
      return document.activeElement.textContent;
    };

    expect([await focused("{ArrowRight}"), await focused("{ArrowRight}"), await focused("{ArrowLeft}")]).toEqual(["Ask", "Draw", "Ask"]);
    expect(getAllByRole("button").map((call) => call.tabIndex)).toEqual([-1, 0, -1]);
  });

  it("keeps the keys it takes from the page's and the shell's listeners on the document", async () => {
    const { user, store, queryByRole } = await walk();
    const reached = [];
    // Only what is pressed in the menu: a key pressed in the note is the page's to hear.
    const hear = ({ key, target }) => target.closest('[role="toolbar"]') && reached.push(key);
    document.addEventListener("keydown", hear);
    onTestFinished(() => document.removeEventListener("keydown", hear));
    const open = async () => {
      await user.keyboard("{Enter}");
      await wait();
    };

    await open();
    await user.keyboard("{ArrowRight}{ArrowLeft}{ArrowDown}{ArrowUp}c{Home} ");
    await open();
    await user.keyboard("{Enter}");
    await open();
    await user.keyboard("{Escape}");

    expect(reached).toEqual(["c", "Home"]);
    // Space and Enter each pressed the button in focus.
    expect(store.get().drafts.map((draft) => draft.call)).toEqual(["challenge", "challenge"]);
    expect(queryByRole("toolbar")).toBeNull();
  });
});

describe("where the menu and the place stand", () => {
  // The lines of a selection, as the window measures them.
  const lines = (...boxes) => vi.spyOn(Range.prototype, "getClientRects").mockReturnValue(boxes);

  it.each([
    // Two lines, and after them a box of no width, as a range has where a line ends.
    ["under the end of the selection's last line", [box(40, 100, 600, 20), box(40, 120, 260, 20), box(300, 120, 0, 20)], ["300px", "146px"]],
    ["8 inside the window's right side, which a menu 200 wide would pass", [box(900, 100, 50, 20)], ["816px", "126px"]],
    ["8 inside the window's left side", [box(-48, 100, 50, 20)], ["8px", "126px"]],
    ["by the selection's own box when none of its lines has a size", [box(300, 80, 0, 0)], ["300px", "106px"]],
  ])("puts the menu %s", async (_, boxes, where) => {
    lines(...boxes);
    vi.spyOn(Range.prototype, "getBoundingClientRect").mockReturnValue(box(100, 80, 200, 20));
    const { getByRole } = await walk();
    await choose("faster");

    expect(placed(getByRole("toolbar"))).toEqual(where);
  });

  it("puts the keys' menu under the left edge of its block and the outline around that block, in the page's own coordinates", async () => {
    window.scrollTo(30, 500);
    const { user, container, getByRole } = await walk();
    await user.keyboard("{ArrowDown}{Enter}");
    await wait();

    // The second block is at 40, 100 in the window, 600 wide and 20 high.
    expect(placed(getByRole("toolbar"))).toEqual(["70px", "626px"]);
    const { left, top, width, height } = container.querySelector(".rd-place").style;
    expect([left, top, width, height]).toEqual(["66px", "596px", "608px", "28px"]);
  });

  it.each([
    ["the window is resized", () => window.happyDOM.setViewport({ width: 600, height: 800 })],
    ["the note changes its size", (watched) => watched.get(region())()],
  ])("places the menu again when %s", async (_, change) => {
    // No size changes here: what the page watches the note's size with is stood in for, and told by the test.
    const watched = new Map();
    vi.stubGlobal("ResizeObserver", class {
      constructor(told) { this.told = told; }
      observe(element) { watched.set(element, this.told); }
      disconnect() {}
    });
    const measured = lines(box(40, 100, 260, 20));
    const { getByRole } = await walk();
    await choose("faster");
    expect(placed(getByRole("toolbar"))).toEqual(["300px", "126px"]);

    measured.mockReturnValue([box(40, 300, 100, 20)]);
    act(() => change(watched));
    expect(placed(getByRole("toolbar"))).toEqual(["140px", "326px"]);
  });
});
