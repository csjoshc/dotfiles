// The thought cards of a riddle note's margin, drawn alone: a card, or a sketch in one, that cannot
// be drawn from what the page was sent. What a card shows is in Cards.test.jsx, what a press does in
// Cards2.test.jsx, where the cards stand in Cards3.test.jsx and a declined call in Cards4.test.jsx.
import { act, within } from "@testing-library/react";

import { Cards } from "./Cards.jsx";
import { message, renderView, thought } from "./testing.jsx";

// The note as the shell draws it: a block a paragraph, each naming its line.
const NOTE = '<p data-sourcepos="3:1-3:60">The inverted index answers a two-word query.</p><p data-sourcepos="9:1-9:60">After the rewrite p50 latency dropped by a third.</p>';
const SETUP = { values: {}, editable: true, why: "" };
const NO_CARD = "This thought could not be drawn.";
const NO_SKETCH = "This part of the thought could not be drawn.";
const OPEN = ["open", "show", "Reply", "Resolve", "Dismiss"];
const UNDRAWN = "could not be drawn";

const FIRST = thought({ id: 3, lines: "3", quote: "inverted index", messages: [message({ text: "Inverted how?" })] });
const WHOLE = thought({ id: 2, quote: null, messages: [message({ text: "What is the goal?" })] });
// A thought the server would not send: a message of it holds no text, which nothing can draw.
const BAD = thought({ messages: [message({ text: { not: "text" } })] });
const GOOD = thought({ messages: [message({ text: "Which p50?" })] });
// And one whose sketch lacks its steps.
const FLOW = { kind: "flow", title: "A query's path", steps: ["Parse the query", "Cross the lists"] };
const sketched = (sketch) => thought({ messages: [message({ text: "Its path.", sketch })] });

const draw = (thoughts) => renderView(Cards, { note: NOTE, state: { setup: SETUP, thoughts } });
const cards = (container) => [...container.querySelectorAll("article")];
const ids = (container) => cards(container).map((card) => Number(card.dataset.thought));
const lines = (card) => [...card.querySelectorAll(".rd-line")].map((line) => line.textContent);
const buttons = (part) => within(part).queryAllByRole("button").map((button) => button.textContent);
const arrive = (store, thoughts, rev) => act(() => store.send({ type: "thoughts", thoughts, rev }));
// Where each box is, by the first selector an element matches: nothing is laid out here.
const measured = (boxes) => vi.spyOn(Element.prototype, "getBoundingClientRect").mockImplementation(function measure() {
  const { top = 0, height = 0 } = Object.entries(boxes).find(([selector]) => this.matches(selector))?.[1] ?? {};
  return { top, height, bottom: top + height, left: 0, right: 0, width: 0 };
});

const PASSAGES = { "[data-sourcepos^='3:']": { top: 150 }, "[data-sourcepos^='9:']": { top: 400 } };

beforeEach(() => {
  // React writes each error a part of the page raised to the console: not into the test's output.
  vi.spyOn(console, "error").mockImplementation(() => {});
  // The passage on line 3 stands above the one on line 9, so the cards are in that order.
  measured(PASSAGES);
});

