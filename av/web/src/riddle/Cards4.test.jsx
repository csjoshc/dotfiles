// The thought cards of a riddle note's margin, drawn alone: the card of a call riddle declined, which
// stays in the margin until the next load, and what the margin tells the page of an answer whose card
// stands outside the window. What every other card shows is in Cards.test.jsx, what a press does in
// Cards2.test.jsx, and where the cards stand in Cards3.test.jsx.
import { act, within } from "@testing-library/react";

import { Cards } from "./Cards.jsx";
import { message, renderView, thought } from "./testing.jsx";

// The note as the shell draws it: a block a paragraph, each naming its line.
const NOTE = '<p data-sourcepos="3:1-3:60">The inverted index answers a two-word query.</p><p data-sourcepos="9:1-9:60">After the rewrite p50 latency dropped by a third.</p>';
const SETUP = { values: {}, editable: true, why: "" };
const OPEN = ["open", "show", "Reply", "Resolve", "Dismiss"];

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
    expect([lines(card), states(card), buttons(card)]).toEqual([["riddle: Nothing to add."], [], ["open", "Reply", "Hide"]]);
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
    expect(container.querySelector("#rd-pane-field")).toHaveFocus();

    // The reply reached the note, which opened the thought again: it waits for riddle once more.
    const again = message({ by: "you", text: "Draw it anyway", request: "r2", call: "reply", waiting: true });
    arrive(store, [thought({ messages: [call({ none: true }), again] })], "r3");

    const [card] = cards(container);
    expect([lines(card), states(card), buttons(card)]).toEqual([["You: Draw it anyway"], ["Waiting for riddle"], ["close", "show", "Reply", "Resolve", "Dismiss"]]);
    expect([...container.querySelectorAll(".rd-pane .rd-line")].map((line) => line.textContent)).toEqual(["You: Draw", "riddle: Nothing to add.", "You: Draw it anyway"]);
    expect(store.get().shown).toEqual([]);
  });
});

