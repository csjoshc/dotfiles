// The thought cards of a riddle note's margin, drawn alone: what each press asks of the server and
// makes of its answer, where the focus is after it, and what a card points the bar and the note's
// light at. What a card shows is in Cards.test.jsx, and where the cards stand in Cards3.test.jsx.
import { act, fireEvent, within } from "@testing-library/react";

import { Cards } from "./Cards.jsx";
import { message, renderView, thought } from "./testing.jsx";

// The note as the shell draws it: a block a paragraph, each naming its line.
const NOTE = '<p data-sourcepos="3:1-3:60">The inverted index answers a two-word query.</p><p data-sourcepos="9:1-9:60">After the rewrite p50 latency dropped by a third.</p>';
const SETUP = { values: {}, editable: true, why: "" };
const UNANSWERED = "No answer came. If the thought is as it was, press again.";
const REFUSAL = { ok: false, kind: "invalid", said: "There is no thought 1." };
const DISMISSED = thought({ state: "dismissed" });
const WHOLE = thought({ id: 2, quote: null });
// Each press: its button, what the page holds before it, the act asked of the server, and the state that leaves the thought in.
const PRESSES = [
  ["Resolve", { thoughts: [thought()] }, "resolve", "resolved"],
  ["Reopen", { thoughts: [thought({ state: "resolved" })] }, "reopen", "open"],
  ["Dismiss", { thoughts: [thought()] }, "dismiss", "dismissed"],
  ["Restore", { thoughts: [DISMISSED] }, "restore", "open"],
  ["Undo", { thoughts: [DISMISSED], undo: { id: 1 }, status: "Dismissed." }, "restore", "open"],
];

// The margin of a page whose first read has come, holding `state`.
const draw = (state, api) => renderView(Cards, { note: NOTE, state: { setup: SETUP, ...state }, api });
const cards = (container) => [...container.querySelectorAll("article")];
const ids = (container) => cards(container).map((card) => Number(card.dataset.thought));
const disabled = (part) => within(part).getAllByRole("button").map((button) => button.disabled);
// A request whose answer the test gives when it chooses.
function later() {
  let give;
  const asked = vi.fn(() => new Promise((resolve) => { give = resolve; }));
  return { asked, answer: (said) => act(async () => give(said)) };
}
// A browser takes the focus from a button as it is disabled, and the page's body has it. happy-dom
// leaves it on the button and will not blur it, so the test takes it with a button it then removes.
function takeFocus() {
  const other = document.body.appendChild(document.createElement("button"));
  other.focus();
  other.remove();
}
// Presses a button by its name. Restore is behind the count of the dismissed, which is opened first.
async function press({ user, getByRole, getByText }, name) {
  if (name === "Restore") await user.click(getByText(/ dismissed$/));
  await user.click(getByRole("button", { name }));
}

describe.each(PRESSES)("a press of %s", (name, held, asks, left) => {
  it("asks the server for its act, and takes the thoughts of an ok answer with the count they were asked at", async () => {
    const after = [thought({ state: left })];
    const drawn = draw({ ...held, gen: 4 }, { press: { ok: true, thoughts: after, rev: "r2" } });
    const sent = vi.spyOn(drawn.store, "send");

    await press(drawn, name);

    const undo = asks === "dismiss" ? { id: 1 } : null;
    expect(drawn.api.press.mock.calls).toEqual([[1, asks]]);
    expect(sent).toHaveBeenCalledWith({ type: "pressed", gen: 4, thoughts: after, rev: "r2", undo });
    // The page's status says nothing of a dismiss: it is said once, in the margin's own line below.
    expect(drawn.store.get()).toMatchObject({ thoughts: after, rev: "r2", gen: 5, undo, status: "", alert: "" });
    // The button did its work: its name is no longer on the page.
    expect(drawn.queryByRole("button", { name })).toBeNull();
    expect(drawn.getByRole("status").textContent).toBe(undo ? "Dismissed. Undo" : "");
  });

  it.each([["a refusal", REFUSAL, REFUSAL.said], ["no answer", undefined, UNANSWERED]])("puts %s in the page's alert, and leaves the thoughts and its button as they were", async (_, answer, said) => {
    const drawn = draw({ ...held, gen: 4 }, { press: answer });
    const sent = vi.spyOn(drawn.store, "send");

    await press(drawn, name);

    expect(drawn.api.press.mock.calls).toEqual([[1, asks]]);
    expect(sent).toHaveBeenCalledWith({ type: "press-refused", said });
    expect(drawn.store.get()).toMatchObject({ alert: said, rev: "", gen: 4, undo: held.undo ?? null, status: held.status ?? "" });
    expect(drawn.store.get().thoughts).toBe(held.thoughts);
    expect(drawn.getByRole("button", { name })).toBeEnabled();
    expect(drawn.getByRole("button", { name })).toHaveFocus();
  });
});

