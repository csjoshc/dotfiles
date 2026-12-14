// The thought cards of a riddle note's margin, drawn alone: which clicks of a double click are a
// press. A browser counts a click that follows another at once and at the same place as the second
// of a run (its `detail` is 2), whatever stands under the pointer by then. What a press asks of the
// server and makes of its answer is in Cards2.test.jsx.
import { act, fireEvent, within } from "@testing-library/react";

import { Cards } from "./Cards.jsx";
import { message, renderView, thought } from "./testing.jsx";

// The note as the shell draws it: a block a paragraph, each naming its line.
const NOTE = '<p data-sourcepos="3:1-3:60">The inverted index answers a two-word query.</p><p data-sourcepos="9:1-9:60">After the rewrite p50 latency dropped by a third.</p>';
const SETUP = { values: {}, editable: true, why: "" };
const REFUSAL = { ok: false, kind: "invalid", said: "There is no thought 1." };
const OPEN = thought();
const RESOLVED = thought({ state: "resolved" });
const DISMISSED = thought({ state: "dismissed" });
const WHOLE = thought({ id: 2, quote: null });
const GONE = thought({ id: 3, state: "dismissed", quote: null });

const draw = (state, press) => renderView(Cards, { note: NOTE, state: { setup: SETUP, ...state }, api: { press } });
const cards = (container) => [...container.querySelectorAll("article")];
const ids = (container) => cards(container).map((card) => Number(card.dataset.thought));
const named = (part, name) => within(part).getByRole("button", { name });
// A click of the pointer as the page gets it: `count` is how the browser counts it, 1 for a click
// of its own and 2 for the second click of a double click. What it asked for is answered after it.
const click = (button, count = 1) => act(async () => { fireEvent.click(button, { detail: count }); });
// The server's answer to each press, by the state it leaves thought 1 in.
const LEAVES = { resolve: RESOLVED, reopen: OPEN, dismiss: DISMISSED, restore: OPEN };
const answers = (...others) => vi.fn(async (_, act) => ({ ok: true, thoughts: [LEAVES[act], ...others], rev: act }));

describe("the second click of a double click, on a button the first click moved under the pointer", () => {
  it("dismisses no second card: Dismiss took its card away and the next card's Dismiss stands there", async () => {
    const drawn = draw({ thoughts: [OPEN, WHOLE] }, { ok: true, thoughts: [DISMISSED, WHOLE], rev: "r2" });
    const [first, second] = cards(drawn.container);

    // A double click as a hand makes it: the answer to its first click is in before its second.
    await drawn.user.pointer([{ keys: "[MouseLeft]", target: named(first, "Dismiss") }, { keys: "[MouseLeft]", target: named(second, "Dismiss") }]);

    expect([ids(drawn.container), drawn.api.press.mock.calls]).toEqual([[2], [[1, "dismiss"]]]);
    // Nor does a third click of the run.
    await click(named(second, "Dismiss"), 3);
    expect(drawn.api.press).toHaveBeenCalledTimes(1);
  });

  it("restores no second thought: Restore took its row away and the next row's Restore stands there", async () => {
    const drawn = draw({ thoughts: [DISMISSED, GONE] }, answers(GONE));
    await drawn.user.click(drawn.getByText("2 dismissed"));
    const [first, second] = drawn.getAllByRole("button", { name: "Restore" });

    await click(first);
    await click(second, 2);

    expect([ids(drawn.container), drawn.api.press.mock.calls]).toEqual([[1], [[1, "restore"]]]);
  });

  it("presses no other button of the same thought: the Undo a dismiss brought, a button of the card Undo brought back", async () => {
    const drawn = draw({ thoughts: [OPEN] }, answers());

    await click(drawn.getByRole("button", { name: "Dismiss" }));
    await click(drawn.getByRole("button", { name: "Undo" }), 2);
    expect([ids(drawn.container), drawn.api.press.mock.calls]).toEqual([[], [[1, "dismiss"]]]);

    await click(drawn.getByRole("button", { name: "Undo" }));
    await click(drawn.getByRole("button", { name: "Resolve" }), 2);
    await click(drawn.getByRole("button", { name: "Dismiss" }), 3);
    expect([ids(drawn.container), drawn.api.press.mock.calls]).toEqual([[1], [[1, "dismiss"], [1, "restore"]]]);
  });

  it.each([
    ["Open thread, which opens a card's pane", [RESOLVED, WHOLE], "Open thread"],
    ["Hide, which puts the card of a declined call away", [thought({ state: "dismissed", messages: [message({ by: "you", text: "Draw", none: true })] }), WHOLE], "Hide"],
  ])("presses nothing when the first click was on %s", async (_, thoughts, name) => {
    const drawn = draw({ thoughts, shown: [1] }, answers(WHOLE));
    const [first, second] = cards(drawn.container);

    await click(named(first, name));
    await click(named(second, "Dismiss"), 2);

    expect(drawn.api.press).not.toHaveBeenCalled();
  });

  it("presses nothing when the click before it was elsewhere on the page, though a press of this button came before that", async () => {
    const drawn = draw({ thoughts: [OPEN] }, REFUSAL);
    const resolve = drawn.getByRole("button", { name: "Resolve" });

    await click(resolve);
    await click(document.querySelector(".av-doc p"));
    await click(resolve, 2);

    expect(drawn.api.press).toHaveBeenCalledTimes(1);
  });
});

