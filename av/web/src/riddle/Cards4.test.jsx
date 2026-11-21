// The thought cards of a riddle note's margin, drawn alone: the card of a call riddle declined, which
// stays in the margin until the next load. What every other card shows is in Cards.test.jsx, what a
// press does in Cards2.test.jsx, and where the cards stand in Cards3.test.jsx.
import { act, within } from "@testing-library/react";

import { Cards } from "./Cards.jsx";
import { message, renderView, thought } from "./testing.jsx";

// The note as the shell draws it: a block a paragraph, each naming its line.
const NOTE = '<p data-sourcepos="3:1-3:60">The inverted index answers a two-word query.</p><p data-sourcepos="9:1-9:60">After the rewrite p50 latency dropped by a third.</p>';
const SETUP = { values: {}, editable: true, why: "" };
const OPEN = ["Show passage", "Reply", "Resolve", "Dismiss"];

// The margin of a page whose first read has come, holding `thoughts`.
const draw = (thoughts, state = {}) => renderView(Cards, { note: NOTE, state: { setup: SETUP, thoughts, ...state } });
const cards = (container) => [...container.querySelectorAll("article")];
const ids = (container) => cards(container).map((card) => Number(card.dataset.thought));
const buttons = (part) => within(part).queryAllByRole("button").map((button) => button.textContent);
const lines = (card) => [...card.querySelectorAll(".rd-line")].map((line) => line.textContent);
const states = (card) => [...card.querySelectorAll(".rd-states span")].map((state) => state.textContent);
const listed = (container) => [...container.querySelectorAll(".rd-gone li span")].map((row) => row.textContent);
// What a live event does: the thoughts as the note holds them now.
const arrive = (store, thoughts, rev = "r2") => act(() => store.send({ type: "thoughts", thoughts, rev }));

// The owner's call as the note holds it. It waits; riddle declines it, which marks it and dismisses
// its thought; a press of the owner's dismisses the thought and leaves the call waiting.
const call = (more) => message({ by: "you", text: "Draw", at: "2026-01-05T08:59:00Z", request: "r1", call: "draw", ...more });
const WAITING = thought({ messages: [call({ waiting: true })] });
const DECLINED = thought({ state: "dismissed", messages: [call({ none: true })] });
const PRESSED = thought({ state: "dismissed", messages: [call({ waiting: true })] });
const WHOLE = thought({ id: 2, quote: null });

describe("the card of a call riddle declined", () => {
  it("stays where it was, says that riddle has nothing to add under the owner's line, and has Reply and Hide", () => {
    const { store, container } = draw([WAITING]);
    const [waited] = cards(container);
    expect([states(waited), buttons(waited)]).toEqual([["Waiting for riddle"], OPEN]);

    arrive(store, [DECLINED]);

    const [card] = cards(container);
    expect(card).toBe(waited);
    // No word of a state: the card reads as the answered call it is, though the note has it dismissed.
    expect([lines(card), states(card), buttons(card)]).toEqual([["You: Draw", "riddle: Nothing to add."], [], ["Reply", "Hide"]]);
    expect(container.querySelector(".rd-told")).toHaveTextContent("riddle answered: About “p50 latency dropped”");
    expect(store.get().thoughts[0].state).toBe("dismissed");
  });

  it("is not among the dismissed, which are counted and listed without it", async () => {
    const other = thought({ id: 3, state: "dismissed", quote: null });
    const { store, user, container, getByText, queryByText } = draw([WAITING]);
    arrive(store, [DECLINED]);
    expect([container.querySelector(".rd-gone"), queryByText(/ dismissed$/)]).toEqual([null, null]);

    arrive(store, [DECLINED, other], "r3");
    await user.click(getByText("1 dismissed"));

    expect([ids(container), listed(container)]).toEqual([[1], ["About the whole note"]]);
  });

  it.each([
    ["riddle declined before the page loaded", [DECLINED], [DECLINED]],
    ["the owner dismissed by a press", [WAITING], [PRESSED]],
  ])("is not drawn for a thought %s: that one is listed as dismissed", (_, held, now) => {
    const { store, container, getByText } = draw(held);

    arrive(store, now);

    expect([ids(container), listed(container), store.get().shown]).toEqual([[], ["About “p50 latency dropped”"], []]);
    expect(getByText("1 dismissed")).toBeVisible();
  });

  it("is put away by Hide among the dismissed with nothing asked of the server, and the keyboard goes to the card that followed", async () => {
    const { store, user, api, container, getByRole, getByText } = draw([WAITING, WHOLE]);
    arrive(store, [DECLINED, WHOLE]);

    await user.click(getByRole("button", { name: "Hide" }));

    expect([ids(container), listed(container), store.get().shown]).toEqual([[2], ["About “p50 latency dropped”"], []]);
    expect(getByText("1 dismissed")).toBeVisible();
    expect(api.press).not.toHaveBeenCalled();
    expect(within(cards(container)[0]).getByRole("button", { name: "Reply" })).toHaveFocus();
  });

  it("leaves the keyboard on the count of the dismissed when Hide put away the last card", async () => {
    const { store, user, getByRole, getByText } = draw([WAITING]);
    arrive(store, [DECLINED]);

    act(() => getByRole("button", { name: "Hide" }).focus());
    await user.keyboard("{Enter}");

    expect(getByText("1 dismissed")).toHaveFocus();
  });

  it("points the bar at its thought on Reply, and is a card like any other once the reply opened the thought again", async () => {
    const { store, user, container, getByRole } = draw([WAITING]);
    arrive(store, [DECLINED]);

    await user.click(getByRole("button", { name: "Reply" }));
    expect(store.get().target).toEqual({ kind: "thought", id: 1 });

    // The reply reached the note, which opened the thought again: it waits for riddle once more.
    const again = message({ by: "you", text: "Draw it anyway", request: "r2", call: "reply", waiting: true });
    arrive(store, [thought({ messages: [call({ none: true }), again] })], "r3");

    const [card] = cards(container);
    expect([lines(card), states(card), buttons(card)]).toEqual([["You: Draw", "riddle: Nothing to add.", "You: Draw it anyway"], ["Waiting for riddle"], OPEN]);
    expect(store.get().shown).toEqual([]);
  });
});