describe("a press under way", () => {
  it("leaves the thoughts a live event brought meanwhile, and still takes the Undo of its dismiss", async () => {
    const { asked, answer } = later();
    const drawn = draw({ thoughts: [thought()], gen: 4 }, { press: asked });
    const sent = vi.spyOn(drawn.store, "send");
    await press(drawn, "Dismiss");

    // Another page dismissed it and riddle wrote in it: newer than the answer on its way.
    const newer = [thought({ state: "dismissed", messages: [message(), message({ text: "And at p99?" })] })];
    act(() => drawn.store.send({ type: "thoughts", thoughts: newer, rev: "r3" }));
    await answer({ ok: true, thoughts: [DISMISSED], rev: "r2" });

    expect(sent).toHaveBeenLastCalledWith({ type: "pressed", gen: 4, thoughts: [DISMISSED], rev: "r2", undo: { id: 1 } });
    expect(drawn.store.get()).toMatchObject({ thoughts: newer, rev: "r3", gen: 5, undo: { id: 1 }, status: "" });
    expect(drawn.getByRole("status").textContent).toBe("Dismissed. Undo");
  });

  it("disables every button of its card until the answer comes, and asks once", async () => {
    const { asked, answer } = later();
    const drawn = draw({ thoughts: [thought(), WHOLE] }, { press: asked });
    const [first, second] = cards(drawn.container);

    await drawn.user.click(within(first).getByRole("button", { name: "Resolve" }));
    expect(disabled(first)).toEqual([true, true, true, true]);
    await drawn.user.click(within(first).getByRole("button", { name: "Resolve" }));
    await drawn.user.click(within(first).getByRole("button", { name: "Dismiss" }));
    expect(asked.mock.calls).toEqual([[1, "resolve"]]);
    // A press is its card's own: the next card's buttons still work.
    expect(disabled(second)).toEqual([false, false, false]);

    await answer(REFUSAL);
    expect(disabled(first)).toEqual([false, false, false, false]);
  });

  it("disables Undo and every Restore while one of them is under way, and no card's button", async () => {
    const { asked, answer } = later();
    const drawn = draw({ thoughts: [WHOLE, DISMISSED, thought({ id: 3, state: "dismissed", quote: null })], undo: { id: 3 }, status: "Dismissed." }, { press: asked });
    const list = drawn.container.querySelector("details");
    await drawn.user.click(drawn.getByText("2 dismissed"));

    await drawn.user.click(drawn.getByRole("button", { name: "Undo" }));
    expect([disabled(drawn.getByRole("status")), disabled(list), disabled(cards(drawn.container)[0])]).toEqual([[true], [true, true], [false, false, false]]);
    await drawn.user.click(within(list).getAllByRole("button", { name: "Restore" })[0]);
    expect(asked.mock.calls).toEqual([[3, "restore"]]);

    await answer(REFUSAL);
    expect([disabled(drawn.getByRole("status")), disabled(list)]).toEqual([[false], [false, false]]);
  });
});

