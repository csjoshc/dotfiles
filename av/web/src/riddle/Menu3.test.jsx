// The menu by a passage of the note, drawn alone: a passage and the text around it where a cut falls
// inside an emoji, where the menu stands when there is no room under its passage, and what a reader's
// software is told when the keys move the place. What a selection opens and what a call makes of a
// passage are in Menu.test.jsx, the keys and where the menu stands by a passage that has room under
// it in Menu2.test.jsx.
import { act, fireEvent, screen } from "@testing-library/react";

import { Menu } from "./Menu.jsx";
import { LIMITS, renderView } from "./testing.jsx";

const region = () => document.querySelector(".av-doc");
// The page's caps with some of a passage's changed.
const caps = (riddle) => ({ ...LIMITS, args: { riddle: { ...LIMITS.args.riddle, ...riddle } } });
// Lets the moment pass that the page waits before it reads a selection or moves focus, and React draw what that changed.
const wait = (time = 0) => act(async () => void vi.advanceTimersByTime(time));

// Selects a text of the note from one place in it to another, and releases the mouse over the note.
async function select(text, from, to) {
  act(() => getSelection().setBaseAndExtent(text, from, text, to));
  fireEvent.mouseUp(region());
  await wait();
}

beforeEach(() => void vi.useFakeTimers());

describe("a passage and the text around it, where a cut falls inside an emoji", () => {
  const ROCKET = "🚀";

  // Draws a note of one paragraph and selects its text from one place to another, each counted in
  // the units a string holds the text in: an emoji is two, and a place may be between them.
  async function chosen(text, from, to, limits = LIMITS) {
    const drawn = renderView(Menu, { note: `<p data-sourcepos="1:1-1:99">${text}</p>`, limits });
    await select(region().querySelector("p").firstChild, from, to);
    return drawn;
  }

  // The passage the bar points at once Ask is pressed for that selection.
  async function asked(...selection) {
    const { user, store } = await chosen(...selection);
    await user.click(screen.getByRole("button", { name: "Ask" }));
    return store.get().target;
  }

  it.each([
    ["drops the half an emoji leaves where the text before a passage is cut", `${ROCKET}${"a".repeat(59)}WORDS`, 61, { prefix: "a".repeat(59), suffix: "" }],
    ["keeps an emoji whole that ends where the text before a passage is cut", `x${ROCKET}${"a".repeat(58)}WORDS`, 61, { prefix: ROCKET + "a".repeat(58), suffix: "" }],
    ["drops the half an emoji leaves where the text after a passage is cut", `WORDS${"b".repeat(59)}${ROCKET}`, 0, { prefix: "", suffix: "b".repeat(59) }],
    ["keeps an emoji whole that ends where the text after a passage is cut", `WORDS${"b".repeat(58)}${ROCKET}x`, 0, { prefix: "", suffix: "b".repeat(58) + ROCKET }],
  ])("%s", async (_, text, from, around) => {
    // Both caps are 60: an emoji one unit too far from the words is cut in half, and one unit nearer it is taken whole.
    expect(await asked(text, from, from + 5)).toEqual({ kind: "passage", quote: "WORDS", lines: "1", ...around });
  });

  it.each([
    ["ends", `abcd${ROCKET}${ROCKET} after`, 0, 5, { quote: "abcd", prefix: "", suffix: `${ROCKET} after` }],
    ["starts", `before ${ROCKET}${ROCKET}abcd`, 8, 15, { quote: `${ROCKET}abcd`, prefix: "before ", suffix: "" }],
  ])("takes no half of an emoji into the quote, or into the text beside it, when the selection %s inside one", async (_, text, from, to, passage) => {
    expect(await asked(text, from, to)).toEqual({ kind: "passage", lines: "1", ...passage });
  });

  it("takes a selection cut inside an emoji at the cap as the whole characters it holds", async () => {
    // Four letters and half of an emoji are five units: no more than the cap, and what av refused.
    const target = await asked(`abcd${ROCKET}`, 0, 5, caps({ selection: 5 }));
    expect([target.quote, target.suffix]).toEqual(["abcd", ""]);
  });

  it("opens no menu for half of an emoji alone, and says nothing", async () => {
    const { store, queryByRole } = await chosen(`abcd${ROCKET}`, 4, 5);
    expect([queryByRole("toolbar"), store.get().status]).toEqual([null, ""]);
  });
});

