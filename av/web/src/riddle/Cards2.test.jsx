// The thought cards of a riddle note's margin, drawn alone: what each press asks of the server and
// makes of its answer, where the focus is after it, what a card points the bar and the note's light
// at, and where the cards stand. What a card shows is in Cards.test.jsx.
import { act, within } from "@testing-library/react";

import { Cards } from "./Cards.jsx";
import { message, renderView, thought } from "./testing.jsx";

// The note as the shell draws it: a block a paragraph, each naming its line.
const NOTE = '<p data-sourcepos="3:1-3:60">The inverted index answers a two-word query.</p><p data-sourcepos="9:1-9:60">After the rewrite p50 latency dropped by a third.</p>';
const SETUP = { values: {}, editable: true, why: "" };
const UNANSWERED = "No answer came. Press again.";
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
    expect(drawn.store.get()).toMatchObject({ thoughts: after, rev: "r2", gen: 5, undo, status: undo ? "Dismissed." : "", alert: "" });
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
    expect(drawn.store.get()).toMatchObject({ thoughts: newer, rev: "r3", gen: 5, undo: { id: 1 }, status: "Dismissed." });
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

  it.each([["Dismiss", 2], ["Restore", 3], ["Undo", 4]])("is on no button once the pressed %s is gone with its work done", async (name, at) => {
    const [, held, , left] = PRESSES[at];
    const drawn = draw(held, { press: { ok: true, thoughts: [thought({ state: left })], rev: "r2" } });

    await press(drawn, name);

    expect(drawn.queryByRole("button", { name })).toBeNull();
    expect(drawn.container.contains(document.activeElement)).toBe(false);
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

describe("where the cards stand", () => {
  const HELD = [
    thought(), WHOLE, thought({ id: 3, lines: "3", quote: "inverted index" }),
    thought({ id: 4, lines: "3", quote: "two-word query" }), thought({ id: 5, lines: "40", quote: "words on a line the page has not" }),
  ];
  // Nothing is laid out here: the test says where each box is, by the first selector an element matches.
  const measured = (boxes) => vi.spyOn(Element.prototype, "getBoundingClientRect").mockImplementation(function measure() {
    const { top = 0, height = 0 } = Object.entries(boxes).find(([selector]) => this.matches(selector))?.[1] ?? {};
    return { top, height, bottom: top + height, left: 0, right: 0, width: 0 };
  });
  const NOTE_AT = { ".av-doc": { top: 100, height: 900 }, "[data-sourcepos^='3:']": { top: 150 }, "[data-sourcepos^='9:']": { top: 400 } };
  const SIZES = { ...NOTE_AT, ".rd-head": { height: 30 }, ".rd-card": { height: 80 }, ".rd-gone": { height: 24 } };
  // What the stylesheets give a real page: the room the note leaves for the bar, and the gap between two cards.
  const styled = () => {
    document.body.appendChild(document.createElement("style")).textContent = ".av-doc { padding: 20px 0 60px } .rd-cards { row-gap: 12px }";
  };
  const tops = (container) => [...container.querySelector(".rd-cards").children].map((part) => part.style.top);

  it("is the order of their passages down the note, then the thoughts with no passage to stand by", () => {
    measured(NOTE_AT);

    expect(ids(draw({ thoughts: HELD }).container)).toEqual([3, 4, 1, 2, 5]);
  });

  it("is by number where no place tells two passages apart", () => {
    expect(ids(draw({ thoughts: [...HELD].reverse() }).container)).toEqual([1, 3, 4, 2, 5]);
  });

  it("changes when the note is drawn again with a passage elsewhere, the card moved and not drawn anew", () => {
    const boxes = structuredClone(NOTE_AT);
    measured(boxes);
    const { store, container } = draw({ thoughts: [HELD[0], HELD[2]] });
    const [first, second] = cards(container);
    expect(ids(container)).toEqual([3, 1]);

    // The owner moved the p50 paragraph above the other: the shell drew the note again and said so.
    boxes["[data-sourcepos^='9:']"].top = 120;
    act(() => store.send({ type: "doc", thoughts: [HELD[0], HELD[2]], thoughtsRev: "r1" }));

    expect(cards(container)).toEqual([second, first]);
  });

  it("is beside its passage on a wide window, or under the part before it, with the dismissed under the last card", () => {
    measured(SIZES);
    styled();
    const { container } = draw({ thoughts: [...HELD.slice(0, 4), thought({ id: 6, state: "dismissed" })], said: "The thoughts file is not JSON." });

    expect(ids(container)).toEqual([3, 4, 1, 2]);
    // What is said starts level with the note's text (100 + 20) and is 30 high: the first card, whose
    // passage is at 150, goes under it and a gap (162), and the card on the same passage under that
    // one (162 + 80 + 12). The third is at its passage. The card on the whole note stands where the
    // note's text ends (1000 - 60), and the dismissed list under it.
    expect(tops(container)).toEqual(["120px", "162px", "254px", "400px", "940px", "1032px"]);
    // The margin is as tall as its last part and the room the note leaves for the bar: 1032 + 24 + 60.
    expect(container.style.minHeight).toBe("1116px");
  });

  it("leaves a line that says nothing out of the places, and needs no stylesheet's numbers", () => {
    measured(SIZES);
    const { container } = draw({ thoughts: [HELD[2], HELD[3]] });

    expect(tops(container)).toEqual(["", "150px", "230px"]);
    expect(container.style.minHeight).toBe("310px");
  });

  it("is set by nothing on a narrow window, where the parts follow each other, and again by the window's width", () => {
    measured(SIZES);
    window.happyDOM.setViewport({ width: 600, height: 800 });
    const { container } = draw({ thoughts: [HELD[0], HELD[2], { ...DISMISSED, id: 9 }] });
    expect([ids(container), tops(container), container.style.minHeight]).toEqual([[3, 1], ["", "", "", ""], ""]);

    act(() => window.happyDOM.setViewport({ width: 1280, height: 800 }));
    expect([tops(container), container.style.minHeight]).toEqual([["", "150px", "400px", "480px"], "504px"]);
    act(() => window.happyDOM.setViewport({ width: 999, height: 800 }));
    expect([tops(container), container.style.minHeight]).toEqual([["", "", "", ""], ""]);
  });

  it("moves the cards under one that grew, and watches no part once it is gone", () => {
    // A size is never told of here, so an observer the test can tell stands in for the browser's.
    const watched = new Set();
    let tell;
    vi.stubGlobal("ResizeObserver", class {
      constructor(told) { tell = told; }
      observe(part) { watched.add(part); }
      unobserve(part) { watched.delete(part); }
    });
    const boxes = { "[data-thought='3']": { height: 80 }, ...SIZES };
    measured(boxes);
    const { store, container, unmount } = draw({ thoughts: [HELD[2], HELD[3], HELD[0], { ...DISMISSED, id: 9 }] });
    const parts = [...container.querySelector(".rd-cards").children];
    expect(tops(container)).toEqual(["", "150px", "230px", "400px", "480px"]);
    expect([...watched]).toEqual(expect.arrayContaining([...parts, document.body]));

    // The first card unfolds a long answer: the browser tells of its new height.
    boxes["[data-thought='3']"].height = 300;
    act(() => tell());
    expect(tops(container)).toEqual(["", "150px", "450px", "530px", "610px"]);

    act(() => store.send({ type: "thoughts", thoughts: [HELD[2]], rev: "r2" }));
    expect([...watched]).toEqual(expect.arrayContaining([parts[0], parts[1], document.body]));
    expect(watched.size).toBe(3);
    unmount();
    expect(watched.size).toBe(0);
    // A size told of late, after the margin is gone, places nothing.
    expect(() => tell()).not.toThrow();
  });
});