describe("a double click", () => {
  const dismiss = (card) => within(card).getByRole("button", { name: "Dismiss" });

  it("is one press, though its second click lands on the next card's button, and a press after it is taken", async () => {
    const drawn = draw({ thoughts: [thought(), WHOLE] }, { press: { ok: true, thoughts: [DISMISSED, WHOLE], rev: "r2" } });
    const [first, second] = cards(drawn.container);

    // The answer to the first click is in before the second: the next card stands where the first one did.
    await drawn.user.pointer([{ keys: "[MouseLeft]", target: dismiss(first) }, { keys: "[MouseLeft]", target: dismiss(second) }]);
    expect([ids(drawn.container), drawn.api.press.mock.calls]).toEqual([[2], [[1, "dismiss"]]]);

    // A click of its own a moment later, and a press by a key, which counts no clicks.
    await drawn.user.click(dismiss(second));
    dismiss(second).focus();
    await drawn.user.keyboard("{Enter}");
    expect(drawn.api.press.mock.calls).toEqual([[1, "dismiss"], [2, "dismiss"], [2, "dismiss"]]);
  });

  it.each([["Resolve", PRESSES[0][1]], ["Reopen", PRESSES[1][1]], ["Restore", PRESSES[3][1]], ["Undo", PRESSES[4][1]]])("takes no press of %s from its second click", async (name, held) => {
    const drawn = draw(held, { press: REFUSAL });
    if (name === "Restore") await drawn.user.click(drawn.getByText(/ dismissed$/));

    await drawn.user.dblClick(drawn.getByRole("button", { name }));

    expect(drawn.api.press).toHaveBeenCalledTimes(1);
  });
});