describe("a second click on the button the first click pressed", () => {
  it("is a press: Resolve and then Reopen of one card a moment later, which are one button", async () => {
    const drawn = draw({ thoughts: [OPEN, WHOLE] }, answers(WHOLE));
    const button = named(cards(drawn.container)[0], "Resolve");

    await click(button);
    expect(button).toHaveTextContent("Reopen");
    await click(button, 2);
    expect([button.textContent, drawn.api.press.mock.calls]).toEqual(["Resolve", [[1, "resolve"], [1, "reopen"]]]);

    await click(button, 3);
    expect(drawn.api.press.mock.calls).toEqual([[1, "resolve"], [1, "reopen"], [1, "resolve"]]);
  });

  it.each([
    ["Resolve", { thoughts: [OPEN] }, "resolve"],
    ["Reopen", { thoughts: [RESOLVED] }, "reopen"],
    ["Dismiss", { thoughts: [OPEN] }, "dismiss"],
    ["Restore", { thoughts: [DISMISSED] }, "restore"],
    ["Undo", { thoughts: [DISMISSED], undo: { id: 1 }, status: "Dismissed." }, "restore"],
  ])("is a press of %s again when the first was refused and left the button where it was", async (name, held, asks) => {
    const drawn = draw(held, REFUSAL);
    if (name === "Restore") await drawn.user.click(drawn.getByText(/ dismissed$/));

    await drawn.user.dblClick(drawn.getByRole("button", { name }));

    expect(drawn.api.press.mock.calls).toEqual([[1, asks], [1, asks]]);
  });
});

describe("a click that the browser counts as one of its own", () => {
  it("is a press wherever it lands: two cards dismissed by two clicks at one place, further apart than a double click, or by a key", async () => {
    const drawn = draw({ thoughts: [OPEN, WHOLE, thought({ id: 4, quote: null })] }, { ok: true, thoughts: [DISMISSED, WHOLE, thought({ id: 4, quote: null })], rev: "r2" });
    const [first, second, third] = cards(drawn.container);

    await click(named(first, "Dismiss"));
    await click(named(second, "Dismiss"));
    // A press by a key counts no clicks.
    named(third, "Dismiss").focus();
    await drawn.user.keyboard("{Enter}");

    expect(drawn.api.press.mock.calls).toEqual([[1, "dismiss"], [2, "dismiss"], [4, "dismiss"]]);
  });
});

describe("the light of a card's passage, when the pointer and the focus part", () => {
  it("stays on when the pointer leaves the card the focus is in, as when Show passage scrolls the card away", async () => {
    const { user, store, container } = draw({ thoughts: [OPEN, WHOLE] });
    const [first] = cards(container);

    await user.click(named(first, "Show passage"));
    expect(store.get().lit).toBe(1);
    await user.unhover(first);

    expect(store.get().lit).toBe(1);
  });

  it("stays on when the focus leaves the card the pointer is over, and goes out once both have left", async () => {
    const { user, store, container } = draw({ thoughts: [OPEN, WHOLE] });
    const [first] = cards(container);

    await user.click(named(first, "Show passage"));
    act(() => document.activeElement.blur());
    expect(store.get().lit).toBe(1);

    await user.unhover(first);
    expect(store.get().lit).toBeNull();
  });
});
