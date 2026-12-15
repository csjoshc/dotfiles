// SPIKE (Thread A, issue #1212): collapsed thread cells, the thread pane beside the note, its
// composer, keyboard-first navigation, a reply surfacing a resolved cell, and a second comment
// on a passage joining the thought already open on it. The settled card behaviour is in
// Cards.test.jsx through Cards6.test.jsx; this file holds only what the spike changes.
import { act, fireEvent, screen, within } from "@testing-library/react";

import { Bar } from "./Bar.jsx";
import { Cards } from "./Cards.jsx";
import { Menu } from "./Menu.jsx";
import { thoughtInk } from "./page.jsx";
import { message, renderView, thought } from "./testing.jsx";

const NOTE = '<p data-sourcepos="3:1-3:60">The inverted index answers a two-word query.</p><p data-sourcepos="9:1-9:60">After the rewrite p50 latency dropped by a third.</p>';
const SETUP = { values: {}, editable: true, why: "" };
const ABOUT = "About “p50 latency dropped”";
const FIRST = thought({ id: 1, lines: "3", quote: "inverted index", messages: [message({ text: "Inverted how?" })] });
const SECOND = thought({ id: 2, lines: "9", quote: "p50 latency dropped" });
const PASSAGE = { kind: "passage", quote: "p50 latency dropped", prefix: "The ", suffix: " by 40%", lines: "9" };

const draw = (thoughts, state = {}, api = {}) => renderView(Cards, { note: NOTE, state: { setup: SETUP, thoughts, ...state }, api });
const cardsOf = (container) => [...container.querySelectorAll("article")];
const mine = (more = {}) => message({ by: "you", text: "Search.", at: "2026-01-05T08:59:00Z", ...more });
const arrive = (store, thoughts, rev = "r2") => act(() => store.send({ type: "thoughts", thoughts, rev }));
const paneLines = (container) => [...container.querySelectorAll(".rd-pane .rd-line")].map((line) => line.textContent);
const cellStates = (card) => [...card.querySelectorAll(".rd-states span")].map((state) => state.textContent);

describe("a collapsed cell", () => {
  it("shows the quote, the last message only, the message count and its badges, and no pane", () => {
    const held = thought({ messages: [message(), mine(), message({ text: "Then say so.", waiting: false })] });
    const { container, getByRole } = draw([held]);

    const card = getByRole("article", { name: ABOUT });
    expect(card.querySelector(".rd-about").textContent).toBe(ABOUT);
    expect([...card.querySelectorAll(".rd-line")].map((line) => line.textContent)).toEqual(["riddle: Then say so."]);
    expect(card.querySelector(".rd-meta").textContent).toBe("3 messages");
    expect(container.querySelector(".rd-pane")).toBeNull();
    expect(document.body.dataset.riddleOpen).toBe("");
  });

  it("shows a waiting badge on the cell while its thread waits", () => {
    const { getByRole } = draw([thought({ messages: [mine({ waiting: true })] })]);

    expect(cellStates(getByRole("article"))).toEqual(["Waiting for riddle"]);
  });

  it("opens its thread on a tap anywhere on the cell, touch having no hover", async () => {
    const { container, user, getByRole } = draw([SECOND]);

    await user.click(getByRole("article").querySelector(".rd-about"));

    expect(container.querySelector(".rd-pane")).not.toBeNull();
    expect(paneLines(container)).toEqual(["riddle: Which p50, search or checkout?"]);
  });
});

