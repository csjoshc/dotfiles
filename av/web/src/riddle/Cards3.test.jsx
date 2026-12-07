// The thought cards of a riddle note's margin, drawn alone: where the cards and the parts around them
// stand, narrow and wide. What a card shows is in Cards.test.jsx, and what a press does in Cards2.test.jsx.
import { act, within } from "@testing-library/react";

import { Cards } from "./Cards.jsx";
import { renderView, thought } from "./testing.jsx";

// The note as the shell draws it: a block a paragraph, each naming its line.
const NOTE = '<p data-sourcepos="3:1-3:60">The inverted index answers a two-word query.</p><p data-sourcepos="9:1-9:60">After the rewrite p50 latency dropped by a third.</p>';
const SETUP = { values: {}, editable: true, why: "" };
const DISMISSED = thought({ state: "dismissed" });
const WHOLE = thought({ id: 2, quote: null });

// The margin of a page whose first read has come, holding `state`.
const draw = (state) => renderView(Cards, { note: NOTE, state: { setup: SETUP, ...state } });
const cards = (container) => [...container.querySelectorAll("article")];
const ids = (container) => cards(container).map((card) => Number(card.dataset.thought));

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
  // A size is never told of here, so an observer the test can tell stands in for the browser's:
  // `tell(part)` is that part changing its size, which is told of when the part is watched.
  function watcher() {
    const made = { watched: new Set(), told: () => {}, tell: (part) => (part === undefined || made.watched.has(part)) && made.told([]) };
    vi.stubGlobal("ResizeObserver", class {
      constructor(told) { made.told = told; }
      observe(part) { made.watched.add(part); }
      unobserve(part) { made.watched.delete(part); }
    });
    return made;
  }
  // The page's next frame: what the margin put off until then is done.
  const frame = () => act(() => new Promise((done) => { requestAnimationFrame(done); }));

  it("is the thoughts on the whole note, then the order of their passages down the note, then the thoughts with no passage to stand by", () => {
    measured(NOTE_AT);

    expect(ids(draw({ thoughts: HELD }).container)).toEqual([2, 3, 4, 1, 5]);
  });

  it("is by number where no place tells two passages apart", () => {
    // The whole note's card stands where the note's text starts, which is where every passage is here.
    expect(ids(draw({ thoughts: [...HELD].reverse() }).container)).toEqual([1, 2, 3, 4, 5]);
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

  it("has the keyboard on the button it was on after its card was moved, when the note's text swaps two passages", () => {
    const boxes = structuredClone(NOTE_AT);
    measured(boxes);
    const { store, container } = draw({ thoughts: [HELD[0], HELD[2]] });
    // The card that is moved is the one that stood first.
    const resolve = within(cards(container)[0]).getByRole("button", { name: "Resolve" });
    act(() => resolve.focus());

    boxes["[data-sourcepos^='9:']"].top = 120;
    act(() => store.send({ type: "doc", thoughts: [HELD[0], HELD[2]], thoughtsRev: "r1" }));

    expect(ids(container)).toEqual([1, 3]);
    expect(resolve).toHaveFocus();
  });

  // An element that is moved in the page loses the focus, in a browser and here, and React gives it
  // back when it has drawn: the button is then focused a second time, which a screen reader says again.
  it.each([["wide", 1024], ["narrow", 600]])("leaves the keyboard on its button when a thought arrives on a passage above that card: no card is moved for the new one (%s)", (_, width) => {
    window.happyDOM.setViewport({ width, height: 768 });
    measured(NOTE_AT);
    const { store, container } = draw({ thoughts: [HELD[2], HELD[0]] });
    const lower = cards(container)[1];
    const reply = within(lower).getByRole("button", { name: "Reply" });
    act(() => reply.focus());
    let again = 0;
    reply.addEventListener("focus", () => { again += 1; });

    // riddle says a thought on words between the two passages: its card goes between the two cards.
    act(() => store.send({ type: "thoughts", thoughts: [HELD[2], HELD[0], HELD[3]], rev: "r2" }));

    expect(ids(container)).toEqual([3, 4, 1]);
    expect(cards(container)[2]).toBe(lower);
    expect(reply).toHaveFocus();
    expect(again).toBe(0);
  });

  it("is beside its passage on a wide window, or under the part before it, with the dismissed under the last card", () => {
    measured(SIZES);
    styled();
    const { container } = draw({ thoughts: [...HELD.slice(0, 4), thought({ id: 6, state: "dismissed" })], said: "The thoughts file is not JSON." });

    expect(ids(container)).toEqual([2, 3, 4, 1]);
    // What is said starts level with the note's text (100 + 20) and is 30 high. The card on the whole
    // note stands at the top, under it and a gap (162); the card whose passage is at 150 under that
    // one (162 + 80 + 12), and the card on the same passage under it (254 + 92). The last, whose
    // passage is at 400, goes under the one before it (346 + 92), and the dismissed list under that.
    expect(tops(container)).toEqual(["120px", "162px", "254px", "346px", "438px", "530px"]);
    // The margin is as tall as its last part and the room the note leaves for the bar: 530 + 24 + 60.
    expect(container.style.minHeight).toBe("614px");
    // The page's own box is kept as long as the column, so the setup bar stays in view beside it.
    expect(document.body.style.minHeight).toBe("614px");
  });

  it.each([
    ["alone", {}, ["", "120px"], "204px"],
    ["under the Undo of the dismiss that left none", { undo: { id: 1 }, status: "Dismissed." }, ["120px", "162px"], "246px"],
  ])("starts the dismissed list level with the note's text when no card is left, %s", (_, state, places, height) => {
    measured(SIZES);
    styled();
    const { container } = draw({ thoughts: [DISMISSED], ...state });

    // Where the note's text starts (100 + 20), not at the page's top, which the setup bar is over.
    expect([tops(container), container.style.minHeight]).toEqual([places, height]);
  });

  it("leaves a line that says nothing out of the places, and needs no stylesheet's numbers", () => {
    measured(SIZES);
    const { container } = draw({ thoughts: [HELD[2], HELD[3]] });

    expect(tops(container)).toEqual(["", "150px", "230px"]);
    expect(container.style.minHeight).toBe("310px");
  });

  it("is set by nothing on a narrow window, where the parts follow each other, and again by the window's width", async () => {
    const { watched, tell } = watcher();
    measured(SIZES);
    window.happyDOM.setViewport({ width: 600, height: 800 });
    const { container } = draw({ thoughts: [HELD[0], HELD[2], { ...DISMISSED, id: 9 }] });
    expect([ids(container), tops(container), container.style.minHeight]).toEqual([[3, 1], ["", "", "", ""], ""]);
    expect(document.body.style.minHeight).toBe("");

    // A window of another width gives the page's body another width, which its watcher tells of.
    expect(watched).toContain(document.body);
    const widened = async (width) => {
      window.happyDOM.setViewport({ width, height: 800 });
      tell();
      await frame();
    };
    await widened(1280);
    expect([tops(container), container.style.minHeight]).toEqual([["", "150px", "400px", "480px"], "504px"]);
    await widened(999);
    expect([tops(container), container.style.minHeight]).toEqual([["", "", "", ""], ""]);
  });

  it("moves the cards under one that grew at the page's next frame, and watches no part once it is gone", async () => {
    const made = watcher();
    const { watched } = made;
    const boxes = { "[data-thought='3']": { height: 80 }, ...SIZES };
    measured(boxes);
    const { store, container, unmount } = draw({ thoughts: [HELD[2], HELD[3], HELD[0], { ...DISMISSED, id: 9 }] });
    const parts = [...container.querySelector(".rd-cards").children];
    expect(tops(container)).toEqual(["", "150px", "230px", "400px", "480px"]);
    const page = [document.body, document.querySelector(".av-doc")];
    expect([...watched]).toEqual(expect.arrayContaining([...parts, ...page]));

    // The first card unfolds a long answer: the browser tells of its new height.
    boxes["[data-thought='3']"].height = 300;
    made.tell(parts[1]);
    await frame();
    expect(tops(container)).toEqual(["", "150px", "450px", "530px", "610px"]);

    act(() => store.send({ type: "thoughts", thoughts: [HELD[2]], rev: "r2" }));
    expect([...watched]).toEqual(expect.arrayContaining([parts[0], parts[1], ...page]));
    expect(watched.size).toBe(4);
    // A size told of as the margin goes, and one told of late, after it is gone, place nothing.
    const measurings = Element.prototype.getBoundingClientRect.mock.calls.length;
    made.tell();
    unmount();
    expect(watched.size).toBe(0);
    made.tell();
    await frame();
    expect(Element.prototype.getBoundingClientRect).toHaveBeenCalledTimes(measurings);
  });

  it("moves the cards with their passages when the note alone changes its size: the page's own length is the column's", async () => {
    const made = watcher();
    const boxes = structuredClone(SIZES);
    measured(boxes);
    const { container } = draw({ thoughts: [HELD[2], HELD[0]] });
    expect(tops(container)).toEqual(["", "150px", "400px"]);

    // An image of the note loaded between the two passages: the second stands lower, and the note
    // is longer. The page is as long as it was, kept so by the column of cards.
    boxes["[data-sourcepos^='9:']"].top = 600;
    made.tell(document.querySelector(".av-doc"));
    await frame();

    expect(tops(container)).toEqual(["", "150px", "600px"]);
  });

  it("reads the whole note once a placing, however many thoughts there are, and places once a frame, however many sizes changed", async () => {
    const { tell } = watcher();
    const lines = Array.from({ length: 60 }, (_, at) => at + 1);
    const note = lines.map((line) => `<p data-sourcepos="${line}:1-${line}:30">Paragraph ${line} of the note.</p>`).join("");
    const thoughts = lines.map((line) => thought({ id: line, lines: String(line), quote: `Paragraph ${line} of` }));
    const walked = vi.spyOn(document, "createTreeWalker");
    // The walks that begin at the note itself: each reads every text of it.
    const walks = () => walked.mock.calls.filter(([from]) => from === document.querySelector(".av-doc")).length;

    const { store, container } = renderView(Cards, { note, state: { setup: SETUP, thoughts } });
    expect(cards(container)).toHaveLength(60);
    // Two placings draw the margin: the first finds the order, and the second places the cards drawn in it.
    expect(walks()).toBe(2);

    // Three cards changed their size in one frame.
    walked.mockClear();
    tell();
    tell();
    tell();
    expect(walks()).toBe(0);
    await frame();
    expect(walks()).toBe(1);

    // A thought resolved: one placing, since no card is new.
    walked.mockClear();
    act(() => store.send({ type: "thoughts", thoughts: thoughts.map((one) => (one.id === 7 ? { ...one, state: "resolved" } : one)), rev: "r2" }));
    expect(walks()).toBe(1);
  });
});
