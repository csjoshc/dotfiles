// The menu by a passage of the note, drawn alone: what a selection opens and what closes it, and what
// each of its three calls makes of the passage. The keys, the note's region and where the menu
// stands are in Menu2.test.jsx.
import { act, fireEvent, screen, within } from "@testing-library/react";

import { Menu } from "./Menu.jsx";
import { BASE, LIMITS, renderView } from "./testing.jsx";

// The note as the shell draws it: each block names its lines. Its pieces meet at a space, so the
// text is as a browser shows it though no stylesheet says here which element is a piece of a line.
const NOTE = [
  '<h1 data-sourcepos="1:1-1:12">The search</h1>',
  '<p data-sourcepos="3:1-4:20">The new search is faster because p50 latency <em>dropped</em> by half.</p>',
  '<p data-sourcepos="6:1-6:25">We could cache the index.</p>',
].join("");
const WORDS = "p50 latency dropped";
// WORDS as a call carries them: with the text on each side and the lines of their block.
const PASSAGE = { quote: WORDS, lines: "3-4", prefix: "The search The new search is faster because ", suffix: " by half. We could cache the index." };
// How long a selection made with no mouse has to be still before the page takes it.
const SETTLED = 300;

const region = () => document.querySelector(".av-doc");
const draw = (options = {}) => renderView(Menu, { note: NOTE, ...options });
// The page's caps with some of them changed: `riddle` are the caps of a passage and the text around it.
const caps = (riddle, more = {}) => ({ ...LIMITS, ...more, args: { riddle: { ...LIMITS.args.riddle, ...riddle } } });
// Lets the page's own waits pass: the moment after a release, or the time a selection has to be still.
const wait = (time) => act(() => vi.advanceTimersByTime(time));
const press = (user, name) => user.click(screen.getByRole("button", { name }));

// The text of the note that holds `words`, and where they start in it.
function at(words) {
  const walker = document.createTreeWalker(region(), NodeFilter.SHOW_TEXT);
  for (let node = walker.nextNode(); node; node = walker.nextNode()) {
    if (node.data.includes(words)) return [node, node.data.indexOf(words)];
  }
  throw new Error(`the note does not hold: ${words}`);
}

// Selects the note's text from the start of `first` to the end of `last`. No button is released.
function select(first, last = first) {
  const [from, start] = at(first);
  const [to, end] = at(last);
  act(() => getSelection().setBaseAndExtent(from, start, to, end + last.length));
}

// A release of the mouse over the note, and the moment the page waits before it reads the selection.
// Fired here and not by `user`, whose call would let that moment pass before React is looked at again.
function release() {
  fireEvent.mouseUp(region());
  wait(0);
}

// Selects words as a drag over them does: the menu is open after, when the page opens one.
function choose(first, last) {
  select(first, last);
  release();
}

// What the page shows and says once `words` are chosen: the menu's name, or null when none is open, and the status.
function after(store, words) {
  choose(words);
  return [screen.queryByRole("toolbar")?.getAttribute("aria-label") ?? null, store.get().status];
}

// A paragraph of the page that is no part of the note: after it, or before `before`.
function beside(text, before = null) {
  const words = document.body.insertBefore(document.createElement("p"), before);
  words.textContent = text;
  return words;
}

// The bar's one field, which this view finds by its id and never draws. `told` hears its input events.
function field(text = "", told = () => {}) {
  const typedIn = document.body.appendChild(document.createElement("textarea"));
  typedIn.id = "rd-field";
  typedIn.value = text;
  typedIn.addEventListener("input", (event) => told(event.bubbles, typedIn.value));
  return typedIn;
}

beforeEach(() => void vi.useFakeTimers());