describe("a card that cannot be drawn", () => {
  it("says so in its own place among the cards, and the cards around it show and work", async () => {
    const { user, api, container } = draw([FIRST, BAD, WHOLE]);

    const [whole, first, undrawn] = cards(container);
    expect(ids(container)).toEqual([2, 3, 1]);
    expect([lines(first), undrawn.textContent, lines(whole)]).toEqual([["riddle: Inverted how?"], NO_CARD, ["riddle: What is the goal?"]]);
    expect(within(undrawn).getByRole("alert")).toHaveTextContent(NO_CARD);
    expect([buttons(first), buttons(undrawn), buttons(whole)]).toEqual([OPEN, [], ["open", "Reply", "Resolve", "Dismiss"]]);
    await user.click(within(whole).getByRole("button", { name: "Resolve" }));
    expect(api.press).toHaveBeenCalledWith(2, "resolve");
  });

  it("stands beside its passage on a wide window, as its card would", () => {
    measured({ ".av-doc": { top: 100, height: 900 }, ...PASSAGES, ".rd-card": { height: 80 } });

    const { container } = draw([FIRST, BAD, WHOLE]);

    // The card on the whole note at the note's top, the first card under it, and this one at its passage.
    expect(cards(container).map((card) => card.style.top)).toEqual(["100px", "180px", "400px"]);
  });

  it("is gone with its thought, and the thought shows when it comes back as one that can be drawn", () => {
    const { store, container, queryByText } = draw([FIRST, BAD, WHOLE]);
    expect(queryByText(NO_CARD)).not.toBeNull();

    arrive(store, [FIRST, WHOLE], "r2");
    expect([ids(container), queryByText(NO_CARD), container.textContent.includes(UNDRAWN)]).toEqual([[2, 3], null, false]);

    arrive(store, [FIRST, GOOD, WHOLE], "r3");
    expect(ids(container)).toEqual([2, 3, 1]);
    expect([lines(cards(container)[2]), buttons(cards(container)[2]), queryByText(NO_CARD)]).toEqual([["riddle: Which p50?"], OPEN, null]);
  });

  it("is tried again when its thought arrives anew, and shows once it can be drawn", () => {
    const { store, container, queryAllByText } = draw([FIRST, BAD]);
    const first = cards(container)[0];

    // Another thought changed and this one is as it was: tried again, and said again.
    arrive(store, [{ ...FIRST, state: "resolved" }, BAD], "r2");
    expect([ids(container), queryAllByText(NO_CARD).length]).toEqual([[3, 1], 1]);
    // The card beside it was not drawn anew for that.
    expect(cards(container)[0]).toBe(first);

    arrive(store, [{ ...FIRST, state: "resolved" }, GOOD], "r3");
    expect([lines(cards(container)[1]), queryAllByText(NO_CARD).length]).toEqual([["riddle: Which p50?"], 0]);
    expect(cards(container)[0]).toBe(first);
  });

  it("takes the place of a card that could be drawn until its thought changed", () => {
    const { store, container } = draw([FIRST, GOOD]);
    expect(lines(cards(container)[1])).toEqual(["riddle: Which p50?"]);

    arrive(store, [FIRST, BAD], "r2");

    expect([ids(container), cards(container).map((card) => card.textContent.includes(UNDRAWN))]).toEqual([[3, 1], [false, true]]);
  });
});

describe("a sketch that cannot be drawn", () => {
  it("says so in its place in its thread pane, whose cell and buttons show, as the other cards do", async () => {
    const { container, user } = draw([FIRST, sketched({ kind: "flow" }), { ...WHOLE, messages: [message({ text: "Its path.", sketch: FLOW })] }]);

    const [whole, first, card] = cards(container);
    expect(ids(container)).toEqual([2, 3, 1]);
    // SPIKE: the sketch is in the pane; the cell previews the line alone.
    expect([lines(first), lines(card), buttons(card)]).toEqual([["riddle: Inverted how?"], ["riddle: Its path."], OPEN]);
    await user.click(within(card).getByRole("button", { name: "Open thread" }));
    const pane = container.querySelector(".rd-pane");
    expect(within(pane).getByRole("alert")).toHaveTextContent(NO_SKETCH);
    expect(container.textContent).not.toContain(NO_CARD);
    // The sketch of another card is drawn, in its own pane.
    await user.click(within(whole).getByRole("button", { name: "Open thread" }));
    expect([...container.querySelectorAll(".rd-pane .rd-flow li")].map((step) => step.textContent)).toEqual(FLOW.steps);
  });

  it("is drawn once its thought arrives with a sketch that can be", async () => {
    const { store, container, user, queryByText } = draw([sketched({ kind: "flow" })]);
    const card = cards(container)[0];
    await user.click(within(card).getByRole("button", { name: "Open thread" }));
    expect(queryByText(NO_SKETCH)).not.toBeNull();

    arrive(store, [sketched(FLOW)], "r2");

    expect(cards(container)[0]).toBe(card);
    expect([queryByText(NO_SKETCH), [...container.querySelectorAll(".rd-pane .rd-flow li")].map((step) => step.textContent)]).toEqual([null, FLOW.steps]);
  });
});