describe("the thread pane", () => {
  it("pins the passage header with Show passage, and closing returns focus to the cell without moving the cells", async () => {
    const { container, user, getByRole } = draw([FIRST, SECOND]);
    const before = cardsOf(container);
    const y = window.scrollY;
    const asked = vi.fn();
    document.addEventListener("rd:show", (event) => asked(event.detail), { once: true });

    await user.click(within(before[1]).getByRole("button", { name: "Open thread" }));

    const pane = container.querySelector(".rd-pane");
    expect(pane.querySelector(".rd-pane-head h2").textContent).toBe(ABOUT);
    expect(cardsOf(container)).toEqual(before);
    expect(window.scrollY).toBe(y);
    expect(document.body.dataset.riddleOpen).toBe("2");

    await user.click(within(pane).getByRole("button", { name: "Show passage" }));
    expect(asked.mock.calls).toEqual([[{ id: 2 }]]);

    await user.click(within(pane).getByRole("button", { name: "Close thread" }));
    expect(container.querySelector(".rd-pane")).toBeNull();
    expect(cardsOf(container)).toEqual(before);
    expect(within(before[1]).getByRole("button", { name: "Open thread" })).toHaveFocus();
    expect(document.body.dataset.riddleOpen).toBe("");
  });

  it("sends a reply in the pane as one reply call on that thought, and the answer lands in the same card", async () => {
    const answered = thought({ messages: [message(), mine({ text: "Checkout.", waiting: true }), message({ text: "Checkout's p50, then." })] });
    const { container, user, api, getByRole } = draw([thought()], {}, { turn: { ok: true, thoughts: [answered], rev: "r2" } });
    const card = getByRole("article");

    await user.click(within(card).getByRole("button", { name: "Reply" }));
    await user.type(container.querySelector("#rd-pane-field"), "Checkout.");
    await user.click(within(container.querySelector(".rd-pane")).getByRole("button", { name: "Send reply" }));

    expect(api.turn.mock.calls).toHaveLength(1);
    expect(api.turn.mock.calls[0][0]).toEqual([expect.objectContaining({ call: "reply", thought: 1, text: "Checkout." })]);
    expect(api.turn.mock.calls[0][0][0].id).toMatch(/^[0-9a-f]{24}$/);
    // The same card element, its thread now holding every message in the pane.
    expect(cardsOf(container)).toEqual([card]);
    expect(paneLines(container)).toEqual([
      "riddle: Which p50, search or checkout?", "You: Checkout.", "riddle: Checkout's p50, then.",
    ]);
  });

  it("shows a reply that arrives while it is open, in the thread already on screen", async () => {
    const { container, store, user, getByRole } = draw([thought()]);
    const card = getByRole("article");
    await user.click(within(card).getByRole("button", { name: "Open thread" }));

    arrive(store, [thought({ messages: [message(), mine(), message({ text: "And at p99?" })] })]);

    expect(cardsOf(container)).toEqual([card]);
    expect(paneLines(container)).toEqual([
      "riddle: Which p50, search or checkout?", "You: Search.", "riddle: And at p99?",
    ]);
  });
});

describe("a reply landing in a resolved cell", () => {
  it("surfaces the cell with New reply and the new last line instead of folding the answer away", async () => {
    const { container, store, user, getByRole } = draw([thought({ state: "resolved" })]);
    const card = getByRole("article");
    expect(cellStates(card)).toEqual(["Resolved"]);

    arrive(store, [thought({ state: "resolved", messages: [message(), message({ text: "And at p99?" })] })]);

    expect(cellStates(card)).toEqual(["Resolved", "New reply"]);
    expect([...card.querySelectorAll(".rd-line")].map((line) => line.textContent)).toEqual(["riddle: And at p99?"]);
    expect(container.querySelector(".rd-pane")).toBeNull();

    await user.click(within(card).getByRole("button", { name: "Open thread" }));
    expect(cellStates(card)).toEqual(["Resolved"]);
    expect(paneLines(container)).toEqual(["riddle: Which p50, search or checkout?", "riddle: And at p99?"]);
  });

  it("surfaces Waiting with New reply when the owner's own reply reopens the cell elsewhere", async () => {
    const { store, getByRole } = draw([thought({ state: "resolved" })]);
    const card = getByRole("article");
    expect(cellStates(card)).toEqual(["Resolved"]);

    arrive(store, [thought({ messages: [message(), mine({ text: "Checkout.", waiting: true })] })]);

    expect(cellStates(card)).toEqual(["Waiting for riddle", "New reply"]);
    expect([...card.querySelectorAll(".rd-line")].map((line) => line.textContent)).toEqual(["You: Checkout."]);
  });

  it("unfolds a resolved cell into its pane when its Reply is pressed", async () => {
    const { container, user, getByRole } = draw([thought({ state: "resolved" })]);
    const card = getByRole("article");

    await user.click(within(card).getByRole("button", { name: "Reply" }));

    expect(container.querySelector(".rd-pane")?.dataset.thought).toBe("1");
    expect(container.querySelector("#rd-pane-field")).toHaveFocus();
  });

  it("shows a reply that lands in a closed cell in its preview, with no reload", async () => {
    const { container, store, getByRole } = draw([thought()]);
    const card = getByRole("article");

    arrive(store, [thought({ messages: [message(), message({ text: "And at p99?" })] })]);

    expect(cardsOf(container)).toEqual([card]);
    expect([...card.querySelectorAll(".rd-line")].map((line) => line.textContent)).toEqual(["riddle: And at p99?"]);
    expect(card.querySelector(".rd-meta").textContent).toBe("2 messages");
    expect(container.querySelector(".rd-pane")).toBeNull();
  });
});

