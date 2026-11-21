// The menu by a passage of the note, drawn alone: a passage and the text around it where a cut falls
// inside an emoji. What a selection opens and what a call makes of a passage are in Menu.test.jsx,
// the keys and where the menu stands in Menu2.test.jsx.
import { act, fireEvent, screen } from "@testing-library/react";

import { Menu } from "./Menu.jsx";
import { LIMITS, renderView } from "./testing.jsx";

const region = () => document.querySelector(".av-doc");
// The page's caps with some of a passage's changed.
const caps = (riddle) => ({ ...LIMITS, args: { riddle: { ...LIMITS.args.riddle, ...riddle } } });
// Lets the moment pass that the page waits before it reads a selection.
const wait = (time = 0) => act(() => vi.advanceTimersByTime(time));

beforeEach(() => void vi.useFakeTimers());

describe("a passage and the text around it, where a cut falls inside an emoji", () => {
  const ROCKET = "🚀";

  // Draws a note of one paragraph and selects its text from one place to another, each counted in
  // the units a string holds the text in: an emoji is two, and a place may be between them.
  function chosen(text, from, to, limits = LIMITS) {
    const drawn = renderView(Menu, { note: `<p data-sourcepos="1:1-1:99">${text}</p>`, limits });
    const words = region().querySelector("p").firstChild;
    act(() => getSelection().setBaseAndExtent(words, from, words, to));
    fireEvent.mouseUp(region());
    wait();
    return drawn;
  }

  // The passage the bar points at once Ask is pressed for that selection.
  async function asked(...selection) {
    const { user, store } = chosen(...selection);
    await user.click(screen.getByRole("button", { name: "Ask" }));
    return store.get().target;
  }

  it.each([
    ["drops the half an emoji leaves where the text before a passage is cut", `${ROCKET}${"a".repeat(59)}WORDS`, 61, { prefix: "a".repeat(59), suffix: "" }],
    ["keeps an emoji whole that ends where the text before a passage is cut", `x${ROCKET}${"a".repeat(58)}WORDS`, 61, { prefix: ROCKET + "a".repeat(58), suffix: "" }],
    ["drops the half an emoji leaves where the text after a passage is cut", `WORDS${"b".repeat(59)}${ROCKET}`, 0, { prefix: "", suffix: "b".repeat(59) }],
    ["keeps an emoji whole that ends where the text after a passage is cut", `WORDS${"b".repeat(58)}${ROCKET}x`, 0, { prefix: "", suffix: "b".repeat(58) + ROCKET }],
  ])("%s", async (_, text, from, around) => {
    // Both caps are 60, and the emoji is one unit too far from the words to be taken whole.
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

  it("opens no menu for half of an emoji alone, and says nothing", () => {
    const { store, queryByRole } = chosen(`abcd${ROCKET}`, 4, 5);
    expect([queryByRole("toolbar"), store.get().status]).toEqual([null, ""]);
  });
});