describe("the focus after a press", () => {
  const RESOLVED = { ok: true, thoughts: [thought({ state: "resolved" }), WHOLE], rev: "r2" };
  // A card with a sketch read in steps: Back and Next come before the card's own buttons.
  const STEPPED = thought({ id: 3, lines: "3", quote: "inverted index", messages: [message({ sketch: { kind: "stack", frames: [{ call: "a()" }, { call: "b()" }] } })] });

  it.each([
    ["Resolve", PRESSES[0][1], RESOLVED, "Reopen"],
    ["Resolve", PRESSES[0][1], REFUSAL, "Resolve"],
    ["Restore", PRESSES[3][1], { ok: false, kind: "unanswered" }, "Restore"],
    ["Undo", PRESSES[4][1], REFUSAL, "Undo"],
  ])("is back on the button of %s when the browser took it from the disabled button (%#)", async (name, held, said, after) => {
    const { asked, answer } = later();
    const drawn = draw(held, { press: asked });
    await press(drawn, name);
    expect(drawn.getByRole("button", { name })).toBeDisabled();
    takeFocus();
    expect(document.body).toHaveFocus();

    await answer(said);

    expect(drawn.getByRole("button", { name: after })).toHaveFocus();
  });

  it("stays where the owner put it while the press was under way", async () => {
    const { asked, answer } = later();
    const drawn = draw({ thoughts: [thought(), WHOLE] }, { press: asked });
    const [first, second] = cards(drawn.container);
    await drawn.user.click(within(first).getByRole("button", { name: "Resolve" }));

    const reply = within(second).getByRole("button", { name: "Reply" });
    act(() => reply.focus());
    await answer(RESOLVED);

    expect(within(first).getByRole("button", { name: "Reopen" })).toBeEnabled();
    expect(reply).toHaveFocus();
  });

  it("goes to the first button of the card that followed a dismissed one, past the buttons of its sketch", async () => {
    const drawn = draw({ thoughts: [thought(), STEPPED, WHOLE] }, { press: { ok: true, thoughts: [DISMISSED, STEPPED, WHOLE], rev: "r2" } });
    const [first, second] = cards(drawn.container);

    await drawn.user.click(within(first).getByRole("button", { name: "Dismiss" }));

    expect([ids(drawn.container), within(second).getAllByRole("button")[0].textContent]).toEqual([[3, 2], "Back"]);
    expect(within(second).getByRole("button", { name: "Show passage" })).toHaveFocus();
  });

  it.each([
    ["the last of several", [thought(), WHOLE]],
    ["the only one", [WHOLE]],
    ["the last over a list of the dismissed", [WHOLE, thought({ id: 5, state: "dismissed" })]],
  ])("goes to the count of the dismissed after a dismiss of a card that was %s", async (_, held) => {
    const after = held.map((one) => (one.id === 2 ? { ...one, state: "dismissed" } : one));
    const drawn = draw({ thoughts: held }, { press: { ok: true, thoughts: after, rev: "r2" } });

    await drawn.user.click(within(drawn.getByRole("article", { name: "About the whole note" })).getByRole("button", { name: "Dismiss" }));

    expect(drawn.getByText(/ dismissed$/)).toHaveFocus();
  });

  it("stays on the count of the dismissed after a Restore while others are listed, and goes to the card that is back after the last", async () => {
    const other = thought({ id: 3, state: "dismissed", quote: null });
    const { asked, answer } = later();
    const drawn = draw({ thoughts: [DISMISSED, other] }, { press: asked });
    await drawn.user.click(drawn.getByText("2 dismissed"));

    await drawn.user.click(drawn.getAllByRole("button", { name: "Restore" })[0]);
    await answer({ ok: true, thoughts: [thought(), other], rev: "r2" });
    expect(drawn.getByText("1 dismissed")).toHaveFocus();

    await drawn.user.click(drawn.getByRole("button", { name: "Restore" }));
    await answer({ ok: true, thoughts: [thought(), { ...other, state: "open" }], rev: "r3" });
    expect(within(drawn.getByRole("article", { name: "About the whole note" })).getByRole("button", { name: "Reply" })).toHaveFocus();
  });

  it("goes to the card that is back after Undo, though others are still listed", async () => {
    const held = { thoughts: [DISMISSED, thought({ id: 3, state: "dismissed", quote: null })], undo: { id: 1 }, status: "Dismissed." };
    const drawn = draw(held, { press: { ok: true, thoughts: [thought(), held.thoughts[1]], rev: "r2" } });

    drawn.getByRole("button", { name: "Undo" }).focus();
    await drawn.user.keyboard("{Enter}");

    expect(drawn.getByRole("button", { name: "Show passage" })).toHaveFocus();
  });

  it("goes to the card that followed though a live event took the dismissed one before the answer came", async () => {
    const { asked, answer } = later();
    const drawn = draw({ thoughts: [thought(), WHOLE] }, { press: asked });
    await drawn.user.click(drawn.getAllByRole("button", { name: "Dismiss" })[0]);

    act(() => drawn.store.send({ type: "thoughts", thoughts: [DISMISSED, WHOLE], rev: "r2" }));
    expect(document.body).toHaveFocus();
    await answer({ ok: true, thoughts: [DISMISSED, WHOLE], rev: "r2" });

    expect(drawn.getByRole("button", { name: "Reply" })).toHaveFocus();
  });

  it("is left where it was when the pressed button never had it, or the owner moved it meanwhile", async () => {
    const { asked, answer } = later();
    const drawn = draw({ thoughts: [thought(), WHOLE] }, { press: asked });
    const [first, second] = cards(drawn.container);

    // A browser that does not focus a button a pointer presses.
    fireEvent.click(within(first).getByRole("button", { name: "Dismiss" }));
    await answer({ ok: true, thoughts: [DISMISSED, WHOLE], rev: "r2" });
    expect(document.body).toHaveFocus();

    await drawn.user.click(within(second).getByRole("button", { name: "Dismiss" }));
    act(() => drawn.getByText("1 dismissed").focus());
    await answer({ ok: true, thoughts: [DISMISSED, { ...WHOLE, state: "dismissed" }], rev: "r3" });
    expect(drawn.getByText("2 dismissed")).toHaveFocus();
  });

  it.each([["a pointer", true], ["a key", false]])("is moved after a press by %s with the page scrolled to it or not (%#)", async (_, still) => {
    const drawn = draw({ thoughts: [thought(), WHOLE] }, { press: { ok: true, thoughts: [DISMISSED, WHOLE], rev: "r2" } });
    const dismiss = within(cards(drawn.container)[0]).getByRole("button", { name: "Dismiss" });
    const reply = drawn.getAllByRole("button", { name: "Reply" })[1];
    const focused = vi.spyOn(reply, "focus");

    // A pointer rests where it pressed, and the page stays under it; a key's press is followed to where it went.
    if (still) await drawn.user.click(dismiss);
    else {
      act(() => dismiss.focus());
      await drawn.user.keyboard("{Enter}");
    }

    expect(focused.mock.calls).toEqual([[{ preventScroll: still }]]);
  });

  it("is moved by the keyboard, whose Enter and Space press the button it is on", async () => {
    const drawn = draw({ thoughts: [thought({ state: "resolved" })] }, { press: RESOLVED });

    await drawn.user.tab();
    await drawn.user.tab();
    await drawn.user.keyboard(" ");
    expect(drawn.getByRole("button", { name: "Hide" })).toHaveFocus();
    await drawn.user.keyboard("{Enter}");
    expect(drawn.getByRole("button", { name: "Show" })).toHaveFocus();
    expect(drawn.api.press).not.toHaveBeenCalled();
    await drawn.user.tab({ shift: true });
    await drawn.user.keyboard("{Enter}");

    expect(drawn.api.press.mock.calls).toEqual([[1, "reopen"]]);
    expect(drawn.getByRole("button", { name: "Reopen" })).toHaveFocus();
  });
});

