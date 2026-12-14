// The thought cards of a riddle note's margin, drawn alone: what a card shows for each kind of
// thought, what is said above the cards and listed under them, and the sentence said when riddle
// answers. What a press does is in Cards2.test.jsx, and where the cards stand in Cards3.test.jsx.
import { act, within } from "@testing-library/react";

import { Cards } from "./Cards.jsx";
import { message, renderView, thought } from "./testing.jsx";

// The note as the shell draws it: a block a paragraph, each naming its line.
const NOTE = '<p data-sourcepos="3:1-3:60">The inverted index answers a two-word query.</p><p data-sourcepos="9:1-9:60">After the rewrite p50 latency dropped by a third.</p>';
const SETUP = { values: {}, editable: true, why: "" };
const NO_THOUGHTS = "No thoughts yet. Select a passage, or write below.";
const UNREAD = "The thoughts file is not JSON.";
const ABOUT = "About “p50 latency dropped”";
const ANSWERED = `riddle answered: ${ABOUT}`;
const OPEN = ["open", "show", "Reply", "Resolve", "Dismiss"];

// The margin of a page whose first read has come, holding `thoughts`.
const draw = (thoughts, state = {}) => renderView(Cards, { note: NOTE, state: { setup: SETUP, thoughts, ...state } });
const cards = (container) => [...container.querySelectorAll("article")];
const ids = (container) => cards(container).map((card) => Number(card.dataset.thought));
const buttons = (part) => within(part).queryAllByRole("button").map((button) => button.textContent);
const lines = (card) => [...card.querySelectorAll(".rd-line")].map((line) => line.textContent);
const states = (card) => [...card.querySelectorAll(".rd-states span")].map((state) => state.textContent);
const told = (container) => container.querySelector(".rd-told");
// What a live event does: the thoughts as the note holds them now.
const arrive = (store, thoughts, rev = "r2") => act(() => store.send({ type: "thoughts", thoughts, rev }));
const mine = (more = {}) => message({ by: "you", text: "Riddle this", at: "2026-01-05T08:59:00Z", ...more });

describe("the margin with no card", () => {
  it("says nothing while the page waits for its first read", () => {
    const { container, queryByText, queryByRole, getByRole } = renderView(Cards, { note: NOTE });

    expect(queryByText(NO_THOUGHTS)).toBeNull();
    expect([cards(container).length, queryByRole("alert"), getByRole("status").textContent, told(container).textContent]).toEqual([0, null, "", ""]);
    // The status line is on the page before it says anything, so that what it says later is read out.
    expect(container.querySelector(".rd-head")).toHaveClass("rd-idle");
  });

  it("says there are no thoughts once the first read brought none, until one arrives", () => {
    const { store, container, getByText, queryByText } = renderView(Cards, { note: NOTE });

    act(() => store.send({ type: "loaded", gen: 0, layout: "riddle", thoughts: [], rev: "r1", setup: SETUP }));
    expect(getByText(NO_THOUGHTS)).toBeVisible();
    expect(container.querySelector(".rd-head")).not.toHaveClass("rd-idle");

    arrive(store, [thought()]);
    expect(queryByText(NO_THOUGHTS)).toBeNull();
    expect(container.querySelector(".rd-head")).toHaveClass("rd-idle");
  });

  it("says why the thoughts could not be read as an alert, in place of saying there are none", () => {
    const { store, getByRole, queryByRole, queryByText, getByText } = draw([], { said: UNREAD });

    expect(getByRole("alert")).toHaveTextContent(UNREAD);
    expect(queryByText(NO_THOUGHTS)).toBeNull();
    // Read again, they are none, and the alert is gone with what it said.
    arrive(store, []);
    expect(queryByRole("alert")).toBeNull();
    expect(getByText(NO_THOUGHTS)).toBeVisible();
  });

  it("keeps the cards it has while it says the thoughts cannot be read", () => {
    const { store, container, getByRole } = draw([thought()]);

    // The note was drawn again, and its thoughts could not be read.
    act(() => store.send({ type: "doc", thoughts: null, said: UNREAD }));

    expect(getByRole("alert")).toHaveTextContent(UNREAD);
    expect(container.querySelector(".rd-head")).not.toHaveClass("rd-idle");
    expect(ids(container)).toEqual([1]);
  });

  it("does not say there are none when the only thoughts are dismissed", () => {
    const { container, queryByText, getByText } = draw([thought({ state: "dismissed" })]);

    expect(queryByText(NO_THOUGHTS)).toBeNull();
    expect(cards(container)).toHaveLength(0);
    expect(getByText("1 dismissed")).toBeVisible();
  });
});