describe("where the menu stands when there is no room under its passage", () => {
  const NOTE = [
    '<h1 data-sourcepos="1:1-1:12">The search</h1>',
    '<p data-sourcepos="3:1-4:20">The new search is faster because p50 latency dropped by half.</p>',
    '<p data-sourcepos="6:1-6:25">We could cache the index.</p>',
  ].join("");
  const box = (left, top, width, height) => ({ left, top, width, height, right: left + width, bottom: top + height });
  const placed = (element) => [element.style.left, element.style.top];

  // Nothing is laid out here: a window of 1024 by 768 is stood in, a menu of 200 by 36, and block n
  // of the note at 300n. The bar, when the page has one, is 120 high: what the window shows ends at 648.
  // Answers the spy that says how high the window is.
  function layOut(bar = true) {
    vi.spyOn(Element.prototype, "getBoundingClientRect").mockImplementation(function measured() {
      return box(40, 300 * [...region().children].indexOf(this), 600, 20);
    });
    vi.spyOn(document.documentElement, "clientWidth", "get").mockReturnValue(1024);
    vi.spyOn(HTMLElement.prototype, "offsetWidth", "get").mockReturnValue(200);
    vi.spyOn(HTMLElement.prototype, "offsetHeight", "get").mockReturnValue(36);
    if (bar) document.documentElement.style.setProperty("--rd-bar", "120px");
    return vi.spyOn(document.documentElement, "clientHeight", "get").mockReturnValue(768);
  }

  // Draws the note with a selection in it whose lines the window measures as `lines`, the first to the last.
  async function chosen(lines) {
    const whole = box(40, lines[0].top, 600, lines.at(-1).bottom - lines[0].top);
    vi.spyOn(Range.prototype, "getClientRects").mockReturnValue(lines);
    vi.spyOn(Range.prototype, "getBoundingClientRect").mockReturnValue(whole);
    const drawn = renderView(Menu, { note: NOTE });
    await select(region().querySelector("p").firstChild, 4, 14);
    return drawn;
  }

  // What a test set on the root and the window's scroll outlive it.
  afterEach(() => {
    document.documentElement.style.removeProperty("--rd-bar");
    window.scrollTo(0, 0);
  });

  it.each([
    // A menu 36 high stands 6 from its passage.
    ["under a selection when it ends at the bar's top edge", true, [box(40, 586, 260, 20)], ["300px", "612px"]],
    ["above a selection when under it the menu would reach under the bar's top edge", true, [box(40, 587, 260, 20)], ["300px", "545px"]],
    ["above the first line of a selection of three lines, and still by the end of its last", true, [box(240, 580, 400, 20), box(40, 600, 600, 20), box(40, 620, 260, 20)], ["300px", "538px"]],
    ["under a selection that starts too near the window's top for a menu above it", true, [box(240, 41, 400, 20), box(40, 620, 260, 20)], ["300px", "646px"]],
    ["above a selection that starts just far enough from the window's top", true, [box(240, 42, 400, 20), box(40, 620, 260, 20)], ["300px", "0px"]],
    ["under a selection when it ends at the window's end, on a page with no bar", false, [box(40, 706, 260, 20)], ["300px", "732px"]],
    ["above a selection when under it the menu would pass the window's end, on a page with no bar", false, [box(40, 707, 260, 20)], ["300px", "665px"]],
  ])("puts the menu %s", async (_, bar, lines, where) => {
    layOut(bar);
    const { getByRole } = await chosen(lines);

    expect(placed(getByRole("toolbar"))).toEqual(where);
  });

  it("puts the keys' menu above a block by the bar and under a block higher up, in the page's own coordinates", async () => {
    layOut();
    window.scrollTo(30, 500);
    const { user, getByRole } = renderView(Menu, { note: NOTE });
    await user.tab();

    // The last block is at 600 in the window: a menu under it would end at 662.
    await user.keyboard("{End}{Enter}");
    await wait();
    expect(placed(getByRole("toolbar"))).toEqual(["70px", "1058px"]);

    await user.keyboard("{Escape}{ArrowUp}{Enter}");
    await wait();
    expect(placed(getByRole("toolbar"))).toEqual(["70px", "826px"]);
  });

  it("moves the menu above its selection when the window is made too short for it to stand under", async () => {
    const high = layOut();
    const { getByRole } = await chosen([box(40, 400, 260, 20)]);
    expect(placed(getByRole("toolbar"))).toEqual(["300px", "426px"]);

    // The window now shows what is above 440.
    high.mockReturnValue(560);
    act(() => window.happyDOM.setViewport({ width: 1024, height: 560 }));
    expect(placed(getByRole("toolbar"))).toEqual(["300px", "358px"]);
  });
});