describe("a card's pointing", () => {
  it("points the bar at its thought on Reply, and goes to the bar's field", async () => {
    const { user, store, getByRole } = draw({ thoughts: [thought({ id: 7 })] });
    const field = document.body.appendChild(document.createElement("textarea"));
    field.id = "rd-field";

    await user.click(getByRole("button", { name: "Reply" }));

    expect(store.get().target).toEqual({ kind: "thought", id: 7 });
    expect(field).toHaveFocus();
  });

  it("points the bar at its thought on Reply where the page has no field to go to", async () => {
    const { user, store, api, getByRole } = draw({ thoughts: [thought({ id: 7, state: "resolved" })] });

    await user.click(getByRole("button", { name: "Show" }));
    await user.click(getByRole("button", { name: "Reply" }));

    expect(store.get().target).toEqual({ kind: "thought", id: 7 });
    expect(api.press).not.toHaveBeenCalled();
  });

  it("asks the page to show its passage on Show passage, and asks nothing of the server", async () => {
    const { user, api, store, getByRole } = draw({ thoughts: [thought({ id: 7 })] });
    const asked = vi.fn();
    document.addEventListener("rd:show", (event) => asked(event.detail), { once: true });
    const held = store.get().thoughts;

    await user.click(getByRole("button", { name: "Show passage" }));

    expect(asked.mock.calls).toEqual([[{ id: 7 }]]);
    expect([api.press.mock.calls.length, store.get().thoughts]).toEqual([0, held]);
  });

  it("lights the passage of the card the pointer is in, and puts the light out as it leaves", async () => {
    const { user, store, container } = draw({ thoughts: [thought(), WHOLE] });
    const [first, second] = cards(container);
    const lit = () => [store.get().lit, cards(container).map((card) => card.classList.contains("rd-lit"))];

    await user.hover(first);
    expect(lit()).toEqual([1, [true, false]]);
    await user.hover(second);
    expect(lit()).toEqual([2, [false, true]]);
    await user.unhover(second);
    expect(lit()).toEqual([null, [false, false]]);
  });

  it("lights the passage of the card the focus is in, keeps it lit as the focus moves inside, and passes it on", async () => {
    const { user, store, container } = draw({ thoughts: [thought(), WHOLE] });
    const sent = vi.spyOn(store, "send");

    await user.tab();
    expect([store.get().lit, document.activeElement.textContent]).toEqual([1, "Show passage"]);
    await user.tab();
    await user.tab();
    await user.tab();
    expect([store.get().lit, document.activeElement.textContent]).toEqual([1, "Dismiss"]);
    expect(sent).not.toHaveBeenCalledWith({ type: "lit", id: null });

    await user.tab();
    expect([store.get().lit, cards(container)[1].contains(document.activeElement)]).toEqual([2, true]);
    expect(sent).toHaveBeenCalledWith({ type: "lit", id: null });
    act(() => document.activeElement.blur());
    expect(store.get().lit).toBeNull();
  });

  it("leaves another card's light alone as the pointer leaves", async () => {
    const { user, store, container } = draw({ thoughts: [thought(), WHOLE] });
    const [first, second] = cards(container);

    await user.hover(first);
    // The focus goes into the next card while the pointer rests on this one.
    act(() => within(second).getByRole("button", { name: "Reply" }).focus());
    await user.unhover(first);

    expect(store.get().lit).toBe(2);
  });

  it("puts out the light of a card that is taken away, and of no other", async () => {
    const { user, store, container } = draw({ thoughts: [thought(), WHOLE] });

    await user.hover(cards(container)[0]);
    act(() => store.send({ type: "thoughts", thoughts: [WHOLE], rev: "r2" }));
    expect(store.get().lit).toBeNull();

    await user.hover(cards(container)[0]);
    act(() => store.send({ type: "thoughts", thoughts: [WHOLE, thought({ id: 3, state: "dismissed" })], rev: "r3" }));
    expect(store.get().lit).toBe(2);
  });
});