describe("labels, tones and the key hint (owner feedback on the first mock)", () => {
  it("shows terse labels with their full names for a reader who hears them", async () => {
    const { container, user, getByRole } = draw([SECOND]);
    const card = getByRole("article");

    const open = within(card).getByRole("button", { name: "Open thread" });
    expect(open.textContent).toBe("open");
    const show = within(card).getByRole("button", { name: "Show passage" });
    expect(show.textContent).toBe("show");

    await user.click(open);
    expect(within(container.querySelector(".rd-pane")).getByRole("button", { name: "Close thread" }).textContent).toBe("close");
    expect(within(container.querySelector(".rd-pane")).getByRole("button", { name: "Show passage" }).textContent).toBe("show");
  });

  it("cycles each thought's tone by id, and the cell wears it", async () => {
    expect([thoughtInk(1), thoughtInk(2), thoughtInk(9), thoughtInk(33)]).toEqual([
      "var(--rd-c0)", "var(--rd-c1)", "var(--rd-c8)", "var(--rd-c0)",
    ]);

    const { container, user } = draw([FIRST, SECOND]);
    const [first, second] = cardsOf(container);
    expect([first.style.getPropertyValue("--rd-ink"), second.style.getPropertyValue("--rd-ink")]).toEqual([
      "var(--rd-c0)", "var(--rd-c1)",
    ]);

    await user.click(within(second).getByRole("button", { name: "Open thread" }));
    // The pane wears the cell's tone for the same thought, as its passage mark does.
    expect(container.querySelector(".rd-pane").style.getPropertyValue("--rd-ink")).toBe("var(--rd-c1)");
  });

  it("keeps the keyboard hint on the filter row's info button, as its tooltip, and nowhere else", () => {
    const { container, getByRole } = draw([SECOND]);

    const info = getByRole("button", { name: "Keyboard shortcuts" });
    const hint = container.querySelector("#rd-key-hint");
    expect(info).toHaveAttribute("aria-describedby", "rd-key-hint");
    expect(hint).toHaveAttribute("role", "tooltip");
    expect(hint.textContent).toBe("j/k move · Enter open · r reply · Esc close");
    // The stylesheet draws the tooltip on hover or focus only: no other part says the same words.
    expect([...container.querySelectorAll("*")].filter((el) => el !== hint && el.textContent === hint.textContent)).toEqual([]);
  });
});

describe("keyboard-first navigation", () => {
  it("moves between cells with j/k, opens with Enter on the cell, replies with r, and closes with Escape", async () => {
    const { container, user, getByRole } = draw([FIRST, SECOND]);
    const [first, second] = cardsOf(container);
    act(() => within(first).getByRole("button", { name: "Open thread" }).focus());

    await user.keyboard("j");
    expect(document.activeElement).toBe(second);
    expect(second).toHaveClass("rd-cursor");

    await user.keyboard("k");
    expect(document.activeElement).toBe(first);
    expect(first).toHaveClass("rd-cursor");

    await user.keyboard("{Enter}");
    expect(container.querySelector(".rd-pane")?.dataset.thought).toBe("1");

    await user.keyboard("{Escape}");
    expect(container.querySelector(".rd-pane")).toBeNull();
    expect(within(first).getByRole("button", { name: "Open thread" })).toHaveFocus();

    await user.keyboard("r");
    expect(container.querySelector(".rd-pane")?.dataset.thought).toBe("1");
    expect(container.querySelector("#rd-pane-field")).toHaveFocus();
    expect(getByRole("article", { name: "About “inverted index”" })).toBe(first);
  });

  it("puts the keyboard in the pane when a cell opens, and j/k moves the open thread, not the cells under it", async () => {
    const { container, user } = draw([FIRST, SECOND]);
    const [first, second] = cardsOf(container);
    act(() => within(first).getByRole("button", { name: "Open thread" }).focus());

    await user.keyboard("{Enter}");
    expect(container.querySelector(".rd-pane").dataset.thought).toBe("1");
    expect(within(container.querySelector(".rd-pane")).getByRole("button", { name: "Close thread" })).toHaveFocus();

    await user.keyboard("j");
    expect(container.querySelector(".rd-pane").dataset.thought).toBe("2");
    // The cell it moved to stands behind the pane: the keyboard never goes there.
    expect(second).not.toHaveFocus();
    expect(within(container.querySelector(".rd-pane")).getByRole("button", { name: "Close thread" })).toHaveFocus();

    await user.keyboard("k");
    expect(container.querySelector(".rd-pane").dataset.thought).toBe("1");
  });

  it("types j into the filter instead of moving, while a field has the keyboard", async () => {
    const { container, user, getByLabelText } = draw([FIRST, SECOND]);
    const filter = getByLabelText("Filter thoughts");
    act(() => filter.focus());

    await user.keyboard("j");

    expect(filter).toHaveValue("j");
    expect(container.querySelector(".rd-pane")).toBeNull();
  });
});