describe("the menu by a selection in the note", () => {
  it("shows no menu and no place while nothing is selected", () => {
    const { container, queryByRole } = draw();
    wait(SETTLED);
    expect(queryByRole("toolbar")).toBeNull();
    expect(container).toBeEmptyDOMElement();
  });

  it("opens a toolbar of the three calls, named for the words, when a selection in the note is released", () => {
    const { store, getByRole } = draw({ state: { status: "Copied." } });
    choose("p50 latency ", "dropped");

    const calls = within(getByRole("toolbar", { name: `On: “${WORDS}”` })).getAllByRole("button");
    expect(calls).toEqual(["Riddle this", "Ask", "Draw"].map((name) => getByRole("button", { name })));
    expect(calls.map((call) => [call.className, call.type])).toEqual(Array(3).fill(["av-button rd-call", "button"]));
    // A sentence about something else is not the menu's to take away.
    expect(store.get().status).toBe("Copied.");
  });

  it("opens for a drag of the mouse over the note's words, once the button is released", async () => {
    const { user, queryByRole, getByRole } = draw();
    const paragraph = region().querySelector("p");
    await user.pointer([{ keys: "[MouseLeft>]", target: paragraph, offset: 33 }, { target: paragraph, offset: 52 }]);
    // While the button is held the selection is still being made, however long it is still.
    wait(3 * SETTLED);
    expect(queryByRole("toolbar")).toBeNull();
    release();
    expect(getByRole("toolbar", { name: `On: “${WORDS}”` })).toBeVisible();
  });

  it("opens for a drag released outside the note, once the selection is still", () => {
    const { queryByRole, getByRole } = draw();
    fireEvent.mouseDown(region().querySelector("p"));
    select("cache the index");
    // No release reaches the note: the page hears it on the document.
    fireEvent.mouseUp(beside("Below the note."));
    wait(SETTLED - 1);
    expect(queryByRole("toolbar")).toBeNull();
    wait(1);
    expect(getByRole("toolbar", { name: "On: “cache the index”" })).toBeVisible();
  });

  it("opens for a selection made with no mouse once it has been still for a moment", () => {
    const { queryByRole, getByRole } = draw();
    select("p50");
    wait(SETTLED - 1);
    // Each change of the selection starts the wait again.
    select("p50 latency");
    wait(SETTLED - 1);
    expect(queryByRole("toolbar")).toBeNull();
    wait(1);
    expect(getByRole("toolbar", { name: "On: “p50 latency”" })).toBeVisible();
  });

  it.each([
    ["a caret in the note", true, () => getSelection().collapse(...at("p50"))],
    ["a selection outside the note, though the mouse is released over the note", false, () => getSelection().selectAllChildren(beside("Words beside the note."))],
    ["a selection that began outside the note and runs into it", false, () => {
      const [text, from] = at("faster");
      getSelection().setBaseAndExtent(beside("Above the note.", region()).firstChild, 6, text, from + 6);
    }],
    ["a selection that shows no words", false, () => {
      const gap = region().appendChild(document.createTextNode("\n \n"));
      getSelection().setBaseAndExtent(gap, 0, gap, 3);
    }],
  ])("opens none for %s", (_, collapsed, selects) => {
    const { queryByRole } = draw();
    act(selects);
    release();
    wait(SETTLED);

    expect(getSelection().isCollapsed).toBe(collapsed);
    expect(queryByRole("toolbar")).toBeNull();
  });

  it.each([
    // As a triple click on the note's last block: its range ends past the note.
    ["runs past the note's end, as far as the note goes", "cache", null, { quote: "cache the index.", suffix: "", lines: "6" }],
    ["was drawn backwards past the note's start, from its first word", "faster", region, { quote: "The search The new search is ", prefix: "", lines: "1-4" }],
  ])("takes a selection that began in the note and %s", async (_, from, before, passage) => {
    const measured = vi.spyOn(Range.prototype, "getClientRects");
    const { user, store } = draw();
    act(() => getSelection().setBaseAndExtent(...at(from), beside("Not of the note.", before?.()).firstChild, 5));
    release();

    // The menu stands by what is selected of the note: the range it measures has both ends in the note.
    const { startContainer, endContainer } = measured.mock.contexts.at(-1);
    expect([startContainer, endContainer].map((end) => region().contains(end))).toEqual([true, true]);
    await press(user, "Ask");
    expect(store.get().target).toMatchObject(passage);
  });

  it("opens none for a passage one character over the cap and says to select less; the longest allowed opens and clears the sentence", () => {
    const { store } = draw({ limits: caps({ selection: 24 }) });
    const over = "This passage is over 24 characters. Select less.";

    expect(after(store, "We could cache the index.")).toEqual([null, over]);
    expect(after(store, "We could cache the index")).toEqual(["On: “We could cache the index”", ""]);
    // The longer one again: the menu that was open is not left for it.
    expect(after(store, "We could cache the index.")).toEqual([null, over]);
  });

  it("counts a passage in whole characters, as av does: five emoji fit a cap of five and six do not", () => {
    const { store } = draw({ note: `<p data-sourcepos="1:1-1:24">${"🚀".repeat(6)}</p>`, limits: caps({ selection: 5 }) });
    // Five emoji are ten of the units a string holds them in.
    expect(after(store, "🚀".repeat(5))).toEqual([`On: “${"🚀".repeat(5)}”`, ""]);
    expect(after(store, "🚀".repeat(6))).toEqual([null, "This passage is over 5 characters. Select less."]);
  });

  it("names a long passage by its first 80 characters, and never by half of one", () => {
    const { store } = draw({ note: `<p data-sourcepos="1:1-1:99">${"🚀".repeat(81)}</p>` });
    expect(after(store, "🚀".repeat(81))).toEqual([`On: “${"🚀".repeat(80)}…”`, ""]);
  });

  it.each([
    ["when the selection collapses", () => act(() => getSelection().removeAllRanges())],
    ["once a selection made outside the note is still", () => {
      act(() => getSelection().selectAllChildren(beside("Words beside the note.")));
      wait(SETTLED);
    }],
    ["on a press outside the menu, before the selection is gone", () => fireEvent.mouseDown(beside("Words beside the note."))],
    ["when the note is drawn again: its words may be gone", (store) => act(() => store.send({ type: "doc" }))],
  ])("closes %s", (_, does) => {
    const { store, queryByRole, getByRole } = draw();
    choose("p50");
    expect(getByRole("toolbar")).toBeVisible();
    does(store);

    expect(queryByRole("toolbar")).toBeNull();
  });

  it("stays open through a press on the menu, which takes neither the selection nor focus", async () => {
    const { user, getByRole } = draw();
    choose("p50");
    await user.pointer({ keys: "[MouseLeft>]", target: getByRole("button", { name: "Draw" }) });

    expect(getByRole("toolbar")).toBeVisible();
    expect(getSelection().toString()).toBe("p50");
    expect(getByRole("button", { name: "Draw" })).not.toHaveFocus();
  });

  it("closes on Esc pressed anywhere on the page, and leaves the selection and focus where they are", async () => {
    const { user, queryByRole } = draw();
    const typedIn = field();
    choose("p50");
    typedIn.focus();
    await user.keyboard("{Escape}");

    expect(queryByRole("toolbar")).toBeNull();
    expect(getSelection().toString()).toBe("p50");
    expect(typedIn).toHaveFocus();

    // A selection that was not yet still goes with it: no menu opens for it after.
    select("cache");
    await user.keyboard("{Escape}");
    wait(SETTLED);
    expect(queryByRole("toolbar")).toBeNull();
  });
});