describe("what a reader's software is told when the keys move the place", () => {
  // Five places. The words of the second are in three pieces and on two lines of the page's source,
  // two items of the list say the same, and the last shows no words.
  const NOTE = [
    '<h1 data-sourcepos="1:1-1:12">The search</h1>',
    '<p data-sourcepos="3:1-4:20">The new search is faster: see <a href="#bench">the benchmark</a>\n   for   more.</p>',
    '<ul data-sourcepos="6:1-7:10"><li data-sourcepos="6:1-6:10">Shard it</li><li data-sourcepos="7:1-7:10">Shard it</li></ul>',
    '<hr data-sourcepos="9:1-9:3">',
  ].join("");
  const SECOND = "The new search is faster: see the benchmark for more.";
  const told = () => document.querySelector("[aria-live=polite]");

  // Draws the view by a note and goes to the note as Tab does.
  async function walk(note = NOTE) {
    const drawn = renderView(Menu, { note });
    await drawn.user.tab();
    return drawn;
  }

  it("has a polite region while the place is shown, empty until the place moves, and none once focus has left the note", async () => {
    const { container } = await walk();
    expect(region()).toHaveFocus();
    expect(container).toContainElement(told());
    // The class keeps it out of sight: it is for a reader's software alone.
    expect([told().className, told().textContent]).toEqual(["rd-said", ""]);

    act(() => region().blur());
    expect(told()).toBeNull();
  });

  it("says the words of the block each move takes the place to, on one line, and nothing for a block that shows no words", async () => {
    const { user } = await walk();
    const heard = [];
    for (const key of ["{ArrowDown}", "{End}", "{ArrowUp}", "{Home}"]) {
      await user.keyboard(key);
      heard.push(told().textContent);
    }

    expect(heard).toEqual([SECOND, "", "Shard it", "The search"]);
  });

  it("says a block's words once a move: again for the next block though it says the same, and not for a key that leaves the place where it is", async () => {
    const { user } = await walk();
    await user.keyboard("{ArrowDown}{ArrowDown}");
    const first = told().firstChild;
    await user.keyboard("{ArrowDown}");
    const second = told().firstChild;

    // The same words in a new element are read again.
    expect([first.textContent, second.textContent, second === first]).toEqual(["Shard it", "Shard it", false]);

    await user.keyboard("{Home}");
    const top = told().firstChild;
    await user.keyboard("{Home}{ArrowUp}");
    expect([top.textContent, told().firstChild === top]).toEqual(["The search", true]);
  });

  it.each([
    ["all of a block of 80 characters", "🚀".repeat(80), "🚀".repeat(80)],
    ["the first 80 characters of a longer block and an ellipsis, and never half of a character", `${"🚀".repeat(80)}a`, `${"🚀".repeat(80)}…`],
    ["right-to-left words as they are written", "مرحبا بالعالم שלום", "مرحبا بالعالم שלום"],
  ])("says %s", async (_, written, heard) => {
    const { user } = await walk(`<p data-sourcepos="1:1-1:9">First.</p><p data-sourcepos="3:1-3:99">${written}</p>`);
    await user.keyboard("{ArrowDown}");

    expect(told().textContent).toBe(heard);
  });

  it("says the markup characters of a block as text", async () => {
    const written = '<b>bold</b> & "quoted" <script>x</script>';
    const { user } = await walk('<p data-sourcepos="1:1-1:9">First.</p><p data-sourcepos="3:1-3:40"></p>');
    // Set as one text: the parser here splits a text at each ">", which no browser does.
    region().lastChild.textContent = written;
    await user.keyboard("{ArrowDown}");

    expect([told().textContent, told().querySelector("b, script")]).toEqual([written, null]);
  });

  it("says nothing when a press of the mouse moves the place, and nothing at the keyboard's next visit until the place moves", async () => {
    const { user } = await walk();
    await user.keyboard("{ArrowDown}");
    expect(told().textContent).toBe(SECOND);
    // The press ends the keys' visit, and what was said goes with it.
    fireEvent.mouseDown(region().querySelector("li"));
    expect(told()).toBeNull();

    act(() => region().blur());
    await user.tab();
    expect(told().textContent).toBe("");
    // The keys go on from the block the mouse was pressed in.
    await user.keyboard("{ArrowDown}");
    expect(told().textContent).toBe("Shard it");
  });

  it("goes on from the inner item of a list in a list when the mouse was pressed in it, not from the item around it", async () => {
    // Four places: the outer item's own words, then the two inner items, then the paragraph.
    const nested = [
      '<ul data-sourcepos="1:1-3:10"><li data-sourcepos="1:1-3:10">Outer one',
      '<ul data-sourcepos="2:3-3:10"><li data-sourcepos="2:3-2:11">Inner a</li><li data-sourcepos="3:3-3:11">Inner b</li></ul></li></ul>',
      '<p data-sourcepos="5:1-5:9">After it</p>',
    ].join("");
    const { user } = await walk(nested);

    fireEvent.mouseDown(region().querySelectorAll("li li")[1]);
    // The press gave the keys back to the page: this is the keyboard's next visit.
    act(() => region().blur());
    await user.tab();
    await user.keyboard("{ArrowDown}");

    expect(told().textContent).toBe("After it");
  });

  it("keeps its region while the menu the keys opened has the keyboard, and says nothing when the keyboard is back in the note", async () => {
    const { user } = await walk();
    await user.keyboard("{ArrowDown}{Enter}");
    await wait();
    expect(screen.getByRole("button", { name: "Riddle this" })).toHaveFocus();
    expect(told().textContent).toBe("");

    await user.keyboard("{Escape}");
    expect(region()).toHaveFocus();
    expect(told().textContent).toBe("");
  });
});