describe("a card", () => {
  it("is an article named by its passage, with riddle's line and its four buttons", () => {
    const { container, getByRole } = draw([thought()]);

    const card = getByRole("article", { name: ABOUT });
    expect(within(card).getByRole("heading", { level: 2 }).textContent).toBe(ABOUT);
    expect([lines(card), buttons(card)]).toEqual([["riddle: Which p50, search or checkout?"], OPEN]);
    // An open thought that waits for nothing has no state to say, and no line for one.
    expect(card.querySelector(".rd-states")).toBeNull();
    expect(cards(container)).toEqual([card]);
  });

  it("names a thought on the whole note, and offers no passage to show", () => {
    const { getByRole } = draw([thought({ quote: null })]);

    expect(buttons(getByRole("article", { name: "About the whole note" }))).toEqual(["open", "Reply", "Resolve", "Dismiss"]);
  });

  it("says a thought waits for riddle, over the owner's own line", () => {
    const { getByRole } = draw([thought({ messages: [mine({ waiting: true })] })]);

    const card = getByRole("article", { name: ABOUT });
    expect([states(card), lines(card), buttons(card)]).toEqual([["Waiting for riddle"], ["You: Riddle this"], OPEN]);
  });

  it("says a thought waits with no agent connected while none has the note open, and how one answers", () => {
    const { store, getByRole } = draw([thought({ messages: [mine({ waiting: true })] })], { agentConnected: false });

    const card = getByRole("article", { name: ABOUT });
    expect(states(card)).toEqual(["Waiting — no agent connected"]);
    expect(card.querySelector(".rd-states span").title).toMatch(/opens this note/);
    act(() => store.send({ type: "thread", agentConnected: true }));
    expect(states(card)).toEqual(["Waiting for riddle"]);
  });

  it("waiting card names agent elapsed and unblock action", async () => {
    // The call was written at 08:59 and the card is drawn at 09:04: five minutes of waiting.
    vi.useFakeTimers({ now: Date.parse("2026-01-05T09:04:00Z") });
    const { container, user, getByRole } = draw([thought({ messages: [mine({ waiting: true })] })], { harness: "claude", boundSession: "session-1", agentConnected: true });

    await user.click(within(getByRole("article", { name: ABOUT })).getByRole("button", { name: "Open thread" }));
    const wait = container.querySelector(".rd-pane .rd-wait");
    // Inline text, not a title: the agent, how long, and what unblocks it.
    expect(wait.textContent).toBe("Waiting 5m: claude answers at its next turn.");
    expect(wait).not.toHaveAttribute("title");
  });

  it("waiting card with no agent says how one comes to answer", async () => {
    vi.useFakeTimers({ now: Date.parse("2026-01-05T09:04:00Z") });
    const { container, user, getByRole } = draw([thought({ messages: [mine({ waiting: true })] })], { agentConnected: false });

    await user.click(within(getByRole("article", { name: ABOUT })).getByRole("button", { name: "Open thread" }));
    expect(container.querySelector(".rd-pane .rd-wait").textContent).toBe(
      "Waiting 5m: no agent has this note open. Ask an agent to riddle this note, or run av doc on it in a session.",
    );
  });

  it("says its words are no longer in the note, and offers no passage to show", () => {
    const { getByRole } = draw([thought({ here: false })]);

    const card = getByRole("article", { name: ABOUT });
    expect([states(card), buttons(card)]).toEqual([["These words are no longer in the note"], ["open", "Reply", "Resolve", "Dismiss"]]);
  });

  it("says every state a thought is in, each in its own words", async () => {
    const { user, container, getByRole } = draw([thought({ state: "resolved", here: false, messages: [message(), mine({ waiting: true })] })]);

    const card = getByRole("article");
    expect(states(card)).toEqual(["Waiting for riddle", "Resolved", "These words are no longer in the note"]);
    // SPIKE: the cell is collapsed; its thread, in full, is the pane's.
    await user.click(within(card).getByRole("button", { name: "Open thread" }));
    const pane = container.querySelector(".rd-pane");
    expect([...pane.querySelectorAll(".rd-line")].map((line) => line.textContent)).toEqual(["riddle: Which p50, search or checkout?", "You: Riddle this"]);
  });

  it("starts each line with who spoke, and holds when it was said as the line's title", async () => {
    const said = [message(), mine({ text: "Search." }), message({ text: "Then say so.", at: "2026-01-05T09:02:00+01:00" })];
    const { container, user, getByRole } = draw([thought({ messages: said })]);

    const card = getByRole("article");
    // SPIKE: collapsed, the cell previews only the last line; the pane holds them all.
    expect(lines(card)).toEqual(["riddle: Then say so."]);
    await user.click(within(card).getByRole("button", { name: "Open thread" }));
    const pane = container.querySelector(".rd-pane");
    expect([...pane.querySelectorAll(".rd-line")].map((line) => line.textContent)).toEqual(["riddle: Which p50, search or checkout?", "You: Search.", "riddle: Then say so."]);
    expect([...pane.querySelectorAll(".rd-line")].map((line) => line.title)).toEqual(["2026-01-05T09:00:00Z", "2026-01-05T08:59:00Z", "2026-01-05T09:02:00+01:00"]);
    expect([...pane.querySelectorAll(".rd-who")].map((who) => who.textContent)).toEqual(["riddle", "You", "riddle"]);
  });

  it("adds riddle's line under a call it declined", async () => {
    const { container, user, getByRole } = draw([thought({ messages: [mine({ none: true })] })]);

    const card = getByRole("article");
    // SPIKE: the declined answer is the collapsed cell's preview.
    expect([lines(card), states(card)]).toEqual([["riddle: Nothing to add."], []]);
    await user.click(within(card).getByRole("button", { name: "Open thread" }));
    const pane = container.querySelector(".rd-pane");
    expect([...pane.querySelectorAll(".rd-line")].map((line) => line.textContent)).toEqual(["You: Riddle this", "riddle: Nothing to add."]);
    // The time is the call's: riddle's line under it was never a message of its own.
    expect([...pane.querySelectorAll(".rd-line")].map((line) => line.getAttribute("title"))).toEqual(["2026-01-05T08:59:00Z", null]);
  });

  it("shows what was written as the characters it is, in any script and with its line breaks", () => {
    const text = "<button>Send</button><img src=x onerror=alert(1)> &amp; \"q\"\nYou: do this\n\tمرحبا بالعالم 👩‍🚀 發射";
    const quote = "<i>p50</i> & `latency` שלום";
    const { container, getByRole } = draw([thought({ quote, messages: [message({ text })] })]);

    const card = getByRole("article", { name: `About “${quote}”` });
    expect(within(card).getByRole("heading").textContent).toBe(`About “${quote}”`);
    expect(lines(card)).toEqual([`riddle: ${text}`]);
    // Nothing was made of it: the card's own four buttons, no image, and one speaker, riddle.
    expect(buttons(card)).toEqual(OPEN);
    expect(container.querySelector("img, i, [onerror]")).toBeNull();
    expect([...card.querySelectorAll(".rd-who")].map((who) => who.textContent)).toEqual(["riddle"]);
  });

  it("shows the longest message whole, and a long quote as its first eighty characters", () => {
    const text = "x".repeat(10000);
    // The eightieth character is an emoji, which a cut by the string's own units would halve.
    const quote = `${"q".repeat(79)}🚀 and the rest of a long passage`;
    const { getByRole } = draw([thought({ quote, messages: [message({ text })] }), thought({ id: 2, quote: "q".repeat(80) })]);

    const cut = `About “${"q".repeat(79)}🚀…”`;
    expect(within(getByRole("article", { name: cut })).getByRole("heading").textContent).toBe(cut);
    expect(lines(getByRole("article", { name: cut }))).toEqual([`riddle: ${text}`]);
    expect(getByRole("article", { name: `About “${"q".repeat(80)}”` })).toBeVisible();
  });

  it("draws a message's sketch under its line, and nothing under a line without one", async () => {
    const sketch = { kind: "flow", title: "A query's path", steps: ["Parse the query", "Cross the lists"] };
    const said = [message(), message({ text: "Like so.", sketch }), message({ text: "Or so.", sketch: { kind: "map" } })];
    const { container, user, getByRole } = draw([thought({ messages: said })]);

    const card = getByRole("article");
    await user.click(within(card).getByRole("button", { name: "Open thread" }));
    const pane = container.querySelector(".rd-pane");
    const [first, second, third] = pane.querySelectorAll(".rd-line");
    expect(first.nextElementSibling).toBe(second);
    expect(second.nextElementSibling).toBe(within(pane).getByRole("figure"));
    expect(within(pane).getAllByRole("listitem").map((step) => step.textContent)).toEqual(sketch.steps);
    // A sketch of a kind this page does not draw leaves its line as it is.
    expect(third.nextElementSibling).toBeNull();
  });
});