describe("a call from the menu", () => {
  const id = expect.stringMatching(/^[0-9a-f]{24}$/);

  it("Ask points the bar at the passage, with the text around it and its lines, and goes to the field", async () => {
    const { user, store, queryByRole } = draw();
    const typedIn = field("why?");
    choose("p50 latency ", "dropped");
    await press(user, "Ask");

    expect(store.get().target).toEqual({ kind: "passage", ...PASSAGE });
    expect(typedIn).toHaveFocus();
    // What was typed is the question to come: it stays, and Ask makes no draft of its own.
    expect([typedIn.value, store.get().drafts]).toEqual(["why?", []]);
    expect([queryByRole("toolbar"), getSelection().rangeCount]).toEqual([null, 0]);
  });

  it("cuts the text around a passage to the caps the page carries, and names the lines of every block it runs over", async () => {
    const { user, store } = draw({ limits: caps({ prefix: 5, suffix: 4 }) });
    choose("dropped", "We could");
    await press(user, "Ask");

    // One space stands where two blocks meet.
    expect(store.get().target).toEqual({ kind: "passage", quote: "dropped by half. We could", prefix: "ency ", suffix: " cac", lines: "3-6" });
  });

  it("takes for a passage the text the note shows: no style or script source, nothing hidden, and a word in two pieces as one word", async () => {
    // `display: inline` is written out: no stylesheet says here that an em is a piece of a line.
    const note = [
      '<p data-sourcepos="1:1-1:9">Start un<em style="display: inline">believ</em>able',
      '<style>.x { color: currentColor }</style><script>var x = 1</script><span style="display: none">gone</span>',
      '<span style="visibility: hidden">unseen</span><template>mould</template> speed.</p>',
      '<details><summary data-sourcepos="2:1-2:9">More</summary>folded away</details><p data-sourcepos="3:1-3:4">End.</p>',
    ].join("");
    const { user, store } = draw({ note });
    choose("Start", "End.");
    await press(user, "Ask");

    expect(store.get().target).toEqual({ kind: "passage", quote: "Start unbelievable speed. More End.", prefix: "", suffix: "", lines: "1-3" });
  });

  it("shows the markup characters of a passage as text, in the menu's name and in the target", async () => {
    const written = '<b>bold</b> & "quoted" <script>x</script>';
    const { user, store, container, getByRole } = draw({ note: '<p data-sourcepos="1:1-1:40"></p>' });
    // Set as one text: the parser here splits a text at each ">", which no browser does.
    region().querySelector("p").textContent = written;
    choose(written);

    expect(getByRole("toolbar")).toHaveAccessibleName(`On: “${written}”`);
    expect(container.querySelector("b, script")).toBeNull();
    await press(user, "Ask");
    expect(store.get().target.quote).toBe(written);
  });

  it("keeps right-to-left words and emoji as they are written", async () => {
    const written = "مرحبا بالعالم 👩‍🚀 שלום";
    const { user, store, getByRole } = draw({ note: `<p dir="rtl" data-sourcepos="2:1-2:30">قبل ${written} بعد</p>` });
    choose(written);

    expect(getByRole("toolbar")).toHaveAccessibleName(`On: “${written}”`);
    await press(user, "Ask");
    expect(store.get().target).toEqual({ kind: "passage", quote: written, prefix: "قبل ", suffix: " بعد", lines: "2" });
  });

  it("never cuts the text around a passage inside an emoji", async () => {
    const { user, store } = draw({ note: `<p data-sourcepos="1:1-1:99">🚀${"a".repeat(59)}WORDS${"b".repeat(59)}🚀</p>` });
    choose("WORDS");
    await press(user, "Ask");

    const { prefix, suffix } = store.get().target;
    expect([prefix.isWellFormed(), suffix.isWellFormed()]).toEqual([true, true]);
  });

  it("Riddle this makes a draft of the passage with the button's words when nothing is typed", async () => {
    const told = vi.fn();
    const { user, store, api, queryByRole } = draw({ state: { status: "Copied." } });
    field("", told);
    choose("p50 latency ", "dropped");
    await press(user, "Riddle this");

    // A draft waits for Send: nothing is asked of the server.
    expect(store.get().drafts).toEqual([{ id, call: "challenge", text: "Riddle this", ...PASSAGE }]);
    expect(Object.values(api).flatMap((asked) => asked.mock.calls)).toEqual([]);
    // The bar still points at the whole note, and its field is neither told of anything nor gone to.
    expect(store.get().target).toEqual({ kind: "note" });
    expect(told).not.toHaveBeenCalled();
    expect(document.body).toHaveFocus();
    // A sentence about something else is not the call's to take away.
    expect(store.get().status).toBe("Copied.");
    expect([queryByRole("toolbar"), getSelection().rangeCount]).toEqual([null, 0]);
  });

  it("Draw makes a draft of what the field holds, and empties the field with an input event the bar hears", async () => {
    const told = vi.fn();
    const { user, store } = draw();
    const typedIn = field("  show <b>the</b> index 🚀\n", told);
    choose("cache the index");
    await press(user, "Draw");

    const drawing = { id, call: "draw", text: "show <b>the</b> index 🚀", quote: "cache the index", lines: "6", prefix: expect.stringMatching(/ We could $/), suffix: "." };
    expect(store.get().drafts).toEqual([drawing]);
    // One event, which rises to the bar, after the field was emptied.
    expect(told.mock.calls).toEqual([[true, ""]]);

    // The next call has nothing typed to take, and goes under an id of its own.
    choose("p50");
    await press(user, "Draw");
    expect(store.get().drafts).toEqual([drawing, { id, call: "draw", text: "Draw", quote: "p50", lines: "3-4", prefix: PASSAGE.prefix, suffix: expect.any(String) }]);
    expect(new Set(store.get().drafts.map((draft) => draft.id)).size).toBe(2);
    expect([typedIn.value, told.mock.calls.length]).toEqual(["", 1]);
  });

  it("says that a typed text is over the cap and makes no draft: the menu, the field and the selection stay; the longest allowed is taken", async () => {
    const { user, store, getByRole } = draw({ limits: caps({}, { text: 5 }) });
    const typedIn = field("🚀🚀🚀🚀🚀🚀");
    choose("p50");
    await press(user, "Draw");

    expect(store.get()).toMatchObject({ drafts: [], status: "This message is over 5 characters. Shorten it." });
    expect(typedIn.value).toBe("🚀🚀🚀🚀🚀🚀");
    expect(getByRole("toolbar")).toBeVisible();
    expect(getSelection().toString()).toBe("p50");

    // Five emoji are five characters, as av counts them.
    typedIn.value = "🚀🚀🚀🚀🚀";
    await press(user, "Riddle this");
    expect(store.get().drafts).toEqual([expect.objectContaining({ call: "challenge", text: "🚀🚀🚀🚀🚀" })]);
  });

  it("takes back the sentence about a text over the cap once a shorter one is taken", async () => {
    const { user, store } = draw({ limits: caps({}, { text: 5 }) });
    const typedIn = field("123456");
    choose("p50");
    await press(user, "Draw");
    typedIn.value = "12345";
    await press(user, "Draw");

    expect(store.get()).toMatchObject({ drafts: [{ text: "12345" }], status: "" });
  });

  it("with the turn full, says so and makes no draft: what was typed stays in the field", async () => {
    const told = vi.fn();
    const held = [{ id: "a".repeat(24), call: "chat", text: "One" }, { id: "b".repeat(24), call: "chat", text: "Two" }];
    const { user, store, queryByRole } = draw({ limits: caps({}, { requests: 2 }), state: { drafts: held } });
    const typedIn = field("show the index", told);
    choose("p50");
    await press(user, "Draw");

    expect(store.get()).toMatchObject({ drafts: held, alert: "This turn is full: it holds 2 drafts. Send them or remove one, then add this one." });
    expect([typedIn.value, told.mock.calls.length]).toEqual(["show the index", 0]);
    expect(queryByRole("toolbar")).toBeNull();
  });
});