describe("a second comment on a passage with an open thought", () => {
  it("joins that thought as a reply from the bar, and points the bar at it", async () => {
    const drawn = renderView(Bar, { region: "rd-bar", state: { thoughts: [thought({ id: 5 })], target: PASSAGE } });
    const field = drawn.getByRole("textbox", { name: "Message" });

    await drawn.user.type(field, "Which p50?");
    await drawn.user.click(drawn.getByRole("button", { name: "Add" }));

    expect(drawn.store.get().drafts).toEqual([expect.objectContaining({ call: "reply", thought: 5, text: "Which p50?" })]);
    expect(drawn.store.get().target).toEqual({ kind: "thought", id: 5 });
  });

  it("does not join a resolved thought: a message on its passage stays a question on the passage", async () => {
    const drawn = renderView(Bar, { region: "rd-bar", state: { thoughts: [thought({ id: 5, state: "resolved" })], target: PASSAGE } });
    const field = drawn.getByRole("textbox", { name: "Message" });

    await drawn.user.type(field, "Which p50?");
    await drawn.user.click(drawn.getByRole("button", { name: "Add" }));

    expect(drawn.store.get().drafts).toEqual([expect.objectContaining({ call: "ask", quote: PASSAGE.quote })]);
  });
});

// The menu by a selection, as Menu.test.jsx draws it: fake timers, a selection, a release.
const MENU_NOTE = '<p data-sourcepos="3:1-4:20">The new search is faster because p50 latency dropped by half.</p>';
function at(words) {
  const walker = document.createTreeWalker(document.querySelector(".av-doc"), NodeFilter.SHOW_TEXT);
  for (let node = walker.nextNode(); node; node = walker.nextNode()) {
    if (node.data.includes(words)) return [node, node.data.indexOf(words)];
  }
  throw new Error(`the note does not hold: ${words}`);
}
function choose(words) {
  const [from, start] = at(words);
  const [to, end] = at(words);
  act(() => getSelection().setBaseAndExtent(from, start, to, end + words.length));
  fireEvent.mouseUp(document.querySelector(".av-doc"));
  act(() => vi.advanceTimersByTime(0));
}

describe("a second comment through the menu", () => {
  beforeEach(() => void vi.useFakeTimers());

  it("puts Ask on the thought already open on the words, and opens its pane", async () => {
    const opened = vi.fn();
    document.addEventListener("rd:open-thread", (event) => opened(event.detail), { once: true });
    const drawn = renderView(Menu, { note: MENU_NOTE, state: { thoughts: [thought({ id: 9, lines: "3-4", quote: "p50 latency dropped" })] } });
    choose("p50 latency dropped");

    await drawn.user.click(screen.getByRole("button", { name: "Ask" }));

    expect(drawn.store.get().target).toEqual({ kind: "thought", id: 9 });
    expect(opened.mock.calls).toEqual([[{ id: 9, focus: true }]]);
    expect(drawn.store.get().drafts).toEqual([]);
  });

  it("makes Riddle this a reply draft in that thought, not a second card", async () => {
    const drawn = renderView(Menu, { note: MENU_NOTE, state: { thoughts: [thought({ id: 9, lines: "3-4", quote: "p50 latency dropped" })] } });
    choose("p50 latency dropped");

    await drawn.user.click(screen.getByRole("button", { name: "Riddle this" }));

    expect(drawn.store.get().drafts).toEqual([expect.objectContaining({ call: "reply", thought: 9, text: "Riddle this" })]);
  });
});