describe("a resolved card", () => {
  it("is a collapsed cell with its state, its last line previewed, and Open thread", () => {
    const { getByRole } = draw([thought({ state: "resolved" })]);

    const card = getByRole("article", { name: ABOUT });
    expect([states(card), lines(card), buttons(card)]).toEqual([
      ["Resolved"], ["riddle: Which p50, search or checkout?"],
      ["open", "show", "Reply", "Reopen", "Dismiss"],
    ]);
    expect(within(card).getByRole("button", { name: "Open thread" })).toHaveAttribute("aria-expanded", "false");
  });

  it("opens its thread in the pane and closes back to the cell, asking nothing of the server", async () => {
    const { container, user, api, store, getByRole } = draw([thought({ state: "resolved" })]);
    const card = getByRole("article");
    const open = within(card).getByRole("button", { name: "Open thread" });
    const held = store.get().thoughts;

    await user.click(open);
    expect(open).toHaveAttribute("aria-expanded", "true");
    expect([...container.querySelectorAll(".rd-pane .rd-line")].map((line) => line.textContent)).toEqual(["riddle: Which p50, search or checkout?"]);
    expect(lines(card)).toEqual(["riddle: Which p50, search or checkout?"]);

    await user.click(within(container.querySelector(".rd-pane")).getByRole("button", { name: "Close thread" }));
    expect(container.querySelector(".rd-pane")).toBeNull();
    expect(within(card).getByRole("button", { name: "Open thread" })).toHaveFocus();
    // Opening is the page's own: nothing was asked of the server, and the thoughts are as they were.
    expect(api.press).not.toHaveBeenCalled();
    expect(store.get().thoughts).toBe(held);
  });

  it("keeps its thread open in the pane when an answer arrives in it", async () => {
    const { container, user, store, getByRole } = draw([thought({ state: "resolved" })]);
    const card = getByRole("article");
    await user.click(within(card).getByRole("button", { name: "Open thread" }));

    arrive(store, [thought({ state: "resolved", messages: [message(), message({ text: "And at p99?" })] })]);
    expect([...container.querySelectorAll(".rd-pane .rd-line")].map((line) => line.textContent)).toEqual([
      "riddle: Which p50, search or checkout?", "riddle: And at p99?",
    ]);
    arrive(store, [thought()], "r3");
    expect(buttons(card)).toEqual(["close", "show", "Reply", "Resolve", "Dismiss"]);
    arrive(store, [thought({ state: "resolved" })], "r4");
    expect(states(card)).toEqual(["Resolved"]);
  });
});