describe("a note that is not the one the kept payload was written for", () => {
  const KEY = `av-riddle:${BASE}`;

  afterEach(() => localStorage.removeItem(KEY));

  it("moved sidecar prompts rebind", async () => {
    // The payload followed a note that moved: its id is the address it was kept under.
    localStorage.setItem(KEY, JSON.stringify({ note: "av-riddle:/p/another-note", drafts: [], text: "" }));
    const { user, getByRole, queryByRole } = draw();

    expect(getByRole("alertdialog", { name: "Drafts from another note" })).toBeVisible();
    await user.click(getByRole("button", { name: "Rebind" }));

    expect(queryByRole("alertdialog")).toBeNull();
    expect(JSON.parse(localStorage.getItem(KEY)).note).toBe(KEY);
  });

  it("attaches a payload with no note id, and asks nothing", () => {
    localStorage.setItem(KEY, JSON.stringify({ drafts: [], text: "half a question" }));
    const { queryByRole } = draw();

    expect(queryByRole("alertdialog")).toBeNull();
    expect(JSON.parse(localStorage.getItem(KEY))).toMatchObject({ note: KEY, text: "half a question" });
  });
});

describe("picking a block's words with the keys", () => {
  it("calls on the words picked one at a time, so a block over the cap is still called on", async () => {
    // One block well over the 3,000 character cap: as a whole it is refused.
    const long = "alpha ".repeat(700).trim();
    const { user, store, getByRole } = draw({ note: `<p data-sourcepos="1:1-1:9">${long}</p>` });
    await user.tab();

    await user.keyboard("{Enter}");
    expect(store.get().status).toBe("This passage is over 3,000 characters. Select less.");

    // A word at a time: one Arrow Right puts the pick on the first word, and Shift lengthens it to the second.
    await user.keyboard("{ArrowRight}{Shift>}{ArrowRight}{/Shift}{Enter}");
    expect(getByRole("toolbar")).toHaveAccessibleName("On: “alpha alpha”");
  });

  it("lengthens the pick with Shift, and moves it on a block at a time after", async () => {
    const note = '<p data-sourcepos="1:1-1:20">one two three four</p><p data-sourcepos="3:1-3:4">five</p>';
    const { user, getByRole } = draw({ note });
    await user.tab();

    await user.keyboard("{ArrowRight}{Shift>}{ArrowRight}{ArrowRight}{/Shift}{Enter}");
    expect(getByRole("toolbar")).toHaveAccessibleName("On: “one two three”");

    // A block move begins a new visit: the pick is gone, and Enter is on the whole block.
    await user.keyboard("{Escape}{ArrowDown}{Enter}");
    expect(getByRole("toolbar")).toHaveAccessibleName("On: “five”");
  });
});