describe("an answer whose card is outside the window", () => {
  const ANSWER = message({ text: "Which list is crossed?" });
  const OTHER = thought({ id: 3, lines: "3", quote: "two-word query", messages: [call({ request: "r3", waiting: true })] });
  const answered = (waiting) => ({ ...waiting, waiting: false, messages: [{ ...waiting.messages[0], waiting: undefined }, ANSWER] });
  // Nothing is laid out here: the test says where each box is, by the first selector an element matches.
  // The window is 768 high.
  const measured = (boxes) => vi.spyOn(Element.prototype, "getBoundingClientRect").mockImplementation(function measure() {
    const { top = 0, height = 0 } = Object.entries(boxes).find(([selector]) => this.matches(selector))?.[1] ?? {};
    return { top, height, bottom: top + height, left: 0, right: 0, width: 0 };
  });
  const BELOW = { top: 900, height: 80 };
  // The two bars that stand over the page: the setup bar down to 40, the message bar from 700.
  const bars = () => {
    for (const id of ["rd-setup", "rd-bar"]) document.body.appendChild(document.createElement("div")).id = id;
    return { "#rd-setup": { top: 0, height: 40 }, "#rd-bar": { top: 700, height: 68 } };
  };
  // The browser's watcher of what is in the window, stood in for: the test says what came into it.
  function watchers() {
    const made = [];
    vi.stubGlobal("IntersectionObserver", class {
      constructor(told, options) {
        Object.assign(this, { told, options, watched: [], stopped: false });
        made.push(this);
      }

      observe(target) {
        this.watched.push(target);
      }

      disconnect() {
        this.stopped = true;
      }
    });
    return made;
  }

  it("is told to the page as fresh, in the order of the thoughts, and one whose card is in the window is not", () => {
    watchers();
    measured({ '[data-thought="1"]': BELOW, '[data-thought="2"]': { top: 300, height: 80 }, '[data-thought="3"]': BELOW });
    const { store } = draw([WAITING, WHOLE, OTHER]);

    // riddle answers the two calls and adds to the thought on the whole note, all in one arrival.
    arrive(store, [answered(WAITING), { ...WHOLE, messages: [...WHOLE.messages, ANSWER] }, answered(OTHER)]);

    expect(store.get().fresh).toEqual([1, 3]);
  });

  it.each([
    ["under the message bar", { top: 710, height: 50 }, [1]],
    ["behind the setup bar", { top: -50, height: 80 }, [1]],
    ["partly over the message bar", { top: 690, height: 80 }, []],
    ["partly under the setup bar", { top: -50, height: 100 }, []],
  ])("counts the bars: a card %s is fresh or not as it shows between them", (_, box, fresh) => {
    watchers();
    measured({ ...bars(), '[data-thought="1"]': box });
    const { store } = draw([WAITING]);

    arrive(store, [answered(WAITING)]);

    expect(store.get().fresh).toEqual(fresh);
  });

  it.each([
    ["at the end of the column, and the new card goes above the window", 300, -1000, [3]],
    ["at the start of the column, and the new card goes into the window", 100, 1000, []],
  ])("is judged where its card stands once it is sorted among the others: the owner reads %s", (_, read, apart, fresh) => {
    watchers();
    // Narrow, the cards follow each other down the page. The window shows the card at `read`, and
    // the others stand `apart` from each other: where a card is depends on its place among them.
    window.happyDOM.setViewport({ width: 600, height: 768 });
    const places = { "[data-sourcepos^='3:']": 150, "[data-sourcepos^='9:']": 400 };
    vi.spyOn(Element.prototype, "getBoundingClientRect").mockImplementation(function measure() {
      const all = cards(this.parentElement ?? document.body);
      const reading = apart < 0 ? all.length - 1 : 0;
      const top = this.matches(".rd-card") ? read + Math.abs(apart) * (all.indexOf(this) - reading) : places[Object.keys(places).find((selector) => this.matches(selector))] ?? 0;
      const height = this.matches(".rd-card") ? 400 : 0;
      return { top, height, bottom: top + height, left: 0, right: 0, width: 0 };
    });
    const held = thought();
    const { store, container } = draw([held]);

    // riddle says a thought of its own on the paragraph above: its card stands before the other,
    // and is drawn a drawing after the thought arrives.
    arrive(store, [held, thought({ id: 3, lines: "3", quote: "two-word query" })]);

    expect(ids(container)).toEqual([3, 1]);
    expect(store.get().fresh).toEqual(fresh);
  });

  it("is not said of what is no answer: the thoughts a load brought, and a call of the owner's own", () => {
    watchers();
    measured({ ".rd-card": BELOW });
    const { store } = renderView(Cards, { note: NOTE });

    act(() => store.send({ type: "loaded", gen: 0, layout: "riddle", thoughts: [thought()], rev: "r1", setup: SETUP }));
    arrive(store, [thought(), OTHER]);

    expect(store.get().fresh).toEqual([]);
  });

  it("is fresh too when riddle declined the call: its card is still there", async () => {
    watchers();
    measured({ ".rd-card": BELOW });
    const { store, user, getByRole } = draw([WAITING]);

    arrive(store, [DECLINED]);
    expect(store.get().fresh).toEqual([1]);

    await user.click(getByRole("button", { name: "Hide" }));
    expect(store.get().fresh).toEqual([]);
  });

  it("is seen when its card comes between the bars: the fresh cards are watched until then", () => {
    const made = watchers();
    measured({ ...bars(), ".rd-card": BELOW });
    const { store, container } = draw([WAITING, OTHER]);
    expect(made).toEqual([]);

    arrive(store, [answered(WAITING), OTHER]);
    const [card] = cards(container).filter((one) => one.dataset.thought === "1");
    // One watcher of the one fresh card, in the window less the room the two bars take.
    expect(made.map((watcher) => [watcher.watched, watcher.options, watcher.stopped])).toEqual([[[card], { rootMargin: "-40px 0px -68px 0px" }, false]]);

    act(() => made[0].told([{ target: card, isIntersecting: false }]));
    expect(store.get().fresh).toEqual([1]);
    act(() => made[0].told([{ target: card, isIntersecting: true }]));

    expect(store.get().fresh).toEqual([]);
    expect([made.length, made[0].stopped]).toEqual([1, true]);
  });
});