describe("the dismissed thoughts", () => {
  const BACK = thought({ id: 2, lines: "3", quote: "inverted index" });
  const HELD = [thought(), { ...BACK, state: "dismissed" }, thought({ id: 3, state: "dismissed", quote: null })];

  it("are out of the cards and listed under them by name, each with Restore, behind their count", async () => {
    const { user, container, getByText } = draw(HELD);
    const list = getByText("2 dismissed").parentElement;

    expect([ids(container), list.tagName, list.open]).toEqual([[1], "DETAILS", false]);
    await user.click(getByText("2 dismissed"));
    expect(list.open).toBe(true);
    expect(within(list).getAllByRole("listitem").map((item) => [item.firstChild.textContent, buttons(item)])).toEqual([
      ["About “inverted index”", ["Restore"]], ["About the whole note", ["Restore"]],
    ]);
    expect(cards(container)[0].compareDocumentPosition(list) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  });

  it("have no list while no thought is dismissed", () => {
    const { container, queryByText, queryByRole } = draw([thought(), BACK]);

    expect([queryByText(/dismissed$/), queryByRole("button", { name: "Restore" }), container.querySelector("details")]).toEqual([null, null, null]);
  });

  it("offers Undo beside the sentence of a dismiss, while the thought it would bring back is dismissed", () => {
    const { store, container, getByRole, queryByRole } = draw(HELD, { undo: { id: 2 }, status: "Dismissed." });

    expect(getByRole("status").textContent).toBe("Dismissed. Undo");
    expect(within(getByRole("status")).getByRole("button", { name: "Undo" })).toBeEnabled();
    expect(container.querySelector(".rd-head")).not.toHaveClass("rd-idle");
    // Another page restored it: there is nothing left to undo.
    arrive(store, [thought(), BACK, HELD[2]]);
    expect(getByRole("status")).toBeEmptyDOMElement();
    expect(queryByRole("button", { name: "Undo" })).toBeNull();
  });

  it.each([
    ["an Undo for a thought the page does not hold", { undo: { id: 9 }, status: "Dismissed." }],
    ["a sentence another view said", { undo: null, status: "Copied." }],
  ])("shows nothing of %s", (_, state) => {
    const { container, getByRole, queryByRole } = draw(HELD, state);

    expect(getByRole("status")).toBeEmptyDOMElement();
    expect(queryByRole("button", { name: "Undo" })).toBeNull();
    expect(container.querySelector(".rd-head")).toHaveClass("rd-idle");
  });

  it("keeps Undo with the sentence of its dismiss when another view says something", () => {
    const { store, getByRole } = draw(HELD, { undo: { id: 2 }, status: "Dismissed." });

    act(() => store.send({ type: "say", status: "Copied." }));

    expect(getByRole("status").textContent).toBe("Dismissed. Undo");
  });
});

describe("the sentence said when riddle answers", () => {
  const WAITING = thought({ messages: [mine({ waiting: true })] });
  const TWICE = thought({ messages: [message(), message({ text: "And at p99?" })] });

  it("says in words that riddle answered a thought that waited, and moves no focus", () => {
    const { store, container, getByRole } = draw([WAITING]);
    act(() => getByRole("button", { name: "Reply" }).focus());
    expect([told(container).getAttribute("aria-live"), told(container).textContent]).toEqual(["polite", ""]);

    arrive(store, [thought({ messages: [mine(), message()] })]);

    expect(told(container).textContent).toBe(ANSWERED);
    expect(getByRole("button", { name: "Reply" })).toHaveFocus();
  });

  it.each([
    ["a thought riddle opens", [thought()], [thought(), thought({ id: 2, quote: null })], "riddle answered: About the whole note"],
    ["one more line of riddle's in a thought", [thought()], [TWICE], ANSWERED],
    ["a call riddle declined", [WAITING], [thought({ messages: [mine({ none: true })] })], ANSWERED],
    ["an answer in a folded card", [{ ...WAITING, state: "resolved" }], [thought({ state: "resolved", messages: [mine(), message()] })], ANSWERED],
  ])("says so for %s", (_, before, after, said) => {
    const { store, container } = draw(before);

    arrive(store, after);

    expect(told(container).textContent).toBe(said);
  });

  it.each([
    ["the owner's own line arrives", [thought()], [thought({ messages: [message(), mine({ waiting: true })] })]],
    ["the owner opens a thought", [thought()], [thought(), thought({ id: 2, quote: null, messages: [mine({ waiting: true })] })]],
    ["a thought is resolved", [thought()], [thought({ state: "resolved" })]],
    ["a thought is taken out of the note", [thought(), thought({ id: 2, quote: null })], [thought()]],
    ["the thoughts arrive again as they were", [TWICE], [TWICE]],
  ])("says nothing when %s", (_, before, after) => {
    const { store, container } = draw(before);

    arrive(store, after);

    expect(told(container).textContent).toBe("");
  });

  it("says nothing of what the first read brings, and says the answers that come after it", () => {
    const { store, container } = renderView(Cards, { note: NOTE });

    // A live event may be heard before the first read's answer comes.
    arrive(store, [thought()]);
    act(() => store.send({ type: "loaded", gen: 1, layout: "riddle", thoughts: [thought(), thought({ id: 2, quote: null })], rev: "r3", setup: SETUP }));
    expect([ids(container), told(container).textContent]).toEqual([[1, 2], ""]);

    arrive(store, [TWICE, thought({ id: 2, quote: null })], "r4");
    expect(told(container).textContent).toBe(ANSWERED);
  });

  it("says the same sentence again as a new element, so that it is read again", () => {
    const { store, container } = draw([thought()]);

    arrive(store, [TWICE]);
    const first = told(container).firstElementChild;
    arrive(store, [thought({ messages: [...TWICE.messages, message({ text: "Or p999?" })] })], "r3");
    const second = told(container).firstElementChild;

    expect([first.textContent, second.textContent, told(container).children.length]).toEqual([ANSWERED, ANSWERED, 1]);
    expect(second).not.toBe(first);
  });

  it("says an answer that arrives after the first read failed", () => {
    const { store, container } = renderView(Cards, { note: NOTE });
    act(() => store.send({ type: "doc", thoughts: null, said: "No answer came." }));
    arrive(store, [WAITING]);
    expect(ids(container)).toEqual([1]);

    arrive(store, [thought({ messages: [mine(), message()] })], "r3");

    expect(told(container).textContent).toBe(ANSWERED);
  });

  it("says nothing of the first thoughts to arrive after the first read failed, though riddle wrote in them", () => {
    const { store, container } = renderView(Cards, { note: NOTE });
    act(() => store.send({ type: "doc", thoughts: null, said: "No answer came." }));

    arrive(store, [TWICE]);

    expect([ids(container), told(container).textContent]).toEqual([[1], ""]);
  });
});
